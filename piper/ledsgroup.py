# SPDX-License-Identifier: GPL-2.0-or-later

from gettext import gettext as _
from typing import Optional

from .devicestage import DeviceStage
from .leddialog import LedDialog
from .ratbagd import RatbagdDevice, RatbagdLed, RatbagdProfile
from .stagehotspot import StageHotspot
from .util.color import rgb255_to_rgba
from .util.gobject import connect_signal_with_weak_ref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, GObject, Adw  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/LedsGroup.ui")
class LedsGroup(Adw.PreferencesGroup):
    """The LED configuration, as a fallback list.

    LEDs are configured from hotspots on the device drawing, which also shows
    them lit in the colors they are actually set to emit, so the effect of a
    change is visible without looking at the hardware. This group lists the
    same LEDs for the narrow layout, and for LEDs the drawing cannot point at.
    """

    __gtype_name__ = "LedsGroup"

    def __init__(
        self,
        ratbagd_device: RatbagdDevice,
        profile: RatbagdProfile,
        stage: DeviceStage,
        *args,
        **kwargs,
    ) -> None:
        """Instantiates a new LedsGroup."""
        super().__init__(*args, **kwargs)
        self.init_template()

        self._device = ratbagd_device
        self._profile = profile
        self._narrow = False
        self._rows: list[Adw.ActionRow] = []
        self._unplaced: list[RatbagdLed] = []

        for led in profile.leds:
            hotspot = StageHotspot(badge=str(led.index + 1))
            self._on_led_mode_changed(led, None, hotspot)
            hotspot.connect("clicked", self._on_hotspot_clicked, led)
            connect_signal_with_weak_ref(
                self, led, "notify::mode", self._on_led_mode_changed, hotspot
            )
            if not stage.add(hotspot, f"#led{led.index}"):
                self._unplaced.append(led)

            row = Adw.ActionRow(
                title=_("LED {}").format(led.index + 1),
                subtitle=_(RatbagdLed.LED_DESCRIPTION[led.mode]),
                activatable=True,
                title_lines=1,
                subtitle_lines=1,
            )
            swatch = _LedSwatch(led)
            row.add_prefix(swatch)
            row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
            row.connect("activated", self._on_row_activated, led)
            self.add(row)
            self._rows.append(row)

            connect_signal_with_weak_ref(
                self, led, "notify::mode", self._on_led_mode_changed, row
            )

        self._update_row_visibility()

    @staticmethod
    def _describe(led: RatbagdLed) -> str:
        return _("LED {}: {}").format(
            led.index + 1, _(RatbagdLed.LED_DESCRIPTION[led.mode])
        )

    def set_narrow(self, narrow: bool) -> None:
        """Tells the group whether the device drawing is currently shown."""
        if narrow == self._narrow:
            return
        self._narrow = narrow
        self._update_row_visibility()

    def _update_row_visibility(self) -> None:
        # With the drawing on screen its hotspots are the interface, so only
        # the LEDs it cannot point at need a row of their own.
        for led, row in zip(self._profile.leds, self._rows):
            row.set_visible(self._narrow or led in self._unplaced)

        self.set_visible(any(row.get_visible() for row in self._rows))

    def _on_hotspot_clicked(self, _hotspot: StageHotspot, led: RatbagdLed) -> None:
        self._open_dialog(led)

    def _on_led_mode_changed(
        self,
        led: RatbagdLed,
        _pspec: Optional[GObject.ParamSpec],
        target: "Adw.ActionRow | StageHotspot",
    ) -> None:
        # The row already carries "LED N" as its title, so it only needs the
        # mode; the hotspot has room for one line and needs both.
        if isinstance(target, StageHotspot):
            target.set_text(self._describe(led))
        else:
            target.set_subtitle(_(RatbagdLed.LED_DESCRIPTION[led.mode]))

    def _on_row_activated(self, _row: Adw.ActionRow, led: RatbagdLed) -> None:
        self._open_dialog(led)

    def _open_dialog(self, led: RatbagdLed) -> None:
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
