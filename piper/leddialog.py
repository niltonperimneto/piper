# SPDX-License-Identifier: GPL-2.0-or-later

from gettext import gettext as _
from typing import Tuple

from .ratbagd import RatbagdLed

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GObject, Gtk  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/LedDialog.ui")
class LedDialog(Adw.Dialog):
    """An Adw.Dialog to configure the color and effect of an LED."""

    __gtype_name__ = "LedDialog"

    __gsignals__ = {
        "response": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
    }

    adjustment_brightness: Gtk.Adjustment = Gtk.Template.Child()  # type: ignore
    adjustment_effect_duration: Gtk.Adjustment = Gtk.Template.Child()  # type: ignore
    apply: Gtk.Button = Gtk.Template.Child()  # type: ignore
    cancel: Gtk.Button = Gtk.Template.Child()  # type: ignore
    colorbutton: Gtk.ColorDialogButton = Gtk.Template.Child()  # type: ignore
    mode_toggles: Adw.ToggleGroup = Gtk.Template.Child()  # type: ignore
    row_brightness: Adw.ActionRow = Gtk.Template.Child()  # type: ignore
    row_color: Adw.ActionRow = Gtk.Template.Child()  # type: ignore
    row_effect_duration: Adw.SpinRow = Gtk.Template.Child()  # type: ignore
    settings_group: Adw.PreferencesGroup = Gtk.Template.Child()  # type: ignore

    _MODES = {
        "solid": RatbagdLed.Mode.ON,
        "cycle": RatbagdLed.Mode.CYCLE,
        "breathing": RatbagdLed.Mode.BREATHING,
        "off": RatbagdLed.Mode.OFF,
    }

    def __init__(self, ratbagd_led: RatbagdLed, *args, **kwargs) -> None:
        """Instantiates a new LedDialog.

        @param ratbagd_led The LED to configure, as ratbagd.RatbagdLed.
        """
        super().__init__(*args, **kwargs)
        self.init_template()

        self._led = ratbagd_led

        self.cancel.connect(
            "clicked", lambda _button: self.emit("response", Gtk.ResponseType.CANCEL)
        )
        self.apply.connect(
            "clicked", lambda _button: self.emit("response", Gtk.ResponseType.APPLY)
        )

        labels = {
            "solid": _("Solid"),
            "cycle": _("Cycle"),
            "breathing": _("Breathing"),
            "off": _("Off"),
        }
        for name, mode in self._MODES.items():
            if mode in self._led.modes:
                self.mode_toggles.add(Adw.Toggle(name=name, label=labels[name]))

        self.mode_toggles.connect("notify::active-name", self._on_mode_changed)
        for name, mode in self._MODES.items():
            if mode == self._led.mode:
                self.mode_toggles.set_active_name(name)
                break

        self.colorbutton.set_rgba(self._get_led_color_as_rgba())
        self.adjustment_brightness.set_value(self._led.brightness)
        self.adjustment_effect_duration.set_value(self._led.effect_duration)
        self._update_row_visibility()

    def _on_mode_changed(
        self, _toggles: Adw.ToggleGroup, _pspec: GObject.ParamSpec
    ) -> None:
        self._update_row_visibility()

    def _update_row_visibility(self) -> None:
        mode = self.mode
        self.row_color.set_visible(
            mode in (RatbagdLed.Mode.ON, RatbagdLed.Mode.BREATHING)
        )
        self.row_brightness.set_visible(
            mode in (RatbagdLed.Mode.CYCLE, RatbagdLed.Mode.BREATHING)
        )
        self.row_effect_duration.set_visible(
            mode in (RatbagdLed.Mode.CYCLE, RatbagdLed.Mode.BREATHING)
        )
        self.settings_group.set_visible(mode is not RatbagdLed.Mode.OFF)

    def _get_led_color_as_rgba(self) -> Gdk.RGBA:
        # Helper function to convert ratbagd's 0-255 color range to a Gdk.RGBA
        # with a 0.0-1.0 color range.
        red, green, blue = self._led.color
        return Gdk.RGBA(red / 255.0, green / 255.0, blue / 255.0, 1.0)

    @GObject.Property
    def mode(self) -> RatbagdLed.Mode:
        active_name = self.mode_toggles.get_active_name()
        if active_name is None:
            return self._led.mode
        return self._MODES[active_name]

    @GObject.Property
    def color(self) -> Tuple[float, float, float]:
        rgba = self.colorbutton.get_rgba()
        return (rgba.red * 255.0, rgba.green * 255.0, rgba.blue * 255.0)

    @GObject.Property
    def brightness(self) -> float:
        return self.adjustment_brightness.get_value()

    @GObject.Property
    def effect_duration(self) -> float:
        return self.adjustment_effect_duration.get_value()
