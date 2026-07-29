# SPDX-License-Identifier: GPL-2.0-or-later

from gettext import gettext as _
from typing import Optional

import gi

from .ratbagd import RatbagdResolution
from .util.gobject import connect_signal_with_weak_ref

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GObject, Gtk, Adw  # noqa


class ResolutionRow(Adw.ActionRow):
    """An Adw.ActionRow to configure a single resolution: a spin button for
    the DPI value, a button to make it the active resolution and a button to
    remove it from the profile."""

    __gtype_name__ = "ResolutionRow"

    def __init__(self, resolution: RatbagdResolution, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)

        self._resolution = resolution
        self.resolutions = resolution.resolutions
        self._cap_separate_xy = (
            RatbagdResolution.CAP_SEPARATE_XY_RESOLUTION in resolution.capabilities
        )
        self._cap_disable = RatbagdResolution.CAP_DISABLE in resolution.capabilities

        self.set_title(_("DPI {}").format(resolution.index + 1))
        # The row shares a narrow column with a spin button and two buttons, so
        # without this Pango hyphenates the title down two lines ("D-/PI 1").
        self.set_title_lines(1)
        self.set_activatable(False)

        self._active_icon = Gtk.Image(
            icon_name="object-select-symbolic",
            tooltip_text=_("This is the active resolution"),
        )
        self.add_prefix(self._active_icon)

        adjustment = Gtk.Adjustment(
            value=resolution.resolution[0],
            lower=self.resolutions[0],
            upper=self.resolutions[-1],
            step_increment=50,
            page_increment=100,
        )
        self.spin_button = Gtk.SpinButton(
            adjustment=adjustment,
            digits=0,
            snap_to_ticks=True,
            valign=Gtk.Align.CENTER,
            # Five digits covers every resolution ratbagd reports; a sixth only
            # took width away from the title.
            width_chars=5,
        )
        self.spin_button.add_css_class("numeric")
        self.add_suffix(self.spin_button)
        adjustment.connect("value-changed", self._on_value_changed)

        self._active_button = Gtk.Button(
            icon_name="emblem-ok-symbolic",
            valign=Gtk.Align.CENTER,
            tooltip_text=_("Set as the active resolution"),
        )
        self._active_button.add_css_class("flat")
        self._active_button.connect("clicked", self._on_active_button_clicked)
        self.add_suffix(self._active_button)

        self._delete_button = Gtk.Button(
            icon_name="user-trash-symbolic",
            valign=Gtk.Align.CENTER,
            tooltip_text=_("Remove this resolution from the profile"),
        )
        self._delete_button.add_css_class("flat")
        self._delete_button.connect("clicked", self._on_delete_button_clicked)
        self.add_suffix(self._delete_button)

        connect_signal_with_weak_ref(
            self, resolution, "notify::is-active", self._on_status_changed
        )
        connect_signal_with_weak_ref(
            self, resolution, "notify::is-disabled", self._on_status_changed
        )
        connect_signal_with_weak_ref(
            self, resolution, "notify::resolution", self._on_resolution_changed
        )

        self._on_status_changed(resolution, None)

    @property
    def resolution(self) -> RatbagdResolution:
        return self._resolution

    def _on_value_changed(self, adjustment: Gtk.Adjustment) -> None:
        value = adjustment.get_value()

        # Snap to the nearest resolution supported by the device.
        closest = min(self.resolutions, key=lambda supported: abs(supported - value))
        if abs(closest - value) > 0.1:
            adjustment.set_value(closest)
            return

        res = int(closest)
        if res != self._resolution.resolution[0]:
            self._resolution.resolution = (
                (res, res) if self._cap_separate_xy else (res,)
            )

        # Match the spin button step to the gap to the next supported value.
        index = self.resolutions.index(res)
        if index < len(self.resolutions) - 1:
            adjustment.set_step_increment(self.resolutions[index + 1] - res)

    def _on_resolution_changed(
        self, resolution: RatbagdResolution, _pspec: GObject.ParamSpec
    ) -> None:
        value = resolution.resolution[0]
        if self.spin_button.get_value() != value:
            self.spin_button.set_value(value)

    def _on_status_changed(
        self, resolution: RatbagdResolution, _pspec: Optional[GObject.ParamSpec]
    ) -> None:
        is_active = resolution.is_active

        self._active_icon.set_visible(is_active)
        self._active_button.set_visible(not is_active)

        can_delete = self._cap_disable and not is_active and not resolution.is_default
        self._delete_button.set_sensitive(can_delete)

    def _on_active_button_clicked(self, _button: Gtk.Button) -> None:
        self._resolution.set_active()

    def _on_delete_button_clicked(self, _button: Gtk.Button) -> None:
        self._resolution.set_disabled(True)
