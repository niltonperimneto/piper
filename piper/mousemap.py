# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Any, List, Optional, Tuple

import cairo
import gi
import sys
from lxml import etree

from piper.svg import get_svg
from .ratbagd import RatbagdDevice

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Rsvg", "2.0")
from gi.repository import Gdk, GLib, Gtk, GObject, Rsvg, Gsk, Graphene  # noqa

"""This module contains the MouseMap widget (and its helper class
_MouseMapChild), which is central to the button and LED configuration stack
pages. The MouseMap widget draws the device SVG in the center and lays out a
bunch of child widgets relative to the leaders in the device SVG."""


class _MouseMapChild:
    # A helper class to manage children and their properties.

    def __init__(self, widget: Gtk.Widget, is_left: bool, svg_id: str) -> None:
        self._widget = widget
        self._is_left = is_left
        self._svg_id = svg_id
        self._svg_leader = f"{svg_id}-leader"
        self._svg_path = f"{svg_id}-path"

    @property
    def widget(self) -> Gtk.Widget:
        # The widget belonging to this child.
        return self._widget

    @property
    def svg_id(self) -> str:
        # The identifier of the SVG element with which this child's widget is
        # paired.
        return self._svg_id

    @property
    def svg_leader(self) -> str:
        # The identifier of the leader SVG element with which this child's
        # widget is paired.
        return self._svg_leader

    @property
    def svg_path(self) -> str:
        # The identifier of the SVG element's path with which this child's
        # widget is paired.
        return self._svg_path

    @property
    def is_left(self) -> bool:
        # True iff this child's widget is allocated to the left of the SVG.
        return self._is_left


