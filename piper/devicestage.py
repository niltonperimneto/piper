# SPDX-License-Identifier: GPL-2.0-or-later

"""The device stage: the device drawing that acts as the app's main surface.

The stage renders the device SVG and lays hotspot widgets out against the
leader lines the artwork defines, so a button's configuration sits next to the
button it belongs to. On top of that it paints device state onto the artwork
itself: the LEDs are drawn in the color they are actually configured to emit,
and animate when their effect says they should.

The drawing is also the interface. Moving the pointer over a part of the device
picks that part out with a glow and opens out its hotspot; clicking it opens the
same dialog the hotspot does. Hit testing is done against the artwork's own
shapes rather than bounding boxes, because the regions overlap heavily — on a
typical mouse the LED covers most of the body the buttons are drawn on.

The SVGs are line art with authored greys. Individual elements are addressable
by id (``#button3``, ``#led0``), and an element can be recolored by rendering it
into a scratch surface and using that as a mask for a flat color, which is how
the glow, the hit masks and the LED colors are all drawn.
"""

import math
import sys
from gettext import gettext as _
from typing import Optional

import cairo
import gi
from lxml import etree

from .ratbagd import RatbagdDevice, RatbagdLed
from .stagehotspot import StageHotspot
from .svg import get_svg
from .util.color import hue_rotate, rgb255_to_rgba, scale_brightness
from .util.gobject import connect_signal_with_weak_ref
from .util.style import HuePalette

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

# Hotspots in the same column are pushed at least this far apart. The artwork
# guarantees its leader lines are 40px apart, but that is in the drawing's own
# coordinates: once the drawing is scaled down they can be half that.
_HOTSPOT_GAP = 4

# Hit masks are rasterized once at this size on the longer axis, independent of
# how large the drawing is currently being shown, so resizing never rebuilds
# them. Small parts like the side buttons are only a few pixels wide in the
# artwork, hence the tolerance applied when sampling.
_HIT_RESOLUTION = 256
_HIT_TOLERANCE = 2
_HIT_ALPHA = 64

# cairo's ARGB32 is a native-endian 32-bit word, so where the alpha byte lands
# depends on the machine.
_ALPHA_BYTE = 3 if sys.byteorder == "little" else 0

# How far the glow bleeds out around the part the pointer is on.
_GLOW_BLUR = 12.0
_GLOW_ALPHA = 0.55
_GLOW_DURATION_MS = 150


class _StageChild:
    """A hotspot widget bound to an element of the device artwork."""

    def __init__(self, widget: StageHotspot, is_left: bool, svg_id: str) -> None:
        self.widget = widget
        self.is_left = is_left
        self.svg_id = svg_id
        self.svg_leader = f"{svg_id}-leader"
        self.svg_path = f"{svg_id}-path"
        self.hue = 0
        self.animation: Optional[Adw.TimedAnimation] = None


