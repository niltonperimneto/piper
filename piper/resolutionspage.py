# SPDX-License-Identifier: GPL-2.0-or-later

from gettext import gettext as _
import sys
from typing import Optional

from .mousemap import MouseMap
from .ratbagd import RatbagdButton, RatbagdDevice, RatbagdProfile, RatbagdResolution
from .resolutionrow import ResolutionRow
from .util.gobject import connect_signal_with_weak_ref

import gi

gi.require_version("Adw", "1")
from gi.repository import Adw, GObject, Gtk, GLib  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/ResolutionsPage.ui")
class ResolutionsPage(Gtk.ScrolledWindow):
    """The first stack page, exposing the resolution configuration with its
    report rate buttons and resolutions list."""

    __gtype_name__ = "ResolutionsPage"

    _resolution_labels = [
        RatbagdButton.ActionSpecial.RESOLUTION_CYCLE_UP,
        RatbagdButton.ActionSpecial.RESOLUTION_CYCLE_DOWN,
        RatbagdButton.ActionSpecial.RESOLUTION_UP,
        RatbagdButton.ActionSpecial.RESOLUTION_DOWN,
        RatbagdButton.ActionSpecial.RESOLUTION_ALTERNATE,
        RatbagdButton.ActionSpecial.RESOLUTION_DEFAULT,
    ]

    add_resolution_row: Gtk.ListBoxRow = Gtk.Template.Child()  # type: ignore
    listbox: Gtk.ListBox = Gtk.Template.Child()  # type: ignore

    rate_1000: Gtk.ToggleButton = Gtk.Template.Child()  # type: ignore
    rate_125: Gtk.ToggleButton = Gtk.Template.Child()  # type: ignore
    rate_250: Gtk.ToggleButton = Gtk.Template.Child()  # type: ignore
    rate_500: Gtk.ToggleButton = Gtk.Template.Child()  # type: ignore
    rate_button_box: Gtk.Box = Gtk.Template.Child()  # type: ignore

    def __init__(
        self, device: RatbagdDevice, profile: RatbagdProfile, *args, **kwargs
    ) -> None:
        """Instantiates a new ResolutionsPage."""
        super().__init__(*args, **kwargs)
        self.init_template()

        self._profile = profile
        self._mousemap: Optional[MouseMap] = None
        # Resolution logic
        self._listbox_rows = {}  # resolution: row
        self._last_activated_row: Optional[ResolutionRow] = None
        self.listbox.set_header_func(self._listbox_header_func)

        # Report Rate logic
        are_report_rates_supported = (
            profile.report_rate != 0 and len(profile.report_rates) != 0
        )
        self.rate_button_box.set_sensitive(are_report_rates_supported)
        self.rate_125.set_sensitive(125 in profile.report_rates)
        self.rate_250.set_sensitive(250 in profile.report_rates)
        self.rate_500.set_sensitive(500 in profile.report_rates)
        self.rate_1000.set_sensitive(1000 in profile.report_rates)

        self._handler_125 = self.rate_125.connect(
            "toggled", self._on_report_rate_toggled, 125
        )
        self._handler_250 = self.rate_250.connect(
            "toggled", self._on_report_rate_toggled, 250
        )
        self._handler_500 = self.rate_500.connect(
            "toggled", self._on_report_rate_toggled, 500
        )
        self._handler_1000 = self.rate_1000.connect(
            "toggled", self._on_report_rate_toggled, 1000
        )

        self._profile_report_rate_changed_handler = connect_signal_with_weak_ref(
            self,
            self._profile,
            "notify::report-rate",
            self._on_profile_report_rate_changed,
        )
        self._update_widget_report_rate()

        for resolution in profile.resolutions:
            if not resolution.is_disabled:
                self._add_resolution_row(resolution)
            
            # Monitor disabled state for all resolutions (to handle add/remove "simulation")
            connect_signal_with_weak_ref(
                self,
                resolution,
                "notify::is-disabled",
                self._on_resolution_notify_disabled
            )

        self._update_add_button_state()

        # Fallback Polling:
        # If DBus signals are not firing (common with some ratbagd versions/drivers),
        # we check manually every 1 second.
        GLib.timeout_add_seconds(1, self._poll_active_resolution)

    def _poll_active_resolution(self) -> bool:
        # Verify active state for all resolutions in the profile
        # This forces a Property Get on the DBus object if the library supports it,
        # or relies on the cached property.
        # Note: GObject Properties are cached. We might need to refresh them if the daemon doesn't signal.
        # But usually we rely on signals.
        # This runs mainly to catch missed signals or init states.
        
        # We can't easily force-refresh the DBus cache without calling Get explicitly.
        # But we can check if the UI state matches the known object state.
        
        for resolution in self._profile.resolutions:
             # Check if row selection matches resolution active state
             if resolution in self._listbox_rows:
                 row = self._listbox_rows[resolution]
                 is_selected = self.listbox.get_selected_row() == row
                 
                 # If resolution thinks it IS active...
                 if resolution.is_active:
                     if not is_selected:
                         print(f"DEBUG: POLLER found disconnected active state for {resolution.index}. Fixing.")
                         self.listbox.select_row(row)
                         row.add_css_class("active-resolution")
                 else:
                     # If resolution thinks it is NOT active
                     if is_selected:
                         # We don't necessarily deselect here because single-selection enforces one.
                         # But we should remove accent.
                         row.remove_css_class("active-resolution")
                         
        return True # Continue polling

    def _listbox_header_func(self, row: Gtk.ListBoxRow, before: Optional[Gtk.ListBoxRow]) -> None:
        if before is None:
            row.set_header(None)
            return

        current = row.get_header()
        if current is None:
            current = Gtk.Separator()
            row.set_header(current)

    def _add_resolution_row(self, resolution: RatbagdResolution) -> None:
        if resolution in self._listbox_rows:
            return 
            
        row = ResolutionRow(resolution, self)
        # We need to insert in the correct order (by index)
        # Loop through children to find insertion point
        index = 0
        current_row = self.listbox.get_first_child()
        # Find the right position based on resolution index
        while current_row:
             if current_row == self.add_resolution_row:
                 break
             # Check if row is ResolutionRow
             if isinstance(current_row, ResolutionRow):
                  if current_row._resolution.index > resolution.index:
                      break
             current_row = current_row.get_next_sibling()
             index += 1
             
        self.listbox.insert(row, index)
        self._listbox_rows[resolution] = row
    
    def _on_resolution_notify_disabled(self, resolution: RatbagdResolution, _pspec: GObject.ParamSpec) -> None:
        if resolution.is_disabled:
            # Remove row
            if resolution in self._listbox_rows:
                row = self._listbox_rows.pop(resolution)
                self.listbox.remove(row)
        else:
            # Add row
            self._add_resolution_row(resolution)
        
        self._update_add_button_state()

    def _update_add_button_state(self) -> None:
        # Check if there are any disabled resolutions we can "add"
        can_add = any(res.is_disabled for res in self._profile.resolutions)
        self.add_resolution_row.set_visible(can_add)
        self.add_resolution_row.set_selectable(False) 
        # Making it non-selectable prevents it from staying "selected/blue" after click

    @Gtk.Template.Callback("on_row_activated")
    def on_row_activated(self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        if row is self.add_resolution_row:
            # Find first disabled resolution and enable it
            for res in self._profile.resolutions:
                if res.is_disabled:
                    res.set_disabled(False)
                    break
            return

        if isinstance(row, ResolutionRow):
            if row is self._last_activated_row:
                self._last_activated_row = None
                row.toggle_revealer()
            else:
                if self._last_activated_row is not None:
                    self._last_activated_row.toggle_revealer()

                self._last_activated_row = row
                row.toggle_revealer()

    def swap_resolutions(self, idx1: int, idx2: int) -> None:
        """Swaps the properties of two resolutions at the given indices."""
        if idx1 == idx2:
            return
            
        # Get the resolutions from the profile (they are sorted by index usually)
        # We need to find them by index to be sure
        res1 = next((r for r in self._profile.resolutions if r.index == idx1), None)
        res2 = next((r for r in self._profile.resolutions if r.index == idx2), None)
        
        if not res1 or not res2:
            return

        # Swap Values
        # 1. DPI
        val1 = res1.resolution
        val2 = res2.resolution
        res1.resolution = val2
        res2.resolution = val1
        
        # 2. Disabled state
        dis1 = res1.is_disabled
        dis2 = res2.is_disabled
        if dis1 != dis2:
            res1.set_disabled(dis2)
            res2.set_disabled(dis1)
            
        # 3. Active state
        act1 = res1.is_active
        act2 = res2.is_active
        if act1 and not act2:
            res2.set_active()
        elif act2 and not act1:
            res1.set_active()
            
        # 4. Default state
        def1 = res1.is_default
        def2 = res2.is_default
        if def1 and not def2:
            res2.set_default()
        elif def2 and not def1:
            res1.set_default()



    def _on_report_rate_toggled(self, button: Gtk.ToggleButton, rate: int) -> None:
        if not button.get_active():
            return
        profile = self._profile
        with profile.handler_block(self._profile_report_rate_changed_handler):
            profile.report_rate = rate

    def _on_profile_report_rate_changed(
        self, profile: RatbagdProfile, pspec: Optional[GObject.ParamSpec]
    ) -> None:
        self._update_widget_report_rate()

    def _update_widget_report_rate(self) -> None:
        with self.rate_125.handler_block(self._handler_125):
            if self._profile.report_rate == 125:
                self.rate_125.set_active(True)
                return

        with self.rate_250.handler_block(self._handler_250):
            if self._profile.report_rate == 250:
                self.rate_250.set_active(True)
                return

        with self.rate_500.handler_block(self._handler_500):
            if self._profile.report_rate == 500:
                self.rate_500.set_active(True)
                return

        with self.rate_1000.handler_block(self._handler_1000):
            if self._profile.report_rate == 1000:
                self.rate_1000.set_active(True)
                return


        print(
            f"Profile was set to a weird report rate: {self._profile.report_rate}",
            file=sys.stderr,
        )    
    def set_mouse_map(self, mousemap) -> None:
        """Configures the shared mousemap for this page."""
        mousemap.clear_children()
        
        # ResolutionsPage uses individual buttons for resolution switching if available
        # We need to map labels to them
        for button in self._profile.buttons:
            if (
                button.action_type == RatbagdButton.ActionType.SPECIAL
                and button.special in self._resolution_labels
            ):
                label = Gtk.Label(
                    label=_(RatbagdButton.SPECIAL_DESCRIPTION[button.special])
                )
                mousemap.add(label, f"#button{button.index}")


