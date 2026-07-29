# SPDX-License-Identifier: GPL-2.0-or-later

import sys
from typing import Optional

from .ratbagd import RatbagdDevice, RatbagdProfile, RatbagdResolution
from .resolutionrow import ResolutionRow
from .util.gobject import connect_signal_with_weak_ref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GObject, Gtk  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/ResolutionsGroup.ui")
class ResolutionsGroup(Adw.PreferencesGroup):
    """The resolutions the profile can switch between."""

    __gtype_name__ = "ResolutionsGroup"

    add_resolution_row: Adw.ButtonRow = Gtk.Template.Child()  # type: ignore
    resolutions_listbox: Gtk.ListBox = Gtk.Template.Child()  # type: ignore

    def __init__(
        self, device: RatbagdDevice, profile: RatbagdProfile, *args, **kwargs
    ) -> None:
        """Instantiates a new ResolutionsGroup."""
        super().__init__(*args, **kwargs)
        self.init_template()

        self._device = device
        self._profile = profile
        self._listbox_rows: dict[RatbagdResolution, ResolutionRow] = {}

        for resolution in profile.resolutions:
            if not resolution.is_disabled:
                self._add_resolution_row(resolution)

            connect_signal_with_weak_ref(
                self,
                resolution,
                "notify::is-disabled",
                self._on_resolution_notify_disabled,
            )

        self._update_add_row_state()

    def _add_resolution_row(self, resolution: RatbagdResolution) -> None:
        if resolution in self._listbox_rows:
            return

        row = ResolutionRow(resolution)

        # Insert ordered by resolution index, before the add-resolution row.
        position = 0
        sibling = self.resolutions_listbox.get_first_child()
        while sibling is not None and sibling is not self.add_resolution_row:
            if (
                isinstance(sibling, ResolutionRow)
                and sibling.resolution.index > resolution.index
            ):
                break
            sibling = sibling.get_next_sibling()
            position += 1

        self.resolutions_listbox.insert(row, position)
        self._listbox_rows[resolution] = row

    def _on_resolution_notify_disabled(
        self, resolution: RatbagdResolution, _pspec: GObject.ParamSpec
    ) -> None:
        if resolution.is_disabled:
            row = self._listbox_rows.pop(resolution, None)
            if row is not None:
                self.resolutions_listbox.remove(row)
        else:
            self._add_resolution_row(resolution)

        self._update_add_row_state()

    def _update_add_row_state(self) -> None:
        can_add = any(res.is_disabled for res in self._profile.resolutions)
        self.add_resolution_row.set_visible(can_add)

    @Gtk.Template.Callback("_on_row_activated")
    def _on_row_activated(self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        if row is self.add_resolution_row:
            # Enable the first disabled resolution we find.
            for resolution in self._profile.resolutions:
                if resolution.is_disabled:
                    resolution.set_disabled(False)
                    break


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/ReportRateGroup.ui")
class ReportRateGroup(Adw.PreferencesGroup):
    """How often the device reports movement.

    Hides itself on devices that do not expose the setting, which is most of
    them, so callers can add it unconditionally.
    """

    __gtype_name__ = "ReportRateGroup"

    report_rate_toggles: Adw.ToggleGroup = Gtk.Template.Child()  # type: ignore

    def __init__(self, profile: RatbagdProfile, *args, **kwargs) -> None:
        """Instantiates a new ReportRateGroup."""
        super().__init__(*args, **kwargs)
        self.init_template()

        self._profile = profile

        supported = profile.report_rate != 0 and len(profile.report_rates) != 0
        self.set_visible(supported)
        if not supported:
            return

        for rate in profile.report_rates:
            toggle = Adw.Toggle(name=str(rate), label=str(rate))
            self.report_rate_toggles.add(toggle)

        self._rate_handler = self.report_rate_toggles.connect(
            "notify::active-name", self._on_report_rate_toggled
        )
        self._profile_report_rate_handler = connect_signal_with_weak_ref(
            self,
            profile,
            "notify::report-rate",
            self._on_profile_report_rate_changed,
        )
        self._update_widget_report_rate()

    def _on_report_rate_toggled(
        self, toggles: Adw.ToggleGroup, _pspec: GObject.ParamSpec
    ) -> None:
        name = toggles.get_active_name()
        if name is None:
            return
        with self._profile.handler_block(self._profile_report_rate_handler):
            self._profile.report_rate = int(name)

    def _on_profile_report_rate_changed(
        self, _profile: RatbagdProfile, _pspec: Optional[GObject.ParamSpec]
    ) -> None:
        self._update_widget_report_rate()

    def _update_widget_report_rate(self) -> None:
        rate = self._profile.report_rate
        if rate not in self._profile.report_rates:
            print(
                f"Profile was set to an unsupported report rate: {rate}",
                file=sys.stderr,
            )
            return
        with self.report_rate_toggles.handler_block(self._rate_handler):
            self.report_rate_toggles.set_active_name(str(rate))
