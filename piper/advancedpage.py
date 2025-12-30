# SPDX-License-Identifier: GPL-2.0-or-later

import sys
from typing import Optional
import gi

from .mousemap import MouseMap
from .ratbagd import RatbagdDevice, RatbagdProfile
from .util.gobject import connect_signal_with_weak_ref

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GObject, Gtk, Adw  # noqa: E402


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/AdvancedPage.ui")
class AdvancedPage(Gtk.Box):
    """
    Advanced settings stack.
    """

    __gtype_name__ = "AdvancedPage"

    angle_snapping: Adw.SwitchRow = Gtk.Template.Child()  # type: ignore
    debounce: Adw.ComboRow = Gtk.Template.Child()  # type: ignore

    def __init__(
        self, device: RatbagdDevice, profile: RatbagdProfile, *args, **kwargs
    ) -> None:
        """Instantiates a new AdvancedPage."""
        super().__init__(*args, **kwargs)
        self.init_template()

        self._profile = profile

        # AdwComboRow handles model internally if we use a simple string list,
        # but to set it up we need a Gtk.StringList
        debounces_str = [str(ms) for ms in profile.debounces]
        self.debounce.set_model(Gtk.StringList.new(debounces_str))
        
        self._handler_debounce = self.debounce.connect(
            "notify::selected", self._on_debounce_combo_changed
        )

        self._profile_debounce_time_changed_handler = connect_signal_with_weak_ref(
            self,
            self._profile,
            "notify::debounce",
            self._on_profile_debounce_time_changed,
        )
        self._update_widget_debounce_time()

        profile = self._profile

        # AdwSwitchRow uses active property like Switch
        self._angle_snapping_switch_handler = self.angle_snapping.connect(
            "notify::active", self._on_angle_snapping_switch_state_set
        )

        self.angle_snapping.set_sensitive(profile.angle_snapping != -1)

        self._profile_angle_snapping_changed_handler = connect_signal_with_weak_ref(
            self,
            self._profile,
            "notify::angle-snapping",
            self._on_profile_angle_snapping_changed,
        )
        self._update_widget_angle_snapping()


    def set_mouse_map(self, mousemap) -> None:
        """Configures the shared mousemap for this page."""
        mousemap.clear_children()
        # Advanced page doesn't currently put anything on the map



    def _on_profile_debounce_time_changed(
        self, profile: RatbagdProfile, pspec: Optional[GObject.ParamSpec]
    ) -> None:
        self._update_widget_debounce_time()

    def _update_widget_debounce_time(self) -> None:
        profile = self._profile

        with self.debounce.handler_block(self._handler_debounce):
            if profile.debounce in profile.debounces:
                idx = profile.debounces.index(profile.debounce)
                self.debounce.set_selected(idx)
            else:
                self.debounce.set_selected(0) # Default to first?

    def _on_debounce_combo_changed(self, row: Adw.ComboRow, pspec: GObject.ParamSpec) -> None:
        idx = row.get_selected()
        if idx == -1: return 
        
        profile = self._profile
        # Only notify if valid index
        if idx < len(profile.debounces):
            with profile.handler_block(self._profile_debounce_time_changed_handler):
                profile.debounce = profile.debounces[idx]

    def _on_angle_snapping_switch_state_set(
        self, row: Adw.SwitchRow, pspec: GObject.ParamSpec
    ) -> None:
        state = row.get_active()
        profile = self._profile
        with profile.handler_block(self._profile_angle_snapping_changed_handler):
            profile.angle_snapping = 1 if state else 0

    def _on_profile_angle_snapping_changed(
        self, profile: RatbagdProfile, pspec: Optional[GObject.ParamSpec]
    ) -> None:
        self._update_widget_angle_snapping()

    def _update_widget_angle_snapping(self) -> None:
        with self.angle_snapping.handler_block(self._angle_snapping_switch_handler):
            self.angle_snapping.set_active(self._profile.angle_snapping == 1)
