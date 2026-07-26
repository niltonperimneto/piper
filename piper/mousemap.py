# SPDX-License-Identifier: GPL-2.0-or-later

import sys
from typing import List, Optional, Tuple

import cairo
import gi
from lxml import etree

from .ratbagd import RatbagdDevice
from .svg import get_svg

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Rsvg", "2.0")
from gi.repository import Adw, Gdk, Gtk, Graphene, Gsk, Rsvg  # noqa

"""This module contains the MouseMap widget (and its helper class
_MouseMapChild), which is central to the button configuration stack page. The
MouseMap widget draws the device SVG in the center and lays out a bunch of
child widgets relative to the leaders in the device SVG."""

_SVG_NAMESPACES = {
    "sodipodi": "http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd",
    "cc": "http://web.resource.org/cc/",
    "svg": "http://www.w3.org/2000/svg",
    "dc": "http://purl.org/dc/elements/1.1/",
    "xlink": "http://www.w3.org/1999/xlink",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "inkscape": "http://www.inkscape.org/namespaces/inkscape",
}


class _MouseMapChild:
    # A helper class to manage children and their properties.

    def __init__(self, widget: Gtk.Widget, is_left: bool, svg_id: str) -> None:
        self.widget = widget
        self.is_left = is_left
        self.svg_id = svg_id
        self.svg_leader = f"{svg_id}-leader"
        self.svg_path = f"{svg_id}-path"
        self.animation: Optional[Adw.TimedAnimation] = None


