# SPDX-License-Identifier: GPL-2.0-or-later

"""The device stage: the device drawing that acts as the app's main surface.

The stage renders the device SVG and lays child widgets ("callouts") out
against the leader lines the artwork defines, so a button's configuration sits
next to the button it belongs to. On top of that it paints device state onto
the artwork itself: the LEDs are drawn in the color they are actually
configured to emit, and animate when their effect says they should.

The SVGs are line art with authored greys. Individual elements are addressable
by id (``#button3``, ``#led0``), and an element can be recolored by rendering it
into a scratch surface and using that as a mask for a flat color, which is how
both the hover highlight and the LED colors are drawn.
"""

import math
import sys
from enum import Enum
from gettext import gettext as _
from typing import Optional

import cairo
import gi
from lxml import etree

from .ratbagd import RatbagdDevice, RatbagdLed
from .svg import get_svg
from .util.color import hue_rotate, rgb255_to_rgba, scale_brightness
from .util.gobject import connect_signal_with_weak_ref

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Rsvg", "2.0")
from gi.repository import Adw, Gdk, GLib, GObject, Gtk, Graphene, Gsk, Rsvg  # noqa

_SVG_NAMESPACES = {
    "sodipodi": "http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd",
    "cc": "http://web.resource.org/cc/",
    "svg": "http://www.w3.org/2000/svg",
    "dc": "http://purl.org/dc/elements/1.1/",
    "xlink": "http://www.w3.org/1999/xlink",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "inkscape": "http://www.inkscape.org/namespaces/inkscape",
}

# A full hue sweep for the cycle effect takes this long when the device does
# not tell us an effect duration.
_DEFAULT_CYCLE_MS = 5000

# Breathing never fades all the way out; the LED stays faintly lit.
_BREATHING_FLOOR = 0.15

# How far the artwork may be shrunk before the layout should give up and show
# the settings on their own instead. Below this it stops being recognisable.
MIN_SCALE = 0.5

# Scale is rounded to this before it reaches the mask cache, so dragging a
# window edge does not re-rasterize the artwork on every frame.
_SCALE_QUANTUM = 0.02


class StageMode(Enum):
    """What the stage is currently being used to configure.

    The mode decides which parts of the artwork are emphasised: in BUTTONS the
    device body carries the callouts, in LIGHTING the LEDs are lit and the body
    recedes, and in SENSITIVITY the whole device is quiet backdrop.
    """

    BUTTONS = "buttons"
    LIGHTING = "lighting"
    SENSITIVITY = "sensitivity"


class _StageChild:
    """A callout widget bound to an element of the device artwork."""

    def __init__(self, widget: Gtk.Widget, is_left: bool, svg_id: str) -> None:
        self.widget = widget
        self.is_left = is_left
        self.svg_id = svg_id
        self.svg_leader = f"{svg_id}-leader"
        self.svg_path = f"{svg_id}-path"
        self.animation: Optional[Adw.TimedAnimation] = None


