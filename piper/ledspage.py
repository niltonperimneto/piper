# SPDX-License-Identifier: GPL-2.0-or-later

from gettext import gettext as _
from typing import Optional

from .leddialog import LedDialog
from .ratbagd import RatbagdDevice, RatbagdLed, RatbagdProfile
from .util.gobject import connect_signal_with_weak_ref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, GObject, Adw  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/LedsPage.ui")
class LedsPage(Adw.PreferencesPage):
    """The stack page exposing the LED configuration."""

    __gtype_name__ = "LedsPage"

    leds_group: Adw.PreferencesGroup = Gtk.Template.Child()  # type: ignore

    def __init__(
        self, ratbagd_device: RatbagdDevice, profile: RatbagdProfile, *args, **kwargs
    ) -> None:
        """Instantiates a new LedsPage."""
        super().__init__(*args, **kwargs)
        self.init_template()

        self._device = ratbagd_device
        self._profile = profile

        for led in profile.leds:
            row = Adw.ActionRow(
                title=_("LED {}").format(led.index + 1),
                subtitle=_(RatbagdLed.LED_DESCRIPTION[led.mode]),
                activatable=True,
            )
            row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
            row.connect("activated", self._on_row_activated, led)
            self.leds_group.add(row)

            connect_signal_with_weak_ref(
                self, led, "notify::mode", self._on_led_mode_changed, row
            )

    def _on_led_mode_changed(
        self,
        led: RatbagdLed,
        _pspec: Optional[GObject.ParamSpec],
        row: Adw.ActionRow,
    ) -> None:
        row.set_subtitle(_(RatbagdLed.LED_DESCRIPTION[led.mode]))

    def _on_row_activated(self, _row: Adw.ActionRow, led: RatbagdLed) -> None:
        dialog = LedDialog(led, title=_("LED {}").format(led.index + 1))
        dialog.connect("response", self._on_dialog_response, led)
        dialog.present(self.get_root())

    def _on_dialog_response(
        self, dialog: LedDialog, response: Gtk.ResponseType, led: RatbagdLed
    ) -> None:
        # The user either pressed cancel or apply. If it's apply, apply the
        # changes before closing the dialog, otherwise just close the dialog.
        if response == Gtk.ResponseType.APPLY:
            led.mode = dialog.mode
            led.color = dialog.color
            led.brightness = dialog.brightness
            led.effect_duration = dialog.effect_duration
        dialog.close()