class MouseMap(Gtk.Widget):
    """A Gtk.Widget subclass to draw a device SVG with child widgets that
    map to the SVG. The SVG should have objects with identifiers, whose value
    should also be given to the `add` method.
    """

    __gtype_name__ = "MouseMap"

    def __init__(
        self,
        layer: str,
        ratbagd_device: RatbagdDevice,
        spacing: int = 10,
        *args,
        **kwargs,
    ) -> None:
        """Instantiates a new MouseMap."""
        if layer is None:
            raise ValueError("Layer cannot be None")
        if ratbagd_device is None:
            raise ValueError("Device cannot be None")
        try:
            svg_bytes = get_svg(ratbagd_device.model)
            assert svg_bytes is not None
            handle = Rsvg.Handle.new_from_data(svg_bytes)
            assert handle is not None
            self._handle: Rsvg.Handle = handle
            self._svg_data = etree.fromstring(svg_bytes)
        except FileNotFoundError as e:
            raise ValueError("Device has no image or its path is invalid") from e

        super().__init__(*args, **kwargs)

        self.spacing = spacing
        self._layer = layer
        self._device = ratbagd_device
        self._children: List[_MouseMapChild] = []
        self._highlight_element: Optional[str] = None

        dimensions = self._handle.get_dimensions()
        self._svg_width = dimensions.width
        self._svg_height = dimensions.height

        # TODO: remove this when we're out of the transition to toned down SVGs
        device = self._handle.has_sub("#Device")
        buttons = self._handle.has_sub("#Buttons")
        leds = self._handle.has_sub("#LEDs")
        if not device or not buttons or not leds:
            print("Device SVG is incompatible", file=sys.stderr)

    def do_dispose(self) -> None:
        for child in self._children:
            child.widget.unparent()
        self._children = []
        Gtk.Widget.do_dispose(self)

    def add(self, widget: Gtk.Widget, svg_id: str) -> None:
        """Adds the given widget to the map, bound to the given SVG element."""
        svg_leader = f"{svg_id}-leader"
        if (
            widget is None
            or svg_id is None
            or not self._handle.has_sub(svg_id)
            or not self._handle.has_sub(svg_leader)
        ):
            return

        is_left = self._xpath_has_style(svg_leader[1:], "text-align:end")
        child = _MouseMapChild(widget, is_left, svg_id)
        self._children.append(child)

        controller = Gtk.EventControllerMotion()
        controller.connect("enter", self._on_enter, child)
        controller.connect("leave", self._on_leave)
        widget.add_controller(controller)

        widget.set_parent(self)

        # Fade the widget in.
        widget.set_opacity(0.0)
        target = Adw.PropertyAnimationTarget.new(widget, "opacity")
        child.animation = Adw.TimedAnimation.new(widget, 0.0, 1.0, 250, target)
        child.animation.set_easing(Adw.Easing.EASE_OUT_CUBIC)
        child.animation.play()

    def remove(self, widget: Gtk.Widget) -> None:
        """Removes the given widget from the map."""
        for child in self._children:
            if child.widget is widget:
                self._children.remove(child)
                child.widget.unparent()
                break

    def _content_extents(self) -> Tuple[int, int, int]:
        # Returns the natural content extents as (width, height, left_offset),
        # where left_offset is the space taken by the children laid out to the
        # left of the SVG (including spacing).
        width_left = 0
        width_right = 0
        for child in self._children:
            nat_w = child.widget.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
            if child.is_left:
                width_left = max(width_left, nat_w)
            else:
                width_right = max(width_right, nat_w)

        if width_left > 0:
            width_left += self.spacing
        if width_right > 0:
            width_right += self.spacing

        width = self._svg_width + width_left + width_right
        return width, self._svg_height, width_left

    def do_measure(
        self, orientation: Gtk.Orientation, _for_size: int
    ) -> Tuple[int, int, int, int]:
        """Calculates the widget's size."""
        width, height, _left = self._content_extents()
        if orientation == Gtk.Orientation.VERTICAL:
            return height, height, -1, -1
        return width, width, -1, -1

    def _translate_to_origin(self) -> Tuple[int, int]:
        # Returns the coordinates at which to draw the SVG so that the SVG
        # and its children are centered as a block within the allocation.
        width, height, left = self._content_extents()
        x = (self.get_width() - width) / 2 + left
        y = (self.get_height() - height) / 2
        return round(x), round(y)

    def do_size_allocate(self, _width: int, _height: int, _baseline: int) -> None:
        """Assigns a size and position to the child widgets."""
        x_origin, y_origin = self._translate_to_origin()

        for child in self._children:
            if not child.widget.get_visible():
                continue

            ok, svg_rect = self._get_svg_sub_geometry(child.svg_leader)
            if not ok:
                continue

            nat_w = child.widget.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
            nat_h = child.widget.measure(Gtk.Orientation.VERTICAL, nat_w)[1]

            if child.is_left:
                child_x = x_origin + svg_rect.x - self.spacing - nat_w
            else:
                child_x = x_origin + svg_rect.x + self.spacing
            child_y = y_origin + svg_rect.y + 0.5 * svg_rect.height - 0.5 * nat_h

            transform = Gsk.Transform().translate(
                Graphene.Point().init(child_x, child_y)
            )
            child.widget.allocate(nat_w, nat_h, -1, transform)

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        """Draws the device SVG and the child widgets."""
        x, y = self._translate_to_origin()

        bounds = Graphene.Rect().init(0, 0, self.get_width(), self.get_height())
        cr = snapshot.append_cairo(bounds)
        cr.save()
        cr.translate(x, y)
        self._draw_device(cr)
        cr.restore()

        for child in self._children:
            self.snapshot_child(child.widget, snapshot)

    def _on_enter(
        self,
        _controller: Gtk.EventControllerMotion,
        _x: float,
        _y: float,
        child: _MouseMapChild,
    ) -> None:
        # Highlights the element in the SVG to which the given widget belongs.
        self._highlight_element = child.svg_id
        self.queue_draw()

    def _on_leave(self, _controller: Gtk.EventControllerMotion) -> None:
        # Restores the device SVG to its original state.
        if self._highlight_element is None:
            return
        self._highlight_element = None
        self.queue_draw()

    def _xpath_has_style(self, svg_id: str, style: str) -> bool:
        # Checks if the SVG element with the given identifier has the given
        # style attribute set.
        query = f'//svg:rect[@id="{svg_id}"][contains(@style, "{style}")]'
        element = self._svg_data.xpath(query, namespaces=_SVG_NAMESPACES)
        return element is not None and len(element) == 1 and element[0] is not None

    def _get_svg_sub_geometry(self, svg_id: str) -> Tuple[bool, Gdk.Rectangle]:
        # Helper method to get an SVG element's x- and y-coordinates, width and
        # height.
        ret = Gdk.Rectangle()
        ok, svg_pos = self._handle.get_position_sub(svg_id)
        if not ok:
            print(
                "Warning: cannot retrieve element's position:", svg_id, file=sys.stderr
            )
            return ok, ret
        ret.x = svg_pos.x
        ret.y = svg_pos.y

        ok, svg_dim = self._handle.get_dimensions_sub(svg_id)
        if not ok:
            print(
                "Warning: cannot retrieve element's dimensions:",
                svg_id,
                file=sys.stderr,
            )
            return ok, ret
        ret.width = svg_dim.width
        ret.height = svg_dim.height
        return ok, ret

    def _highlight_color(self) -> Gdk.RGBA:
        # The color used to tint the highlighted SVG element: the platform
        # accent color when available, the widget's foreground color otherwise.
        style_manager = Adw.StyleManager.get_default()
        if hasattr(style_manager, "get_accent_color_rgba"):
            return style_manager.get_accent_color_rgba()
        return self.get_color()

    def _draw_device(self, cr: cairo.Context) -> None:
        # Draws the SVG into the Cairo context.
        color = self._highlight_color()
        cr.set_source_rgba(color.red, color.green, color.blue, 0.5)

        self._handle.render_cairo_sub(cr, id="#Device")
        if self._highlight_element is not None:
            highlight_surface = cr.get_target().create_similar(
                cairo.CONTENT_COLOR_ALPHA,
                self._svg_width,
                self._svg_height,
            )
            highlight_context = cairo.Context(highlight_surface)
            self._handle.render_cairo_sub(highlight_context, self._highlight_element)
            cr.mask_surface(highlight_surface, 0, 0)
        for child in self._children:
            self._handle.render_cairo_sub(cr, id=child.svg_path)
            self._handle.render_cairo_sub(cr, id=child.svg_leader)