class DeviceStage(Gtk.Widget):
    """Draws a device and positions callout widgets against its leader lines."""

    __gtype_name__ = "DeviceStage"

    __gsignals__ = {
        # Emitted when the user activates an element of the artwork that has no
        # callout widget of its own, e.g. clicking an LED directly.
        "element-activated": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(
        self,
        device: RatbagdDevice,
        mode: StageMode = StageMode.BUTTONS,
        spacing: int = 10,
        *args,
        **kwargs,
    ) -> None:
        """Instantiates a new DeviceStage for the given device."""
        if device is None:
            raise ValueError("Device cannot be None")
        try:
            svg_bytes = get_svg(device.model)
            assert svg_bytes is not None
            handle = Rsvg.Handle.new_from_data(svg_bytes)
            assert handle is not None
            self._handle: Rsvg.Handle = handle
            self._svg_data = etree.fromstring(svg_bytes)
        except FileNotFoundError as e:
            raise ValueError("Device has no image or its path is invalid") from e

        # accessible-role is construct-only, so it has to be set here.
        kwargs.setdefault("accessible_role", Gtk.AccessibleRole.GROUP)
        super().__init__(*args, **kwargs)

        self.spacing = spacing
        self._device = device
        self._mode = mode
        self._children: list[_StageChild] = []
        self._highlight_element: Optional[str] = None
        self._leds: list[RatbagdLed] = []
        self._mask_cache: dict[str, cairo.Surface] = {}
        self._mask_scale = 1.0
        self._leader_centres: dict[str, Optional[float]] = {}
        self._tick_id: Optional[int] = None
        self._animation_phase = 0.0
        self._settings_handlers: list[int] = []

        self._svg_width, self._svg_height = self._intrinsic_size()

        self.add_css_class("device-stage")

        # The stage is a picture of the device: describe it as one, and let the
        # callouts inside it carry the interactive semantics.
        self.update_property(
            [Gtk.AccessibleProperty.LABEL],
            [_("Drawing of {}").format(device.name)],
        )

        # Rasterized element masks are resolution dependent.
        self.connect("notify::scale-factor", lambda *_a: self._mask_cache.clear())

        self._install_shortcuts()

        # TODO: remove this when we're out of the transition to toned down SVGs
        if not all(
            self._handle.has_sub(layer) for layer in ("#Device", "#Buttons", "#LEDs")
        ):
            print("Device SVG is incompatible", file=sys.stderr)

    # -- geometry ---------------------------------------------------------

    def _intrinsic_size(self) -> tuple[int, int]:
        # librsvg deprecated get_dimensions() in 2.46 in favour of the
        # viewport-aware calls, but the replacement is only in newer versions
        # than we can rely on, so prefer it and fall back.
        if hasattr(self._handle, "get_intrinsic_size_in_pixels"):
            ok, width, height = self._handle.get_intrinsic_size_in_pixels()
            if ok and width > 0 and height > 0:
                return round(width), round(height)
        dimensions = self._handle.get_dimensions()
        return dimensions.width, dimensions.height

    def _viewport(self, scale: float) -> Rsvg.Rectangle:
        # Scaling is expressed as the viewport librsvg draws into, rather than
        # as a transform on the cairo context: that way the artwork, the leader
        # geometry and the element masks all come out in the same coordinate
        # space, and the vector art is re-rendered at size rather than resampled.
        viewport = Rsvg.Rectangle()
        viewport.x = 0
        viewport.y = 0
        viewport.width = self._svg_width * scale
        viewport.height = self._svg_height * scale
        return viewport

    def _layer_geometry(self, svg_id: str, scale: float) -> Optional[Gdk.Rectangle]:
        """Returns an element's position and size, in scaled artwork space."""
        rect = Gdk.Rectangle()

        if hasattr(self._handle, "get_geometry_for_layer"):
            ok, _ink, logical = self._handle.get_geometry_for_layer(
                svg_id, self._viewport(scale)
            )
            if ok:
                rect.x = round(logical.x)
                rect.y = round(logical.y)
                rect.width = round(logical.width)
                rect.height = round(logical.height)
                return rect

        # The older calls only know about the artwork's intrinsic size, so
        # their answers have to be scaled by hand.
        ok, position = self._handle.get_position_sub(svg_id)
        if not ok:
            print(f"Cannot retrieve element's position: {svg_id}", file=sys.stderr)
            return None
        ok, dimensions = self._handle.get_dimensions_sub(svg_id)
        if not ok:
            print(f"Cannot retrieve element's dimensions: {svg_id}", file=sys.stderr)
            return None

        rect.x, rect.y = round(position.x * scale), round(position.y * scale)
        rect.width = round(dimensions.width * scale)
        rect.height = round(dimensions.height * scale)
        return rect

    def _xpath_has_style(self, svg_id: str, style: str) -> bool:
        # The leader's text-align tells us which side of the device the callout
        # belongs on.
        query = f'//svg:rect[@id="{svg_id}"][contains(@style, "{style}")]'
        element = self._svg_data.xpath(query, namespaces=_SVG_NAMESPACES)
        return element is not None and len(element) == 1 and element[0] is not None

    # -- public API -------------------------------------------------------

    @GObject.Property(type=str)
    def mode(self) -> str:
        """The aspect of the device the stage is currently presenting."""
        return self._mode.value

    def set_mode(self, mode: StageMode) -> None:
        """Sets which aspect of the device the stage presents."""
        if mode is self._mode:
            return
        self._mode = mode
        self._sync_animation()
        self.queue_draw()
        self.notify("mode")

    def has_element(self, svg_id: str) -> bool:
        """Whether the artwork can position a callout for this element."""
        return self._handle.has_sub(svg_id) and self._handle.has_sub(f"{svg_id}-leader")

    def add(self, widget: Gtk.Widget, svg_id: str) -> bool:
        """Adds a callout widget bound to the given element of the artwork.

        Returns False when the artwork has no geometry for the element, in
        which case the caller should present the setting some other way.
        """
        if widget is None or svg_id is None or not self.has_element(svg_id):
            return False

        is_left = self._xpath_has_style(f"{svg_id}-leader"[1:], "text-align:end")
        child = _StageChild(widget, is_left, svg_id)
        self._children.append(child)

        controller = Gtk.EventControllerMotion()
        controller.connect("enter", self._on_child_enter, child)
        controller.connect("leave", self._on_child_leave)
        widget.add_controller(controller)

        widget.set_parent(self)

        # Fade the callout in so a rebuilt stage settles rather than snapping.
        widget.set_opacity(0.0)
        target = Adw.PropertyAnimationTarget.new(widget, "opacity")
        child.animation = Adw.TimedAnimation.new(widget, 0.0, 1.0, 250, target)
        child.animation.set_easing(Adw.Easing.EASE_OUT_CUBIC)
        child.animation.play()
        return True

    def remove(self, widget: Gtk.Widget) -> None:
        """Removes a callout widget from the stage."""
        for child in self._children:
            if child.widget is widget:
                self._children.remove(child)
                child.widget.unparent()
                break

    def set_leds(self, leds: list[RatbagdLed]) -> None:
        """Sets the LEDs whose state should be painted onto the artwork."""
        self._leds = [led for led in leds if self._handle.has_sub(f"#led{led.index}")]

        for led in self._leds:
            for prop in ("mode", "color", "brightness", "effect-duration"):
                connect_signal_with_weak_ref(
                    self, led, f"notify::{prop}", self._on_led_changed
                )

        self._sync_animation()
        self.queue_draw()

    @GObject.Property(type=bool, default=False)
    def has_led_geometry(self) -> bool:
        """Whether this device's artwork can show LED state at all.

        20 of the shipped device drawings have no LED elements, so callers need
        a way to fall back to a plain list.
        """
        return len(self._leds) > 0

    @GObject.Property(type=bool, default=False)
    def has_annotations(self) -> bool:
        """Whether the drawing has anything to show beyond the device outline.

        A drawing with no callouts and no LEDs is just a picture, so callers
        can hide it rather than take up room with decoration.
        """
        return len(self._children) > 0 or len(self._leds) > 0

    # -- lifecycle --------------------------------------------------------

    def do_root(self) -> None:
        Gtk.Widget.do_root(self)

        # Follow the animation settings live, so turning reduced motion on
        # stops the LEDs moving without needing the window reopened.
        settings = self.get_settings()
        if settings is not None:
            for prop in ("gtk-enable-animations", "gtk-interface-reduced-motion"):
                self._settings_handlers.append(
                    settings.connect(
                        f"notify::{prop}", self._on_motion_settings_changed
                    )
                )

        self._sync_animation()

    def do_unroot(self) -> None:
        self._stop_animation()

        settings = self.get_settings()
        if settings is not None:
            for handler in self._settings_handlers:
                settings.disconnect(handler)
        self._settings_handlers = []

        Gtk.Widget.do_unroot(self)

    def _on_motion_settings_changed(self, *_args) -> None:
        self._sync_animation()

    def do_dispose(self) -> None:
        self._stop_animation()
        for child in self._children:
            child.widget.unparent()
        self._children = []
        self._mask_cache.clear()
        Gtk.Widget.do_dispose(self)

    # -- layout -----------------------------------------------------------

    def _column_widths(self, index: int) -> tuple[int, int]:
        # The widest minimum and natural width of the callouts on one side.
        # The chips ellipsize, so their minimum is much smaller than their
        # natural width — that difference is the give this widget relies on.
        minimum = natural = 0
        for child in self._children:
            if child.is_left != (index == 0):
                continue
            child_min, child_nat = child.widget.measure(Gtk.Orientation.HORIZONTAL, -1)[
                :2
            ]
            minimum = max(minimum, child_min)
            natural = max(natural, child_nat)
        return minimum, natural

    def _leader_centre(self, child: _StageChild) -> Optional[float]:
        # Where a callout's leader points, in unscaled artwork coordinates.
        # Fixed for a given drawing, and do_measure() runs often enough that
        # asking librsvg every time is worth avoiding.
        if child.svg_id not in self._leader_centres:
            leader = self._layer_geometry(child.svg_leader, 1.0)
            self._leader_centres[child.svg_id] = (
                None if leader is None else leader.y + 0.5 * leader.height
            )
        return self._leader_centres[child.svg_id]

    def _callout_overhang(self) -> int:
        # Callouts attached near the top or bottom of the artwork stick out past
        # it; measure how far so the height we ask for actually covers them.
        overhang = 0
        for child in self._children:
            centre = self._leader_centre(child)
            if centre is None:
                continue
            height = child.widget.measure(Gtk.Orientation.VERTICAL, -1)[1]
            overhang = max(
                overhang,
                round(0.5 * height - centre),
                round(centre + 0.5 * height - self._svg_height),
            )
        return max(0, overhang)

    def do_measure(
        self, orientation: Gtk.Orientation, _for_size: int
    ) -> tuple[int, int, int, int]:
        """Calculates the widget's size."""
        left_min, left_nat = self._column_widths(0)
        right_min, right_nat = self._column_widths(1)
        gaps = self.spacing * ((1 if left_nat else 0) + (1 if right_nat else 0))

        if orientation == Gtk.Orientation.VERTICAL:
            overhang = self._callout_overhang()
            natural = self._svg_height + 2 * overhang
            minimum = max(round(self._svg_height * MIN_SCALE), 2 * overhang)
            return minimum, natural, -1, -1

        natural = self._svg_width + left_nat + right_nat + gaps
        minimum = left_min + right_min + gaps + round(self._svg_width * MIN_SCALE)
        return minimum, natural, -1, -1

    def _layout(self, width: int, height: int) -> tuple[float, int, int, int, int]:
        """Fits the artwork and its callouts into the given size.

        Returns the artwork's scale, its top-left corner, and the width each
        callout column gets. When space runs short the artwork shrinks first,
        down to MIN_SCALE, and the columns take whatever is left over — the
        chips ellipsize, the drawing cannot.
        """
        _left_min, left_nat = self._column_widths(0)
        _right_min, right_nat = self._column_widths(1)
        gaps = self.spacing * ((1 if left_nat else 0) + (1 if right_nat else 0))

        # Never larger than the artwork was drawn at, never smaller than the floor.
        target = width - left_nat - right_nat - gaps
        target = max(self._svg_width * MIN_SCALE, min(float(self._svg_width), target))
        scale = target / self._svg_width

        if height > 0:
            scale = min(scale, max(MIN_SCALE, height / self._svg_height))
        scale = min(1.0, scale)

        # Round the scale before anything is drawn with it. The element masks
        # are rasterized once and reused across frames, so the artwork and its
        # masks have to agree on a single value or the LED glow drifts off the
        # LED as the window is resized.
        scale = round(scale / _SCALE_QUANTUM) * _SCALE_QUANTUM

        svg_width = round(self._svg_width * scale)
        svg_height = round(self._svg_height * scale)

        # Split the leftovers between the columns in proportion to what each
        # would have liked, so neither side collapses while the other keeps room.
        spare = max(0, width - svg_width - gaps)
        wanted = left_nat + right_nat
        if wanted <= spare or wanted == 0:
            left_width, right_width = left_nat, right_nat
        else:
            left_width = round(spare * left_nat / wanted)
            right_width = spare - left_width

        content_width = svg_width + left_width + right_width + gaps
        x = round((width - content_width) / 2) + left_width
        if left_width:
            x += self.spacing
        y = round((height - svg_height) / 2)
        return scale, x, y, left_width, right_width

    def do_size_allocate(self, width: int, height: int, _baseline: int) -> None:
        """Assigns a size and position to the callout widgets."""
        scale, x_origin, y_origin, left_width, right_width = self._layout(width, height)
        self._set_render_scale(scale)

        for child in self._children:
            if not child.widget.get_visible():
                continue

            leader = self._layer_geometry(child.svg_leader, scale)
            if leader is None:
                continue

            available = left_width if child.is_left else right_width
            natural_width = child.widget.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
            child_width = min(natural_width, available) if available else natural_width
            child_height = child.widget.measure(Gtk.Orientation.VERTICAL, child_width)[
                1
            ]

            if child.is_left:
                child_x = x_origin + leader.x - self.spacing - child_width
            else:
                child_x = x_origin + leader.x + self.spacing
            child_y = y_origin + leader.y + 0.5 * leader.height - 0.5 * child_height

            transform = Gsk.Transform().translate(
                Graphene.Point().init(child_x, child_y)
            )
            child.widget.allocate(child_width, child_height, -1, transform)

    # -- painting ---------------------------------------------------------

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        """Draws the device artwork and the callout widgets."""
        scale, x, y, _left, _right = self._layout(self.get_width(), self.get_height())
        self._set_render_scale(scale)

        bounds = Graphene.Rect().init(0, 0, self.get_width(), self.get_height())
        cr = snapshot.append_cairo(bounds)
        cr.save()
        cr.translate(x, y)
        self._draw_device(cr, scale)
        cr.restore()

        for child in self._children:
            self.snapshot_child(child.widget, snapshot)

    def _set_render_scale(self, scale: float) -> None:
        # Masks are rasterized at a particular scale, so they have to go when it
        # changes. _layout() has already quantized, which is what keeps a resize
        # drag from throwing the cache away on every frame.
        if scale != self._mask_scale:
            self._mask_scale = scale
            self._mask_cache.clear()

    def _render_layer(self, cr: cairo.Context, svg_id: str, scale: float) -> None:
        # render_cairo_sub() was deprecated in librsvg 2.46 in favour of the
        # viewport-aware render_layer(), which is also what lets us scale.
        if hasattr(self._handle, "render_layer"):
            self._handle.render_layer(cr, svg_id, self._viewport(scale))
        else:
            cr.save()
            cr.scale(scale, scale)
            self._handle.render_cairo_sub(cr, id=svg_id)
            cr.restore()

    def _layer_mask(
        self, cr: cairo.Context, svg_id: str, scale: float
    ) -> cairo.Surface:
        # An element rendered on its own, kept around so that recoloring it on
        # every animation frame does not re-rasterize the artwork each time.
        cached = self._mask_cache.get(svg_id)
        if cached is not None:
            return cached

        surface = cr.get_target().create_similar(
            cairo.CONTENT_COLOR_ALPHA,
            max(1, math.ceil(self._svg_width * scale)),
            max(1, math.ceil(self._svg_height * scale)),
        )
        self._render_layer(cairo.Context(surface), svg_id, scale)
        self._mask_cache[svg_id] = surface
        return surface

    def _paint_layer(
        self, cr: cairo.Context, svg_id: str, color: Gdk.RGBA, scale: float
    ) -> None:
        # Paint a flat color through an element's own shape.
        cr.set_source_rgba(color.red, color.green, color.blue, color.alpha)
        cr.mask_surface(self._layer_mask(cr, svg_id, scale), 0, 0)

    def _accent_color(self) -> Gdk.RGBA:
        style_manager = Adw.StyleManager.get_default()
        if hasattr(style_manager, "get_accent_color_rgba"):
            return style_manager.get_accent_color_rgba()
        return self.get_color()

    def _led_paint_color(self, led: RatbagdLed) -> Optional[Gdk.RGBA]:
        """The color an LED should be drawn in right now, or None if it is off."""
        mode = led.mode
        if mode == RatbagdLed.Mode.OFF:
            return None

        if mode == RatbagdLed.Mode.ON:
            return rgb255_to_rgba(led.color)

        if mode == RatbagdLed.Mode.CYCLE:
            # The device sweeps the hue wheel; follow it from the base color.
            color = scale_brightness(led.color, led.brightness)
            return rgb255_to_rgba(hue_rotate(color, self._animation_phase * 360.0))

        if mode == RatbagdLed.Mode.BREATHING:
            color = scale_brightness(led.color, led.brightness)
            # A triangle wave over the phase, eased so the peak lingers.
            wave = 1.0 - abs(self._animation_phase * 2.0 - 1.0)
            alpha = _BREATHING_FLOOR + (1.0 - _BREATHING_FLOOR) * wave
            return rgb255_to_rgba(color, alpha)

        return rgb255_to_rgba(led.color)

    def _draw_device(self, cr: cairo.Context, scale: float) -> None:
        # The artwork itself, in the greys the drawing was authored with.
        if self._mode is StageMode.SENSITIVITY:
            # Neither buttons nor LEDs are being configured here, so the device
            # is context rather than subject.
            cr.push_group()
            self._render_layer(cr, "#Device", scale)
            cr.pop_group_to_source()
            cr.paint_with_alpha(0.55)
        else:
            self._render_layer(cr, "#Device", scale)

        # LEDs, in the color they are actually configured to emit.
        if self._mode is not StageMode.SENSITIVITY:
            for led in self._leds:
                color = self._led_paint_color(led)
                if color is not None:
                    self._paint_layer(cr, f"#led{led.index}", color, scale)

        # The element the pointer is over, picked out in the accent color.
        if self._highlight_element is not None:
            accent = self._accent_color()
            accent.alpha = 0.5
            self._paint_layer(cr, self._highlight_element, accent, scale)

        # Leader lines connecting the artwork to its callouts.
        for child in self._children:
            self._render_layer(cr, child.svg_path, scale)
            self._render_layer(cr, child.svg_leader, scale)

    # -- animation --------------------------------------------------------

    def _animations_enabled(self) -> bool:
        # Two independent settings have to be honoured here, and libadwaita
        # only handles them for its own widgets: gtk-enable-animations turns
        # animation off wholesale, while gtk-interface-reduced-motion is the
        # accessibility preference for suppressing non-essential movement.
        # A pulsing, hue-cycling LED is exactly what the latter is for.
        # Neither stops us drawing the LED in its configured colour; they only
        # stop it moving.
        settings = self.get_settings()
        if settings is None:
            return True

        if not settings.get_property("gtk-enable-animations"):
            return False

        reduced_motion = settings.get_property("gtk-interface-reduced-motion")
        return reduced_motion != Gtk.ReducedMotion.REDUCE

    def _needs_animation(self) -> bool:
        if self._mode is StageMode.SENSITIVITY:
            return False
        if not self._animations_enabled():
            return False
        return any(
            led.mode in (RatbagdLed.Mode.CYCLE, RatbagdLed.Mode.BREATHING)
            for led in self._leds
        )

    def _effect_duration(self) -> float:
        durations = [
            led.effect_duration
            for led in self._leds
            if led.mode in (RatbagdLed.Mode.CYCLE, RatbagdLed.Mode.BREATHING)
            and led.effect_duration > 0
        ]
        return float(max(durations)) if durations else float(_DEFAULT_CYCLE_MS)

    def _sync_animation(self) -> None:
        if self._needs_animation() and self.get_root() is not None:
            self._start_animation()
        else:
            self._stop_animation()
            # Settle on the resting appearance rather than wherever the
            # animation happened to stop.
            self._animation_phase = 0.0
            self.queue_draw()

    def _start_animation(self) -> None:
        if self._tick_id is None:
            self._tick_id = self.add_tick_callback(self._on_tick)

    def _stop_animation(self) -> None:
        if self._tick_id is not None:
            self.remove_tick_callback(self._tick_id)
            self._tick_id = None

    def _on_tick(self, _widget: Gtk.Widget, clock: Gdk.FrameClock) -> bool:
        root = self.get_root()
        # GtkWindow:suspended (GTK 4.12) tells us the window is not being shown
        # anywhere, so there is no point animating into it.
        if root is not None and getattr(root, "is_suspended", lambda: False)():
            return GLib.SOURCE_CONTINUE

        duration_us = self._effect_duration() * 1000.0
        if duration_us > 0:
            self._animation_phase = (clock.get_frame_time() % duration_us) / duration_us
        self.queue_draw()
        return GLib.SOURCE_CONTINUE

    def _on_led_changed(self, *_args) -> None:
        self._sync_animation()
        self.queue_draw()

    # -- input ------------------------------------------------------------

    def _install_shortcuts(self) -> None:
        # Arrow keys walk between the callouts in the order they are laid out,
        # so the stage can be driven without a pointer.
        controller = Gtk.ShortcutController()
        controller.set_scope(Gtk.ShortcutScope.LOCAL)
        for keyval, direction in (
            (Gdk.KEY_Up, Gtk.DirectionType.TAB_BACKWARD),
            (Gdk.KEY_Left, Gtk.DirectionType.TAB_BACKWARD),
            (Gdk.KEY_Down, Gtk.DirectionType.TAB_FORWARD),
            (Gdk.KEY_Right, Gtk.DirectionType.TAB_FORWARD),
        ):
            controller.add_shortcut(
                Gtk.Shortcut(
                    trigger=Gtk.KeyvalTrigger.new(keyval, Gdk.ModifierType(0)),
                    action=Gtk.CallbackAction.new(self._make_focus_mover(direction)),
                )
            )
        self.add_controller(controller)

    def _make_focus_mover(self, direction: Gtk.DirectionType):
        def move(_widget: Gtk.Widget, _args) -> bool:
            return self.child_focus(direction)

        return move

    def _on_child_enter(
        self,
        _controller: Gtk.EventControllerMotion,
        _x: float,
        _y: float,
        child: _StageChild,
    ) -> None:
        # Pick out the element on the device that this callout configures.
        self._highlight_element = child.svg_id
        self.queue_draw()

    def _on_child_leave(self, _controller: Gtk.EventControllerMotion) -> None:
        if self._highlight_element is None:
            return
        self._highlight_element = None
        self.queue_draw()
