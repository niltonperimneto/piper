# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Tuple

from .ratbagd import RatbagdLed

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GObject, Gtk  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/LedDialog.ui")
class LedDialog(Adw.Window):
    """A Adw.Window subclass to implement the dialog that shows the
    configuration options for the LED effects."""

    __gtype_name__ = "LedDialog"
    
    __gsignals__ = {
        "response": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
    }

    adjustment_brightness: Gtk.Adjustment = Gtk.Template.Child()  # type: ignore
    adjustment_effect_duration: Gtk.Adjustment = Gtk.Template.Child()  # type: ignore
    colorbutton: Gtk.ColorButton = Gtk.Template.Child()  # type: ignore
    colorchooser: Gtk.ColorChooserWidget = Gtk.Template.Child()  # type: ignore
    led_off_image: Gtk.Image = Gtk.Template.Child()  # type: ignore
    stack: Gtk.Stack = Gtk.Template.Child()  # type: ignore
    titlebar: Adw.HeaderBar = Gtk.Template.Child()  # type: ignore
    cancel: Gtk.Button = Gtk.Template.Child() # type: ignore
    apply: Gtk.Button = Gtk.Template.Child() # type: ignore

    def __init__(self, ratbagd_led: RatbagdLed, *args, **kwargs) -> None:
        """Instantiates a new LedDialog.

        @param ratbagd_led The LED to configure, as ratbagd.RatbagdLed.
        """
        super().__init__(*args, **kwargs)
        self.init_template()
        
        self._led = ratbagd_led
        self._modes = {
            "solid": RatbagdLed.Mode.ON,
            "cycle": RatbagdLed.Mode.CYCLE,
            "breathing": RatbagdLed.Mode.BREATHING,
            "off": RatbagdLed.Mode.OFF,
        }

        # Connect HeaderBar buttons to response signal
        self.cancel.connect("clicked", lambda _: self.emit("response", Gtk.ResponseType.CANCEL))
        self.apply.connect("clicked", lambda _: self.emit("response", Gtk.ResponseType.APPLY))

        # AdwWindow doesn't need set_titlebar if template handles it (ToolbarView)
        # But this code manually set it? The UI file has AdwToolbarView.
        # Line 43 of original was self.set_titlebar(self.titlebar). 
        # With AdwWindow and AdwToolbarView, this is not needed and might error.


        mode = self._led.mode
        for k, v in self._modes.items():
            if mode == v:
                self.stack.set_visible_child_name(k)
            if v not in self._led.modes:
                child = self.stack.get_child_by_name(k)
                assert child is not None
                child.set_visible(False)
        rgba = self._get_led_color_as_rgba()
        self.colorchooser.set_rgba(rgba)
        self.colorbutton.set_rgba(rgba)
        self.adjustment_brightness.set_value(self._led.brightness)
        self.adjustment_effect_duration.set_value(self._led.effect_duration)


        self.led_off_image.add_css_class("led-off-image")
        sp = Gtk.CssProvider()
        sp.load_from_data(b".led-off-image { background: #565854}")
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            sp,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

    @Gtk.Template.Callback("_on_change_value")
    def _on_change_value(
        self, scale: Gtk.Scale, scroll: Gtk.ScrollType, value: float
    ) -> bool:
        # Work around the Gtk.Scale not snapping to its step increment.
        step = scale.get_adjustment().get_step_increment()
        scale.set_value(int(round(value / step) * step))
        return True

    def _get_led_color_as_rgba(self) -> Gdk.RGBA:
        # Helper function to convert ratbagd's 0-255 color range to a Gdk.RGBA
        # with a 0.0-1.0 color range.
        r, g, b = self._led.color
        return Gdk.RGBA(r / 255.0, g / 255.0, b / 255.0, 1.0)

    @GObject.Property
    def mode(self) -> RatbagdLed.Mode:
        visible_child = self.stack.get_visible_child_name()
        assert visible_child is not None
        return self._modes[visible_child]

    @GObject.Property
    def color(self) -> Tuple[float, float, float]:
        if self.mode == RatbagdLed.Mode.ON:
            rgba = self.colorchooser.get_rgba()
        else:
            rgba = self.colorbutton.get_rgba()
        return (rgba.red * 255.0, rgba.green * 255.0, rgba.blue * 255.0)

    @GObject.Property
    def brightness(self) -> float:
        return self.adjustment_brightness.get_value()

    @GObject.Property
    def effect_duration(self) -> float:
        return self.adjustment_effect_duration.get_value()
