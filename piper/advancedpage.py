# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Optional

import gi

from .ratbagd import RatbagdProfile
from .util.gobject import connect_signal_with_weak_ref

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GObject, Gtk, Adw  # noqa: E402


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/AdvancedPage.ui")
class AdvancedDialog(Adw.PreferencesDialog):
    """The preferences dialog exposing the advanced device settings."""

    __gtype_name__ = "AdvancedDialog"

    angle_snapping: Adw.SwitchRow = Gtk.Template.Child()  # type: ignore
    debounce: Adw.ComboRow = Gtk.Template.Child()  # type: ignore

    def __init__(self, profile: RatbagdProfile, *args, **kwargs) -> None:
        """Instantiates a new AdvancedDialog."""
        super().__init__(*args, **kwargs)
        self.init_template()

        self._profile = profile

        self.debounce.set_visible(len(profile.debounces) > 0)
        self.debounce.set_model(
            Gtk.StringList.new([str(ms) for ms in profile.debounces])
        )
        self._debounce_handler = self.debounce.connect(
            "notify::selected", self._on_debounce_selected
        )
        self._profile_debounce_handler = connect_signal_with_weak_ref(
            self,
            profile,
            "notify::debounce",
            self._on_profile_debounce_changed,
        )
        self._update_widget_debounce()

        self.angle_snapping.set_visible(profile.angle_snapping != -1)
        self._angle_snapping_handler = self.angle_snapping.connect(
            "notify::active", self._on_angle_snapping_toggled
        )
        self._profile_angle_snapping_handler = connect_signal_with_weak_ref(
            self,
            profile,
            "notify::angle-snapping",
            self._on_profile_angle_snapping_changed,
        )
        self._update_widget_angle_snapping()

    def _on_profile_debounce_changed(
        self, _profile: RatbagdProfile, _pspec: Optional[GObject.ParamSpec]
    ) -> None:
        self._update_widget_debounce()

    def _update_widget_debounce(self) -> None:
        profile = self._profile
        with self.debounce.handler_block(self._debounce_handler):
            if profile.debounce in profile.debounces:
                self.debounce.set_selected(profile.debounces.index(profile.debounce))
            elif len(profile.debounces) > 0:
                self.debounce.set_selected(0)

    def _on_debounce_selected(
        self, row: Adw.ComboRow, _pspec: GObject.ParamSpec
    ) -> None:
        index = row.get_selected()
        profile = self._profile
        if index < len(profile.debounces):
            with profile.handler_block(self._profile_debounce_handler):
                profile.debounce = profile.debounces[index]

    def _on_angle_snapping_toggled(
        self, row: Adw.SwitchRow, _pspec: GObject.ParamSpec
    ) -> None:
        profile = self._profile
        with profile.handler_block(self._profile_angle_snapping_handler):
            profile.angle_snapping = 1 if row.get_active() else 0

    def _on_profile_angle_snapping_changed(
        self, _profile: RatbagdProfile, _pspec: Optional[GObject.ParamSpec]
    ) -> None:
        self._update_widget_angle_snapping()

    def _update_widget_angle_snapping(self) -> None:
        with self.angle_snapping.handler_block(self._angle_snapping_handler):
            self.angle_snapping.set_active(self._profile.angle_snapping == 1)
