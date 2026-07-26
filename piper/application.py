# SPDX-License-Identifier: GPL-2.0-or-later

from gettext import gettext as _
from typing import Optional

import gi

from .ratbagd import Ratbagd
from .window import Window

gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa


class Application(Adw.Application):
    """An Adw.Application subclass to handle the application's initialization
    and integration with the GNOME stack. It implements the do_startup and
    do_activate methods and is responsible for the application's actions,
    icons, title and lifetime."""

    def __init__(self, ratbagd_api_version: int, version: str) -> None:
        """Instantiates a new Application."""
        super().__init__(
            application_id="org.freedesktop.Piper",
            flags=Gio.ApplicationFlags.FLAGS_NONE,
        )
        GLib.set_application_name("Piper")
        self._required_ratbagd_version = ratbagd_api_version
        self._version = version

    def do_startup(self) -> None:
        """This function is called when the application is first started. All
        initialization should be done here, to prevent doing duplicate work in
        case another window is opened."""
        Adw.Application.do_startup(self)
        self._ratbagd: Optional[Ratbagd] = None

        self._load_stylesheet()

        for name, callback in [("about", self._about), ("quit", self._quit)]:
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)

        self.set_accels_for_action("app.quit", ["<Primary>q"])
        self.set_accels_for_action("win.advanced_settings", ["<Primary>comma"])

    def _load_stylesheet(self) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        provider = Gtk.CssProvider()
        provider.load_from_resource("/org/freedesktop/Piper/style.css")
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def init_ratbagd(self) -> Ratbagd:
        if self._ratbagd is None:
            self._ratbagd = Ratbagd(self._required_ratbagd_version)
        return self._ratbagd

    def do_activate(self) -> None:
        """This function is called when the user requests a new window to be
        opened."""
        window = Window(self.init_ratbagd, application=self)
        window.present()

    def _about(self, _action: Gio.SimpleAction, _param: None) -> None:
        about = Adw.AboutDialog.new()
        about.set_application_name("Piper")
        about.set_application_icon("org.freedesktop.Piper")
        about.set_developer_name(_("The Piper developers"))
        about.set_version(self._version)
        about.set_website("https://github.com/libratbag/piper")
        about.set_issue_url("https://github.com/libratbag/piper/issues")
        about.set_license_type(Gtk.License.GPL_2_0)
        about.set_translator_credits(_("translator-credits"))
        about.present(self.get_active_window())

    def _quit(self, _action: Gio.SimpleAction, _param: None) -> None:
        for window in self.get_windows():
            window.close()