class DeviceStage(Gtk.Widget):
    """Draws a device and positions hotspot widgets against its leader lines."""

    __gtype_name__ = "DeviceStage"

    __gsignals__ = {
        # Emitted when the user activates an element of the artwork that has no
        # hotspot widget of its own.
        "element-activated": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(
        self,
        device: RatbagdDevice,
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
        self._children: list[_StageChild] = []
        self._labels_visible = False
        self._highlight_element: Optional[str] = None
        self._highlight_target: Optional[str] = None
        self._highlight_strength = 0.0
        self._highlight_animation: Optional[Adw.TimedAnimation] = None
        self._leds: list[RatbagdLed] = []
        self._mask_cache: dict[str, cairo.Surface] = {}
        self._mask_scale = 1.0
        self._leader_centres: dict[str, Optional[float]] = {}
        self._bboxes: dict[str, Optional[Gdk.Rectangle]] = {}
        self._hit_masks: dict[str, cairo.ImageSurface] = {}
        self._tick_id: Optional[int] = None
        self._animation_phase = 0.0
        self._settings_handlers: list[int] = []

        self._svg_width, self._svg_height = self._intrinsic_size()
        self._palette = HuePalette(self)

        self.add_css_class("device-stage")

        # Hotspots are positioned from the artwork's leader lines, which is
        # arithmetic; this is the guarantee that a mistake in it can never end
        # up painting over whatever sits next to the stage.
        self.set_overflow(Gtk.Overflow.HIDDEN)

        # The stage is a picture of the device: describe it as one, and let the
        # callouts inside it carry the interactive semantics.
        self.update_property(
            [Gtk.AccessibleProperty.LABEL],
            [_("Drawing of {}").format(device.name)],
        )

        # Rasterized element masks are resolution dependent. The hit masks are
        # not: they are built at a fixed size of their own.
        self.connect("notify::scale-factor", lambda *_a: self._mask_cache.clear())

        self._install_shortcuts()
        self._install_pointer_handling()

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

    @GObject.Property(type=bool, default=False)
    def labels_visible(self) -> bool:
        """Whether every hotspot keeps its label open."""
        return self._labels_visible

    @labels_visible.setter  # type: ignore[no-redef]
    def labels_visible(self, visible: bool) -> None:
        if visible == self._labels_visible:
            return
        self._labels_visible = visible
        for child in self._children:
            child.widget.set_labels_visible(visible)

    def has_element(self, svg_id: str) -> bool:
        """Whether the artwork can position a hotspot for this element."""
        return self._handle.has_sub(svg_id) and self._handle.has_sub(f"{svg_id}-leader")

    def add(self, widget: StageHotspot, svg_id: str) -> bool:
        """Adds a hotspot bound to the given element of the artwork.

        Returns False when the artwork has no geometry for the element, in
        which case the caller should present the setting some other way.
        """
        if widget is None or svg_id is None or not self.has_element(svg_id):
            return False

        is_left = self._xpath_has_style(f"{svg_id}-leader"[1:], "text-align:end")
        child = _StageChild(widget, is_left, svg_id)
        child.hue = len(self._children)
        self._children.append(child)

        # Every hotspot on the drawing gets a hue of its own, spread around the
        # accent's, so the palette has to grow as they are added.
        self._palette.set_count(len(self._children))
        widget.set_side(is_left)
        widget.set_hue_class(self._palette.css_class(child.hue))
        widget.set_labels_visible(self._labels_visible)
        widget.set_parent(self)

        # Fade the hotspot in so a rebuilt stage settles rather than snapping.
        widget.set_opacity(0.0)
        target = Adw.PropertyAnimationTarget.new(widget, "opacity")
        child.animation = Adw.TimedAnimation.new(widget, 0.0, 1.0, 250, target)
        child.animation.set_easing(Adw.Easing.EASE_OUT_CUBIC)
        child.animation.play()
        return True

    def remove(self, widget: Gtk.Widget) -> None:
        """Removes a hotspot from the stage."""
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

        A drawing with no hotspots and no LEDs is just a picture, so callers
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
        self._palette.detach()
        for child in self._children:
            child.widget.unparent()
        self._children = []
        self._mask_cache.clear()
        self._hit_masks.clear()
        Gtk.Widget.do_dispose(self)

    # -- layout -----------------------------------------------------------

    def _column_widths(self, index: int) -> tuple[int, int]:
        # What the hotspots on one side cost collapsed, and what they would
        # like when open. The collapsed figure is deliberately not measured
        # from the widget's current state: the drawing is sized against it, and
        # it must not move because the pointer opened a label.
        collapsed = natural = 0
        for child in self._children:
            if child.is_left != (index == 0):
                continue
            collapsed = max(collapsed, child.widget.get_collapsed_width())
            natural = max(
                natural, child.widget.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
            )
        return collapsed, max(collapsed, natural)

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
        """Fits the artwork and its hotspots into the given size.

        Returns the artwork's scale, its top-left corner, and the width each
        hotspot column gets. The drawing is sized as though every hotspot were
        collapsed, so opening a label cannot resize it; labels then ellipsize
        into whatever room is left over.
        """
        left_min, left_nat = self._column_widths(0)
        right_min, right_nat = self._column_widths(1)
        gaps = self.spacing * ((1 if left_nat else 0) + (1 if right_nat else 0))

        # Never larger than the artwork was drawn at, never smaller than the floor.
        target = width - left_min - right_min - gaps
        target = max(self._svg_width * MIN_SCALE, min(float(self._svg_width), target))
        scale = target / self._svg_width

        if height > 0:
            scale = min(scale, max(MIN_SCALE, height / self._svg_height))
        scale = min(1.0, scale)

        # Quantize the scale before anything is drawn with it. The element masks
        # are rasterized once and reused across frames, so the artwork and its
        # masks have to agree on a single value or the LED glow drifts off the
        # LED as the window is resized. Downwards, so the artwork can never end
        # up wider than the room the columns were promised.
        scale = math.floor(scale / _SCALE_QUANTUM) * _SCALE_QUANTUM
        scale = max(MIN_SCALE, min(1.0, scale))

        svg_width = round(self._svg_width * scale)
        svg_height = round(self._svg_height * scale)

        # Place the artwork as though every hotspot were collapsed. That is what
        # keeps it still when a label opens: the label grows outward into the
        # space beside the drawing rather than pushing the drawing over.
        reserved = svg_width + left_min + right_min + gaps
        x = round((width - reserved) / 2) + left_min
        if left_min:
            x += self.spacing
        y = round((height - svg_height) / 2)

        # Each column is then everything between the drawing and the widget's
        # edge, capped at what its widest hotspot would actually like.
        left_width = min(left_nat, max(0, x - self.spacing)) if left_nat else 0
        right_width = (
            min(right_nat, max(0, width - x - svg_width - self.spacing))
            if right_nat
            else 0
        )
        return scale, x, y, left_width, right_width

    def _stack_column(
        self, placements: list[tuple[_StageChild, float, int]], height: int
    ) -> list[tuple[_StageChild, int]]:
        """Pushes overlapping hotspots in one column apart.

        The artwork spaces its leader lines 40px apart, but that is in the
        drawing's own coordinates: scaled down they can be half that, which is
        less than a hotspot is tall. Takes (child, wanted y, height) ordered
        arbitrarily and returns (child, final y).
        """
        ordered = sorted(placements, key=lambda item: item[1])

        # Downwards first, so each hotspot clears the one above it.
        resolved: list[list] = []
        lowest: Optional[float] = None
        for child, wanted, child_height in ordered:
            top = wanted if lowest is None else max(wanted, lowest + _HOTSPOT_GAP)
            resolved.append([child, top, child_height])
            lowest = top + child_height

        # Then back up, in case that pushed the last hotspot past the bottom.
        limit = float(height)
        for entry in reversed(resolved):
            entry[1] = min(entry[1], limit - entry[2])
            limit = entry[1] - _HOTSPOT_GAP

        # A column with more hotspots than fit now starts above the top edge.
        # Shift it down so the first one is visible and let the tail be clipped.
        if resolved and resolved[0][1] < 0:
            shift = -resolved[0][1]
            for entry in resolved:
                entry[1] += shift

        return [(entry[0], round(entry[1])) for entry in resolved]

    def do_size_allocate(self, width: int, height: int, _baseline: int) -> None:
        """Assigns a size and position to the hotspot widgets."""
        scale, x_origin, y_origin, left_width, right_width = self._layout(width, height)
        self._set_render_scale(scale)

        columns: dict[bool, list[tuple[_StageChild, float, int]]] = {
            True: [],
            False: [],
        }
        placed: dict[_StageChild, tuple[int, int, int]] = {}

        for child in self._children:
            if not child.widget.get_visible():
                continue

            leader = self._layer_geometry(child.svg_leader, scale)
            if leader is None:
                continue

            available = left_width if child.is_left else right_width
            natural_width = child.widget.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
            # Always inside the column. Falling back to the natural width when
            # the column is narrow is what used to paint hotspots over the
            # settings beside the stage.
            child_width = max(1, min(natural_width, available))
            child_height = child.widget.measure(Gtk.Orientation.VERTICAL, child_width)[
                1
            ]

            placed[child] = (leader.x, child_width, child_height)
            wanted_y = y_origin + leader.y + 0.5 * leader.height - 0.5 * child_height
            columns[child.is_left].append((child, wanted_y, child_height))

        for is_left, placements in columns.items():
            if not placements:
                continue
            for child, child_y in self._stack_column(placements, height):
                leader_x, child_width, child_height = placed[child]

                if is_left:
                    child_x = x_origin + leader_x - self.spacing - child_width
                else:
                    child_x = x_origin + leader_x + self.spacing

                transform = Gsk.Transform().translate(
                    Graphene.Point().init(child_x, child_y)
                )
                child.widget.allocate(child_width, child_height, -1, transform)

    # -- painting ---------------------------------------------------------

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        """Draws the device artwork and the hotspot widgets."""
        scale, x, y, _left, _right = self._layout(self.get_width(), self.get_height())
        self._set_render_scale(scale)

        bounds = Graphene.Rect().init(0, 0, self.get_width(), self.get_height())

        # The bloom goes down first and the artwork over it, so what is left
        # showing is the halo spilling out around the part being pointed at.
        glow = self._glow_color()
        if glow is not None:
            assert self._highlight_element is not None
            snapshot.push_blur(_GLOW_BLUR)
            cr = snapshot.append_cairo(bounds)
            cr.translate(x, y)
            self._paint_layer(cr, self._highlight_element, glow, scale)
            snapshot.pop()

        cr = snapshot.append_cairo(bounds)
        cr.save()
        cr.translate(x, y)
        self._draw_device(cr, scale)
        cr.restore()

        for child in self._children:
            self.snapshot_child(child.widget, snapshot)

    def _glow_color(self) -> Optional[Gdk.RGBA]:
        """The color the part under the pointer is picked out in, if any."""
        if self._highlight_element is None or self._highlight_strength <= 0.0:
            return None

        color = None
        for child in self._children:
            if child.svg_id == self._highlight_element:
                color = self._palette.color(child.hue)
                break

        rgba = self._accent_color() if color is None else rgb255_to_rgba(color)
        rgba.alpha = _GLOW_ALPHA * self._highlight_strength
        return rgba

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
        self._render_layer(cr, "#Device", scale)

        # LEDs, in the color they are actually configured to emit.
        for led in self._leds:
            color = self._led_paint_color(led)
            if color is not None:
                self._paint_layer(cr, f"#led{led.index}", color, scale)

        # The part the pointer is over, filled in its hotspot's own color so
        # the drawing and the hotspot always agree about which is which.
        glow = self._glow_color()
        if glow is not None:
            assert self._highlight_element is not None
            self._paint_layer(cr, self._highlight_element, glow, scale)

        # Leader lines connecting the artwork to its hotspots.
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

    def _install_pointer_handling(self) -> None:
        # The drawing is the interface: pointing at a part of the device is the
        # same gesture as pointing at its hotspot, and clicking either opens the
        # same dialog.
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_motion)
        motion.connect("leave", self._on_leave)
        self.add_controller(motion)

        click = Gtk.GestureClick()
        click.connect("released", self._on_click_released)
        self.add_controller(click)

    def _on_motion(
        self, _controller: Gtk.EventControllerMotion, x: float, y: float
    ) -> None:
        # Both the hotspots and the parts of the drawing they point at are
        # handled here rather than with a controller per hotspot: motion
        # propagates from the child outwards, so a controller on the stage would
        # otherwise run second and undo whatever the child had just decided.
        svg_id = self._child_at(x, y) or self._element_at(x, y)
        self.set_cursor_from_name("pointer" if svg_id is not None else None)
        self._set_highlight(svg_id)

    def _child_at(self, x: float, y: float) -> Optional[str]:
        """The hotspot under a point in widget coordinates, if any."""
        point = Graphene.Point().init(x, y)
        for child in self._children:
            if not child.widget.get_visible():
                continue
            ok, bounds = child.widget.compute_bounds(self)
            if ok and bounds.contains_point(point):
                return child.svg_id
        return None

    def _on_leave(self, _controller: Gtk.EventControllerMotion) -> None:
        self.set_cursor_from_name(None)
        self._set_highlight(None)

    def _on_click_released(
        self, _gesture: Gtk.GestureClick, _n_press: int, x: float, y: float
    ) -> None:
        svg_id = self._element_at(x, y)
        if svg_id is None:
            return

        for child in self._children:
            if child.svg_id == svg_id:
                child.widget.activate()
                return
        self.emit("element-activated", svg_id)

    # -- hit testing ------------------------------------------------------

    def _element_at(self, x: float, y: float) -> Optional[str]:
        """The artwork element under a point in widget coordinates, if any."""
        if not self._children:
            return None

        scale, x_origin, y_origin, _left, _right = self._layout(
            self.get_width(), self.get_height()
        )
        if scale <= 0.0:
            return None

        # Into the drawing's own coordinates, which is where the element
        # geometry and the hit masks both live.
        art_x = (x - x_origin) / scale
        art_y = (y - y_origin) / scale

        for _area, svg_id in self._hit_candidates(art_x, art_y):
            if self._covers(svg_id, art_x, art_y):
                return svg_id
        return None

    def _element_bbox(self, svg_id: str) -> Optional[Gdk.Rectangle]:
        # Cached at the drawing's own size, so a resize does not invalidate it.
        if svg_id not in self._bboxes:
            self._bboxes[svg_id] = self._layer_geometry(svg_id, 1.0)
        return self._bboxes[svg_id]

    def _hit_candidates(self, x: float, y: float) -> list[tuple[int, str]]:
        # Smallest first: the regions overlap and nest heavily — on a typical
        # mouse the body LED covers most of the area the buttons are drawn on —
        # and the artwork explicitly does not guarantee a useful z-order.
        candidates = []
        for child in self._children:
            rect = self._element_bbox(child.svg_id)
            if rect is None:
                continue
            if (
                rect.x - _HIT_TOLERANCE <= x <= rect.x + rect.width + _HIT_TOLERANCE
                and rect.y - _HIT_TOLERANCE
                <= y
                <= rect.y + rect.height + _HIT_TOLERANCE
            ):
                candidates.append((rect.width * rect.height, child.svg_id))
        candidates.sort()
        return candidates

    def _hit_scale(self) -> float:
        return _HIT_RESOLUTION / max(self._svg_width, self._svg_height)

    def _hit_mask(self, svg_id: str) -> cairo.ImageSurface:
        # Only built for elements the pointer actually reaches, so a device with
        # twenty buttons does not pay for twenty surfaces up front.
        cached = self._hit_masks.get(svg_id)
        if cached is not None:
            return cached

        scale = self._hit_scale()
        surface = cairo.ImageSurface(
            cairo.FORMAT_ARGB32,
            max(1, math.ceil(self._svg_width * scale)),
            max(1, math.ceil(self._svg_height * scale)),
        )
        self._render_layer(cairo.Context(surface), svg_id, scale)
        surface.flush()
        self._hit_masks[svg_id] = surface
        return surface

    def _covers(self, svg_id: str, x: float, y: float) -> bool:
        """Whether an element's own shape covers a point in artwork space.

        Sampled from a rendering of the element rather than tested against its
        outline: some elements are strokes with no fill at all, and those have
        to be hittable too.
        """
        surface = self._hit_mask(svg_id)
        scale = self._hit_scale()
        data = surface.get_data()
        stride = surface.get_stride()
        width, height = surface.get_width(), surface.get_height()

        # A few of the parts — the thumb buttons — are only a handful of pixels
        # wide in the artwork, so accept a near miss rather than an exact one.
        reach = max(1, round(_HIT_TOLERANCE * scale))
        centre_x, centre_y = int(x * scale), int(y * scale)
        for offset_y in range(-reach, reach + 1):
            row = centre_y + offset_y
            if not 0 <= row < height:
                continue
            for offset_x in range(-reach, reach + 1):
                column = centre_x + offset_x
                if not 0 <= column < width:
                    continue
                if data[row * stride + column * 4 + _ALPHA_BYTE] >= _HIT_ALPHA:
                    return True
        return False

    # -- highlighting -----------------------------------------------------

    def _set_highlight(self, svg_id: Optional[str]) -> None:
        if svg_id == self._highlight_target:
            return

        previous = self._highlight_target
        self._highlight_target = svg_id
        for child in self._children:
            if child.svg_id in (previous, svg_id):
                child.widget.set_highlighted(child.svg_id == svg_id)

        if svg_id is not None:
            # Paint it straight away; it is the fade-in that is animated.
            self._highlight_element = svg_id

        if not self._animations_enabled():
            self._highlight_strength = 1.0 if svg_id is not None else 0.0
            if svg_id is None:
                self._highlight_element = None
            self.queue_draw()
            return

        animation = self._highlight_animation
        if animation is None:
            target = Adw.CallbackAnimationTarget.new(self._on_highlight_value)
            animation = Adw.TimedAnimation.new(
                self, 0.0, 1.0, _GLOW_DURATION_MS, target
            )
            animation.set_easing(Adw.Easing.EASE_OUT_CUBIC)
            animation.connect("done", self._on_highlight_done)
            self._highlight_animation = animation

        # reset(), not pause(): play() on a paused animation resumes it from
        # where it stopped, which would run only the tail of the new fade.
        animation.reset()
        animation.set_value_from(self._highlight_strength)
        animation.set_value_to(1.0 if svg_id is not None else 0.0)
        animation.play()

    def _on_highlight_value(self, value: float) -> None:
        self._highlight_strength = value
        self.queue_draw()

    def _on_highlight_done(self, _animation: Adw.TimedAnimation) -> None:
        # Only drop the element once it has finished fading, or the last frames
        # of the fade-out would have nothing to draw.
        if self._highlight_target is None:
            self._highlight_element = None
            self.queue_draw()
