# SPDX-License-Identifier: GPL-2.0-or-later

from gettext import gettext as _
from typing import Optional

from .leddialog import LedDialog
from .mousemap import MouseMap
from .optionbutton import OptionButton
from .ratbagd import RatbagdDevice, RatbagdLed, RatbagdProfile
from .util.gobject import connect_signal_with_weak_ref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, GObject, Adw  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/LedsPage.ui")
class LedsPage(Gtk.ScrolledWindow):
    """The third stack page, exposing the LED configuration."""

    __gtype_name__ = "LedsPage"

    leds_group: Adw.PreferencesGroup = Gtk.Template.Child() # type: ignore

    def __init__(
        self, ratbagd_device: RatbagdDevice, profile: RatbagdProfile, *args, **kwargs
    ) -> None:
        """Instantiates a new LedsPage."""
        super().__init__(*args, **kwargs)
        self.init_template()
        self._device = ratbagd_device

        self._profile = profile
        self._sizegroup = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)

        for led in profile.leds:
            # Create list rows
            row = Adw.ActionRow()
            label = _(RatbagdLed.LED_DESCRIPTION[led.mode])
            row.set_title(_("LED {}").format(led.index + 1))
            row.set_activatable(True)
            row.set_subtitle(label)
            
            self.leds_group.add(row)

            # Configure button - Removed in favor of row activation
            # Add a navigation arrow to indicate interaction
            arrow = Gtk.Image(icon_name="go-next-symbolic")
            row.add_suffix(arrow)
            
            row.connect("activated", self._on_configure_clicked, led)

            connect_signal_with_weak_ref(
                self, led, "notify::mode", self._update_row_subtitle_cb, row
            )


    def set_mouse_map(self, mousemap) -> None:
        mousemap.clear_children()
        
        for led in self._profile.leds:
            mode = _(RatbagdLed.LED_DESCRIPTION[led.mode])
            button = OptionButton(mode)
            button.connect("clicked", self._on_button_clicked, led)

            connect_signal_with_weak_ref(
                self, led, "notify::mode", self._on_led_mode_changed, button
            )

            mousemap.add(button, f"#led{led.index}")
            self._sizegroup.add_widget(button)

    def _update_row_subtitle_cb(self, led, pspec, row):
        mode = _(RatbagdLed.LED_DESCRIPTION[led.mode])
        row.set_subtitle(mode)

    def _on_led_mode_changed(
        self, led: RatbagdLed, pspec: Optional[GObject.ParamSpec], button: OptionButton
    ) -> None:
        mode = _(RatbagdLed.LED_DESCRIPTION[led.mode])
        button.set_label(mode)

    def _on_configure_clicked(self, btn, led):
        self._open_dialog(led)

    def _on_button_clicked(self, button: OptionButton, led: RatbagdLed) -> None:
        self._open_dialog(led)

    def _open_dialog(self, led):
        # Presents the LedDialog
        root = self.get_root()
        # Presents the LedDialog
        dialog = LedDialog(led, transient_for=root)
        dialog.connect("response", self._on_dialog_response, led)
        dialog.present()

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
        dialog.destroy()
