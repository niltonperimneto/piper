# SPDX-License-Identifier: GPL-2.0-or-later

from gettext import gettext as _
from typing import Optional

from .devicestage import DeviceStage, StageMode
from .leddialog import LedDialog
from .ratbagd import RatbagdDevice, RatbagdLed, RatbagdProfile
from .util.color import rgb255_to_rgba
from .util.gobject import connect_signal_with_weak_ref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, GObject, Adw  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/LedsPage.ui")
class LedsPage(Adw.Bin):
    """The stack page exposing the LED configuration.

    The device drawing is shown lit in the colors the LEDs are actually
    configured to emit, so the effect of a change is visible without looking at
    the hardware.
    """

    __gtype_name__ = "LedsPage"

    content: Gtk.Box = Gtk.Template.Child()  # type: ignore
    leds_group: Adw.PreferencesGroup = Gtk.Template.Child()  # type: ignore

    def __init__(
        self, ratbagd_device: RatbagdDevice, profile: RatbagdProfile, *args, **kwargs
    ) -> None:
        """Instantiates a new LedsPage."""
        super().__init__(*args, **kwargs)
        self.init_template()

        self._device = ratbagd_device
        self._profile = profile

        self._stage = DeviceStage(ratbagd_device, mode=StageMode.LIGHTING, spacing=20)
        self._stage.set_halign(Gtk.Align.CENTER)
        self._stage.set_leds(profile.leds)

        # Only worth showing the drawing when it can actually show the LEDs;
        # 20 of the shipped drawings have no LED geometry at all.
        if self._stage.has_led_geometry:
            self.content.prepend(self._stage)

        for led in profile.leds:
            row = Adw.ActionRow(
                title=_("LED {}").format(led.index + 1),
                subtitle=_(RatbagdLed.LED_DESCRIPTION[led.mode]),
                activatable=True,
            )
            swatch = _LedSwatch(led)
            row.add_prefix(swatch)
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


class _LedSwatch(Gtk.DrawingArea):
    """A round chip showing the color an LED is set to."""

    __gtype_name__ = "LedSwatch"

    _SIZE = 20

    def __init__(self, led: RatbagdLed, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._led = led

        self.set_content_width(self._SIZE)
        self.set_content_height(self._SIZE)
        self.set_valign(Gtk.Align.CENTER)
        self.set_draw_func(self._draw)

        for prop in ("mode", "color", "brightness"):
            connect_signal_with_weak_ref(
                self, led, f"notify::{prop}", lambda *_a: self.queue_draw()
            )

    def _draw(
        self, _area: Gtk.DrawingArea, cr, width: int, height: int, *_args
    ) -> None:
        radius = min(width, height) / 2.0
        cr.arc(width / 2.0, height / 2.0, radius, 0, 2 * 3.141592653589793)

        if self._led.mode == RatbagdLed.Mode.OFF:
            # An unlit LED reads as an empty outline rather than a black dot.
            color = self.get_color()
            cr.set_source_rgba(color.red, color.green, color.blue, 0.25)
            cr.set_line_width(1.5)
            cr.stroke()
            return

        color = rgb255_to_rgba(self._led.color)
        cr.set_source_rgba(color.red, color.green, color.blue, 1.0)
        cr.fill()
