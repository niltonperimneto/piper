# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw  # noqa

_WIKI_URL = "https://github.com/libratbag/piper/wiki"


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/ErrorPerspective.ui")
class ErrorPerspective(Adw.NavigationPage):
    """A perspective to present an error condition in a user-friendly manner."""

    __gtype_name__ = "ErrorPerspective"

    button_menu: Gtk.MenuButton = Gtk.Template.Child()  # type: ignore
    status_page: Adw.StatusPage = Gtk.Template.Child()  # type: ignore

    def __init__(self, message: Optional[str] = None, *args, **kwargs) -> None:
        """Instantiates a new ErrorPerspective.

        @param message The error message to display, as str.
        """
        super().__init__(*args, **kwargs)
        self.init_template()
        if message is not None:
            self.set_message(message)

    def set_message(self, message: str) -> None:
        """Sets the error message.

        @param message The error message to display, as str.
        """
        self.status_page.set_title(message)

    def set_detail(self, detail: str) -> None:
        """Sets the detail message.

        @param detail The detail message to display, as str.
        """
        self.status_page.set_description(detail)

    @Gtk.Template.Callback("_on_help_clicked")
    def _on_help_clicked(self, _button: Gtk.Button) -> None:
        root = self.get_root()
        parent = root if isinstance(root, Gtk.Window) else None
        Gtk.UriLauncher.new(_WIKI_URL).launch(parent, None, None)