class MouseMap(Gtk.Widget):
    """A Gtk.Widget subclass to draw a device SVG with child widgets that
    map to the SVG. The SVG should have objects with identifiers, whose value
    should also be given to the `add` method.
    """

    __gtype_name__ = "MouseMap"

    __gproperties__ = {
        "spacing": (
            int,
            "spacing",
            "The amount of space between children and the SVG leaders",
            0,
            GLib.MAXINT,
            0,
            GObject.ParamFlags.READABLE,
        ),
    }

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

        Gtk.Widget.__init__(self, *args, **kwargs)

        self.spacing = spacing
        self._layer = layer
        self._device = ratbagd_device
        self._children: List[_MouseMapChild] = []
        self._highlight_element: Optional[str] = None

        # TODO: remove this when we're out of the transition to toned down SVGs
        device = self._handle.has_sub("#Device")
        buttons = self._handle.has_sub("#Buttons")
        leds = self._handle.has_sub("#LEDs")
        if not device or not buttons or not leds:
            print("Device SVG is incompatible", file=sys.stderr)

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
        
        # GTK4 Event Controller for Hover
        controller = Gtk.EventControllerMotion()
        controller.connect("enter", self._on_enter, child)
        controller.connect("leave", self._on_leave)
        widget.add_controller(controller)
        
        widget.set_parent(self)

        # Animation: Fade in
        widget.set_opacity(0.0)
        start_time = GLib.get_monotonic_time()
        duration = 250 * 1000 # 250ms in microseconds

        def _animate_fade_in(widget, frame_clock):
            now = frame_clock.get_frame_time()
            if now < start_time:
                return GLib.SOURCE_CONTINUE
            
            elapsed = now - start_time
            progress = min(elapsed / duration, 1.0)
            
            # Cubic ease-out
            p = progress - 1
            ease = p * p * p + 1
            
            widget.set_opacity(ease)
            
            if progress >= 1.0:
                return GLib.SOURCE_REMOVE
            return GLib.SOURCE_CONTINUE

        widget.add_tick_callback(_animate_fade_in)

    def remove(self, widget: Gtk.Widget) -> None:
        """Removes the given widget from the map."""
        if widget is not None:
            for child in self._children:
                if child.widget == widget:
                    self._children.remove(child)
                    child.widget.unparent()
                    break

    def clear_children(self) -> None:
        """Removes all children from the map."""
        for child in list(self._children):
            self._children.remove(child)
            child.widget.unparent()
        self._highlight_element = None
        self.queue_draw()

    def do_measure(
        self, orientation: Gtk.Orientation, for_size: int
    ) -> Tuple[int, int, int, int]:
        """Calculates the widget's size."""
        if orientation == Gtk.Orientation.VERTICAL:
            # Height calculation
            height = self._handle.get_dimensions().height
            return height, height, -1, -1
        else:
            # Width calculation
            width = self._handle.get_dimensions().width
            
            # Helper to get child natural width
            def get_child_width(child):
                 min_w, nat_w, _, _ = child.widget.measure(Gtk.Orientation.HORIZONTAL, -1)
                 return nat_w

            width_left = [
                get_child_width(child)
                for child in self._children
                if child.is_left
            ]
            width_right = [
                get_child_width(child)
                for child in self._children
                if not child.is_left
            ]
            
            w_left = max(width_left, default=0)
            w_right = max(width_right, default=0)
            
            # width is the SVG width here
            total_width = width + w_left + w_right + self.spacing
            if w_left > 0:
                total_width += self.spacing
                
            return total_width, total_width, -1, -1

    def _translate_to_origin(self, total_width: int, total_height: int) -> Tuple[int, int]:
        # Translates the coordinate system such that the SVG and its buttons
        # will be drawn in the center.
        
        # We need the natural size of the content to center it
        min_w, nat_w, _, _ = self.measure(Gtk.Orientation.HORIZONTAL, -1)
        min_h, nat_h, _, _ = self.measure(Gtk.Orientation.VERTICAL, -1)
        
        # We also need w_left to adjust the x origin (SVG is offset by left widgets)
        def get_child_width(child):
             min_w, nat_w, _, _ = child.widget.measure(Gtk.Orientation.HORIZONTAL, -1)
             return nat_w

        width_left = [
            get_child_width(child)
            for child in self._children
            if child.is_left
        ]
        w_left = max(width_left, default=0)
        
        if w_left > 0:
            w_left += self.spacing

        x = (total_width - nat_w) / 2 + w_left
        y = (total_height - nat_h) / 2 + self.props.border_width # border_width? Removed prop. But wait.
        # If I removed border_width from do_measure, then nat_h doesn't include it. 
        # But centering formula: (Allocated - Content) / 2.
        # If props.border_width is 0 (default/margin handled), then + border_width suggests we might want extra padding?
        # But margin handles outside.
        # So just (total - nat) / 2.
        
        # Verify y calc: (H_alloc - H_content) / 2. This centers content vertically.
        y = (total_height - nat_h) / 2
        
        return round(x), round(y)

    def do_size_allocate(self, width: int, height: int, baseline: int) -> None:
        """Assigns a size and position to the child widgets."""
        x_origin, y_origin = self._translate_to_origin(width, height)
        
        for child in self._children:
            if not child.widget.get_visible():
                continue
            
            ok, svg_rel = self._get_svg_sub_geometry(child.svg_leader)
            if not ok:
                 continue
            svg_rect = svg_rel # Gdk.Rectangle
            
            min_w, nat_w, _, _ = child.widget.measure(Gtk.Orientation.HORIZONTAL, -1)
            min_h, nat_h, _, _ = child.widget.measure(Gtk.Orientation.VERTICAL, nat_w)
            
            child_x = 0
            child_y = 0
            
            if child.is_left:
                child_x = x_origin + svg_rect.x - self.spacing - nat_w
            else:
                child_x = x_origin + svg_rect.x + self.spacing
            
            child_y = (
                y_origin + svg_rect.y + 0.5 * svg_rect.height - 0.5 * nat_h
            )
            
            transform = Gsk.Transform().translate(Graphene.Point().init(child_x, child_y))
            child.widget.allocate(nat_w, nat_h, -1, transform)

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        """Draws the container."""
        # Draw the SVG
        x, y = self._translate_to_origin(self.get_width(), self.get_height())
        
        # We need a cairo context to reuse the existing drawing logic
        # wrapping it in a save/restore block handled by gtk snapshot
        
        # Python binding returns cairo.Context directly
        bounds = Graphene.Rect().init(0, 0, self.get_width(), self.get_height())
        cr = snapshot.append_cairo(bounds)
        
        cr.save()
        cr.translate(x, y)
        self._draw_device(cr)
        cr.restore()
        
        # Propagate snapshot to children
        for child in self._children:
            self.snapshot_child(child.widget, snapshot)

    def do_get_property(self, prop: GObject.ParamSpec) -> Any:
        """Gets a property value.

        @param prop The property to get, as GObject.ParamSpec
        """
        if prop.name == "spacing":
            return self.spacing

        raise AttributeError(f"Unknown property {prop.name}")

    def _on_enter(
        self, controller: Gtk.EventControllerMotion, x: float, y: float, child: _MouseMapChild
    ) -> None:
        # Highlights the element in the SVG to which the given widget belongs.
        self._highlight_element = child.svg_id
        self._redraw_svg_element(child.svg_id)

    def _on_leave(self, controller: Gtk.EventControllerMotion) -> None:
        # Restores the device SVG to its original state.
        old_highlight = self._highlight_element

        if old_highlight is None:
            return

        self._highlight_element = None
        self._redraw_svg_element(old_highlight)

    def _xpath_has_style(self, svg_id: str, style: str) -> bool:
        # Checks if the SVG element with the given identifier has the given
        # style attribute set.
        namespaces = {
            "sodipodi": "http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd",
            "cc": "http://web.resource.org/cc/",
            "svg": "http://www.w3.org/2000/svg",
            "dc": "http://purl.org/dc/elements/1.1/",
            "xlink": "http://www.w3.org/1999/xlink",
            "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
            "inkscape": "http://www.inkscape.org/namespaces/inkscape",
        }
        query = f'//svg:rect[@id="{svg_id}"][contains(@style, "{style}")]'
        element = self._svg_data.xpath(query, namespaces=namespaces)
        return element is not None and len(element) == 1 and element[0] is not None
    
    # helper for size calculation reuse
    def _calculate_width_data(self):
         # ... reuse logic if needed, but do_measure handles it
         pass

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

    def _redraw_svg_element(self, svg_id: str) -> None:
        # Helper method to redraw an element of the SVG image. Attempts to
        # redraw only the element (plus an offset), but will fall back to
        # redrawing the complete SVG.
        x, y = self._translate_to_origin(self.get_width(), self.get_height())
        ok, svg_geom = self._get_svg_sub_geometry(svg_id)
        if not ok:
            svg_width = self._handle.get_dimensions().width
            svg_height = self._handle.get_dimensions().height
            self.queue_draw() # In GTK4 queue_draw_area is mostly queue_draw unless we use GtkSnapshot clipping
        else:
            # queue_draw() is simplest in GTK4.
             self.queue_draw()

    def _translate_to_origin(self, total_width: int, total_height: int) -> Tuple[int, int]:
        # Translates the coordinate system such that the SVG and its buttons
        # will be drawn in the center.
        width_svg = self._handle.get_dimensions().width
        height_svg = self._handle.get_dimensions().height
        
        # Re-calc max left width to center properly
        def get_child_width(child):
             min_w, nat_w, _, _ = child.widget.measure(Gtk.Orientation.HORIZONTAL, -1)
             return nat_w

        width_left = [
            get_child_width(child)
            for child in self._children
            if child.is_left
        ]
        w_left = max(width_left, default=0)
        
        # logic from original: width includes left widgets + SVG + right widgets
        # We want to center the whole block (Widgets+SVG) or just center the SVG visual?
        # Original: x = (allocation.width - width) / 2 + border + width_left
        # 'width' there was total preferred width.
        
        # Let's re-calculate preferred width here or pass it?
        # Using self.get_preferred_size() inside translate is circular if called from measure/allocate logic potentially?
        # But here we probably just want to calculate the offsets based on children natural sizes.
        
        min_w, nat_w, _, _ = self.measure(Gtk.Orientation.HORIZONTAL, -1)
        min_h, nat_h, _, _ = self.measure(Gtk.Orientation.VERTICAL, -1)
        # But calling measure inside allocate/snapshot is fine as it uses cached values usually?
        # Or we can duplicate the simple logic.
        
        if w_left > 0:
            w_left += self.spacing

        x = (total_width - nat_w) / 2 + w_left
        y = (total_height - nat_h) / 2
        return round(x), round(y)

    def _draw_device(self, cr: cairo.Context) -> None:
        # Draws the SVG into the Cairo context.
        style_context = self.get_style_context()
        # In GTK4 get_color() is deprecated/removed. Use lookup_color.
        res, color = style_context.lookup_color("color")
        if not res:
            # Fallback if lookup failed, though it shouldn't for "color"
            color = Gdk.RGBA(0, 0, 0, 1)
        
        cr.set_source_rgba(color.red, color.green, color.blue, 0.5)

        self._handle.render_cairo_sub(cr, id="#Device")
        if self._highlight_element is not None:
            svg_surface = cr.get_target()
            # svg_surface.create_similar might depend on context
            dimensions = self._handle.get_dimensions()
            highlight_surface = svg_surface.create_similar(
                cairo.CONTENT_COLOR_ALPHA,
                dimensions.width,
                dimensions.height,
            )
            highlight_context = cairo.Context(highlight_surface)
            self._handle.render_cairo_sub(highlight_context, self._highlight_element)
            cr.mask_surface(highlight_surface, 0, 0)
        for child in self._children:
            self._handle.render_cairo_sub(cr, id=child.svg_path)
            self._handle.render_cairo_sub(cr, id=child.svg_leader)
