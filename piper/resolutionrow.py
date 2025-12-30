# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Optional

import gi

from .ratbagd import RatbagdResolution
from .util.gobject import connect_signal_with_weak_ref

gi.require_version("Gtk", "4.0")
from gi.repository import GObject, Gdk, Gtk, GLib  # noqa


class _DPIEntry(Gtk.Entry, Gtk.Editable):
    """
    A subclass of Gtk.Entry with an overridden method for input validation.

    This class addresses a specific bug in the handling of parameters in pygobject when
    using signals. For Gtk.Entry, the 'position' parameter is incorrect when handling
    the 'insert-text' signal, causing an assertion warning to be logged. By using this
    subclass, we can override the 'insert-text' logic to correctly handle the position
    parameter and avoid the warning.

    Inheriting from Gtk.Editable in addition to Gtk.Entry ensures that the overridden
    method applies only to instances of this class, rather than affecting all
    Gtk.Entry objects in the application.
    """

    __gtype_name__ = "DPIEntry"

    def do_insert_text(self, new_text: str, new_text_length: int, position: int) -> int:
        """Overrides the default Gtk.Editable insert-text handler to validate numerical
        input."""
        if not new_text.isdigit():
            self.stop_emission("insert-text")
            return position

        self.get_buffer().insert_text(position, new_text, new_text_length)
        return position + new_text_length


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/ResolutionRow.ui")
class ResolutionRow(Gtk.ListBoxRow):
    """A Gtk.ListBoxRow subclass containing the widgets to configure a
    resolution."""

    __gtype_name__ = "ResolutionRow"

    active_button: Gtk.Button = Gtk.Template.Child()  # type: ignore
    active_label: Gtk.Label = Gtk.Template.Child()  # type: ignore
    delete_button: Gtk.Button = Gtk.Template.Child()  # type: ignore
    dpi_label: Gtk.Label = Gtk.Template.Child()  # type: ignore
    dpi_entry: _DPIEntry = Gtk.Template.Child()  # type: ignore
    revealer: Gtk.Revealer = Gtk.Template.Child()  # type: ignore
    scale: Gtk.Scale = Gtk.Template.Child()  # type: ignore

    CAP_SEPARATE_XY_RESOLUTION = False
    CAP_DISABLE = False

    def __init__(
        self, resolution: RatbagdResolution, resolutions_page, *args, **kwargs
    ) -> None:
        Gtk.ListBoxRow.__init__(self, *args, **kwargs)

        self.resolutions_page = resolutions_page
        self._resolution = resolution
        self.resolutions = resolution.resolutions
        self._scale_handler = self.scale.connect(
            "value-changed", self._on_scale_value_changed
        )
        
        self._active_handler = connect_signal_with_weak_ref(
            self, resolution, "notify::is-active", self._on_status_changed
        )
        self._disabled_handler = connect_signal_with_weak_ref(
            self, resolution, "notify::is-disabled", self._on_status_changed
        )
        connect_signal_with_weak_ref(
            self, resolution, "notify::resolution", self._on_profile_resolution_changed
        )

        # Get resolution capabilities and update internal values.
        if RatbagdResolution.CAP_SEPARATE_XY_RESOLUTION in resolution.capabilities:
            self.CAP_SEPARATE_XY_RESOLUTION = True
        if RatbagdResolution.CAP_DISABLE in resolution.capabilities:
            self.CAP_DISABLE = True

        # Set initial values for the UI.
        res = resolution.resolution[0]
        minres = resolution.resolutions[0]
        maxres = resolution.resolutions[-1]
        res_num_chars = len(str(maxres))

        # Set the max width and length for the DPI text boxes, based on the max res value.
        self.dpi_entry.set_width_chars(res_num_chars)
        self.dpi_entry.set_max_length(res_num_chars)

        with self.scale.handler_block(self._scale_handler):
            self.scale.props.adjustment.configure(res, minres, maxres, 50, 50, 0)
            self.scale.set_value(res)
            
        # GTK4 Scroll Controller to block scroll on scale
        scroll_controller = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        scroll_controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        scroll_controller.connect("scroll", self._on_scroll)
        self.scale.add_controller(scroll_controller)
        
        # GTK4 Focus Controller for DPI entry
        focus_controller = Gtk.EventControllerFocus()
        focus_controller.connect("enter", self._on_dpi_entry_focus_enter)
        focus_controller.connect("leave", self._on_dpi_entry_focus_leave)
        self.dpi_entry.add_controller(focus_controller)

        # Initial Status Update
        self._on_status_changed(resolution, _pspec=None)

        # Drag and Drop
        self.drag_source = Gtk.DragSource.new()
        self.drag_source.set_actions(Gdk.DragAction.MOVE)
        self.drag_source.connect("prepare", self._on_drag_prepare)
        self.drag_source.connect("drag-begin", self._on_drag_begin)
        self.drag_source.connect("drag-end", self._on_drag_end)
        self.add_controller(self.drag_source)

        self.drop_target = Gtk.DropTarget.new(GObject.TYPE_INT, Gdk.DragAction.MOVE)
        self.drop_target.connect("drop", self._on_drop)
        self.drop_target.connect("enter", self._on_drag_enter)
        self.drop_target.connect("leave", self._on_drag_leave)
        self.add_controller(self.drop_target)
        
        # CSS for drag hover
        provider = Gtk.CssProvider()
        css = """
        .drag-hover {
            background-color: alpha(@theme_selected_bg_color, 0.3);
            border-radius: 6px;
            transition: background-color 200ms cubic-bezier(0.25, 0.46, 0.45, 0.94);
        }
        """
        provider.load_from_data(css.encode())
        Gtk.StyleContext.add_provider_for_display(
             Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _on_drag_prepare(self, source: Gtk.DragSource, x: float, y: float) -> Optional[Gdk.ContentProvider]:
        paintable = Gtk.WidgetPaintable.new(self)
        # Center the icon on the cursor to avoid coordinate issues
        source.set_icon(paintable, self.get_width() // 2, self.get_height() // 2)
        
        value = GLib.Variant("i", self._resolution.index) 
        # Using index as the data
        return Gdk.ContentProvider.new_for_value(self._resolution.index)

    def _on_drag_begin(self, source: Gtk.DragSource, drag: Gdk.Drag) -> None:
        self.set_opacity(0.0)

    def _on_drag_end(self, source: Gtk.DragSource, drag: Gdk.Drag, delete_data: bool) -> None:
        self.set_opacity(1.0)
        
    def _on_drag_enter(self, target: Gtk.DropTarget, x: float, y: float) -> Gdk.DragAction:
        self.add_css_class("drag-hover")
        return Gdk.DragAction.MOVE

    def _on_drag_leave(self, target: Gtk.DropTarget) -> None:
        self.remove_css_class("drag-hover")

    def _on_drop(self, target: Gtk.DropTarget, value: any, x: float, y: float) -> bool:
        self.remove_css_class("drag-hover")
        source_index = value
        target_index = self._resolution.index
        
        if source_index == target_index:
             return False
             
        self.resolutions_page.swap_resolutions(source_index, target_index)
        return True

    @Gtk.Template.Callback("_on_change_value")
    def _on_change_value(
        self, scale: Gtk.Scale, scroll: Gtk.ScrollType, value: float
    ) -> bool:
        # Cursor-controlled slider may get out of the GtkAdjustment's range.
        value = min(max(self.resolutions[0], value), self.resolutions[-1])

        # Find the nearest permitted value to our Gtk.Scale value.
        lo = max(r for r in self.resolutions if r <= value)
        hi = min(r for r in self.resolutions if r >= value)

        value = lo if value - lo < hi - value else hi

        scale.set_value(value)
        self.dpi_entry.set_text(str(value))

        # libratbag provides a fake-exponential range with the deltas
        # increasing as the resolution goes up. Make sure we set our
        # steps to the next available value.
        idx = self.resolutions.index(value)
        if idx < len(self.resolutions) - 1:
            delta = self.resolutions[idx + 1] - self.resolutions[idx]
            scale.props.adjustment.set_step_increment(delta)
            scale.props.adjustment.set_page_increment(delta)

        return True

    @Gtk.Template.Callback("_on_delete_button_clicked")
    def _on_delete_button_clicked(self, button: Gtk.Button) -> None:
        # The delete button has been clicked, disable resolution.
        self._resolution.set_disabled(True)

        # Update UI - ResolutionsPage handles removing the row


    @Gtk.Template.Callback("_on_active_button_clicked")
    def _on_active_button_clicked(self, _togglebutton: Gtk.Button) -> None:
        # The set active button has been clicked, update RatbagdResolution.
        self._resolution.set_active()

    def _on_scroll(self, controller: Gtk.EventControllerScroll, dx: float, dy: float) -> bool:
        # Prevent a scroll in the list to get caught by the scale.
        return True

    def _on_scale_value_changed(self, scale: Gtk.Scale) -> None:
        # The scale has been moved, update RatbagdResolution's resolution.
        res = int(scale.get_value())
        self._on_dpi_values_changed(res=res)

    def _on_status_changed(
        self, resolution: RatbagdResolution, _pspec: Optional[GObject.ParamSpec]
    ) -> None:
        # The resolution's status changed, update UI.
        self._on_dpi_values_changed()
        if resolution.is_active:
            self.active_label.set_visible(True)
            self.active_button.set_sensitive(False)
            self.delete_button.set_sensitive(False)
        else:
            self.active_label.set_visible(False)
            self.active_button.set_sensitive(True)
            if self.CAP_DISABLE:
                self.delete_button.set_sensitive(not resolution.is_default and not resolution.is_disabled)
                if resolution.is_disabled:
                    # Logic is handled by ResolutionsPage removing the row, 
                    # but if it stays for some reason, ensure it looks disabled.
                    self.active_button.set_sensitive(False)
                    self.dpi_label.set_sensitive(False)
                    self.dpi_entry.set_sensitive(False)
                    self.scale.set_sensitive(False)
                else:
                    self.dpi_label.set_sensitive(True)
                    self.dpi_entry.set_sensitive(True)
                    self.scale.set_sensitive(True)

    def toggle_revealer(self) -> None:
        # Toggles the revealer to show or hide the configuration widgets.
        reveal = not self.revealer.get_reveal_child()
        self.revealer.set_reveal_child(reveal)
        if reveal:
            self.dpi_entry.grab_focus()

    def _on_dpi_values_changed(self, res: Optional[int] = None) -> None:
        # Freeze the notify::resolution signal from firing and
        # update DPI text box and resolution values.
        if res is None:
            res = self._resolution.resolution[0]
        new_res = (res, res) if self.CAP_SEPARATE_XY_RESOLUTION else (res,)
        self.dpi_entry.set_text(str(res))

        # Only update new resolution if changed
        if new_res != self._resolution.resolution:
            self._resolution.resolution = new_res

    @Gtk.Template.Callback("_on_dpi_entry_activate")
    def _on_dpi_entry_activate(self, entry: Gtk.Entry) -> None:
        # The DPI entry has been changed, update the scale and RatbagdResolution's resolution.
        try:
            res = int(entry.get_text())
            # Get the resolution closest to what has been entered
            closest_res = min(self.resolutions, key=lambda x: abs(x - res))
            entry.set_text(str(closest_res))
            self._on_dpi_values_changed(res=closest_res)

            with self.scale.handler_block(self._scale_handler):
                self.scale.set_value(res)
        except ValueError:
            # If the input is not a valid integer, reset to the current value.
            entry.set_text(str(self._resolution.resolution[0]))

    def _on_dpi_entry_focus_enter(self, controller: Gtk.EventControllerFocus):
        if not self.revealer.get_reveal_child():
             self.resolutions_page.on_row_activated(None, self)

    def _on_dpi_entry_focus_leave(self, controller: Gtk.EventControllerFocus):
        # Apply the DPI value on focus out
        self._on_dpi_entry_activate(self.dpi_entry)

    def _on_profile_resolution_changed(
        self, resolution: RatbagdResolution, _pspec: GObject.ParamSpec
    ) -> None:
        with self.scale.handler_block(self._scale_handler):
            res = resolution.resolution[0]
            self.scale.set_value(res)
            self.dpi_entry.set_text(str(res))
