# SPDX-License-Identifier: GPL-2.0-or-later

from gettext import gettext as _
from typing import Callable, List, Optional

from .errorperspective import ErrorPerspective
from .mouseperspective import MousePerspective
from .welcomeperspective import WelcomePerspective
from .ratbagd import (
    Ratbagd,
    RatbagdDevice,
    RatbagdIncompatibleError,
    RatbagdUnavailableError,
)

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GLib, Gtk, Gio, Adw  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/Window.ui")
class Window(Adw.ApplicationWindow):
    """The main application window. It presents one of three perspectives in
    an AdwNavigationView: the welcome perspective to select a device, the
    mouse perspective to configure it, and the error perspective for any
    error conditions."""

    __gtype_name__ = "Window"

    primary_menu: Gio.Menu = Gtk.Template.Child()  # type: ignore
    navigation_view: Adw.NavigationView = Gtk.Template.Child()  # type: ignore
    toast_overlay: Adw.ToastOverlay = Gtk.Template.Child()  # type: ignore

    def __init__(self, init_ratbagd_cb: Callable[[], Ratbagd], *args, **kwargs) -> None:
        """Instantiates a new Window.

        @param init_ratbagd_cb Callable returning the ratbagd.Ratbagd instance
        to connect to.
        """
        super().__init__(*args, **kwargs)
        self.init_template()

        self.set_icon_name("org.freedesktop.Piper")

        self._closing = False
        self._ratbag: Optional[Ratbagd] = None
        self._mouse_perspective: Optional[MousePerspective] = None

        self._setup_actions()

        self._error_perspective = ErrorPerspective()
        self._error_perspective.button_menu.set_menu_model(self.primary_menu)

        try:
            ratbag = init_ratbagd_cb()
        except RatbagdUnavailableError:
            self._present_error_perspective(
                _("Cannot connect to ratbagd"),
                _(
                    "Please make sure ratbagd is running and your user is in the required group"
                ),
            )
            return
        except RatbagdIncompatibleError as e:
            self._present_error_perspective(
                _(
                    "Incompatible ratbagd API version (required: {}, provided: {})"
                ).format(e.required_version, e.ratbagd_version),
                _("Please update both piper and libratbag to the latest versions"),
            )
            return

        self._ratbag = ratbag

        self._welcome_perspective = WelcomePerspective()
        self._welcome_perspective.button_menu.set_menu_model(self.primary_menu)
        self._welcome_perspective.connect("device-selected", self._on_device_selected)

        self._mouse_perspective = MousePerspective()
        self._mouse_perspective.button_menu.set_menu_model(self.primary_menu)

        self.navigation_view.connect("popped", self._on_page_popped)

        ratbag.connect("device-added", self._on_device_added)
        ratbag.connect("device-removed", self._on_device_removed)
        ratbag.connect("daemon-disappeared", self._on_daemon_disappeared)

        if len(ratbag.devices) == 0:
            self._present_error_perspective(
                _("Cannot find any devices"),
                _("Please make sure your device is supported and plugged in"),
            )
        elif len(ratbag.devices) == 1:
            self._present_mouse_perspective(ratbag.devices[0])
        else:
            self._present_welcome_perspective()

    def _setup_actions(self) -> None:
        action = Gio.SimpleAction.new("advanced_settings", None)
        action.connect("activate", self._on_advanced_settings_action)
        action.set_enabled(False)
        self.add_action(action)

    def do_close_request(self) -> bool:
        if self._closing:
            return False

        mouse_perspective = self._mouse_perspective
        if mouse_perspective is None or mouse_perspective.can_shutdown:
            return False

        dialog = Adw.AlertDialog.new(
            _("Discard Changes?"),
            _("The device has unsaved changes that will be lost when quitting"),
        )
        dialog.add_response("cancel", _("_Cancel"))
        dialog.add_response("discard", _("_Discard"))
        dialog.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(_dialog: Adw.AlertDialog, response: str) -> None:
            if response == "discard":
                self._closing = True
                self.close()

        dialog.connect("response", on_response)
        dialog.present(self)
        return True

    def add_toast(self, message: str) -> None:
        """Displays a toast with the given message."""
        self.toast_overlay.add_toast(Adw.Toast.new(message))

    def _on_advanced_settings_action(
        self, _action: Gio.SimpleAction, _param: None
    ) -> None:
        if self._mouse_perspective is not None:
            self._mouse_perspective.show_advanced_settings()

    def _on_daemon_disappeared(self, _ratbag: Ratbagd) -> None:
        self._present_error_perspective(
            _("ratbagd has disappeared"), _("Please restart Piper")
        )

    def _on_device_added(self, ratbag: Ratbagd, device: RatbagdDevice) -> None:
        if len(ratbag.devices) == 1:
            # We went from 0 devices to 1 device; immediately configure it.
            self._present_mouse_perspective(device)
        elif self._visible_tag() == "welcome":
            # We're in the welcome perspective; just add it to the list.
            self._welcome_perspective.add_device(device)
        else:
            # We're configuring another device; just notify the user.
            self.add_toast(_("Device {} connected").format(device.name))

    def _on_device_removed(self, ratbag: Ratbagd, device: RatbagdDevice) -> None:
        mouse_perspective = self._mouse_perspective
        assert mouse_perspective is not None

        if device is mouse_perspective.device:
            # The device being configured disconnected; fall back to the
            # welcome perspective if other devices remain, or the error
            # perspective otherwise.
            if len(ratbag.devices) > 0:
                self._present_welcome_perspective()
                self.add_toast(_("Device {} disconnected").format(device.name))
            else:
                self._present_error_perspective(
                    _("Your device disconnected"),
                    _("Please make sure your device is plugged in"),
                )
        elif self._visible_tag() == "welcome":
            # We're in the welcome screen; just remove it from the list. If
            # there is nothing left, display the error perspective.
            self._welcome_perspective.remove_device(device)
            if len(ratbag.devices) == 0:
                self._present_error_perspective(
                    _("Cannot find any devices"),
                    _("Please make sure your device is supported and plugged in"),
                )
        else:
            # We're configuring another device; just notify the user.
            self.add_toast(_("Device {} disconnected").format(device.name))

    def _visible_tag(self) -> Optional[str]:
        page = self.navigation_view.get_visible_page()
        return page.get_tag() if page is not None else None

    def _on_page_popped(
        self, _view: Adw.NavigationView, _page: Adw.NavigationPage
    ) -> None:
        # Refresh the device list when navigating back to the welcome
        # perspective, as devices may have come or gone in the meantime.
        if self._visible_tag() == "welcome" and self._ratbag is not None:
            self._welcome_perspective.set_devices(self._ratbag.devices)
            self._set_advanced_settings_enabled(False)

    def _present_welcome_perspective(self) -> None:
        assert self._ratbag is not None
        self._welcome_perspective.set_devices(self._ratbag.devices)
        self.navigation_view.replace([self._welcome_perspective])
        self._set_advanced_settings_enabled(False)

    def _present_mouse_perspective(self, device: RatbagdDevice) -> None:
        assert self._ratbag is not None
        mouse_perspective = self._mouse_perspective
        assert mouse_perspective is not None
        try:
            mouse_perspective.set_device(device)

            if len(self._ratbag.devices) > 1:
                # Keep the welcome perspective beneath so the automatic back
                # button allows returning to the device selection.
                self._welcome_perspective.set_devices(self._ratbag.devices)
                self.navigation_view.replace(
                    [self._welcome_perspective, mouse_perspective]
                )
            else:
                self.navigation_view.replace([mouse_perspective])
            self._set_advanced_settings_enabled(
                mouse_perspective.has_advanced_settings
            )
        except ValueError as e:
            self._present_error_perspective(_("Cannot display device SVG"), str(e))
        except GLib.Error as e:
            # Happens with the GetSvgFd() call when running against older
            # python. This can be removed when we've had the newer call out
            # for a while. The full error is printed to stderr by
            # ratbagd.py.
            if e.code == Gio.DBusError.UNKNOWN_METHOD:
                self._present_error_perspective(
                    _("Newer version of ratbagd required"),
                    _("Please update to the latest available version"),
                )
            else:
                self._present_error_perspective(
                    _("Unknown exception occurred"), e.message
                )

    def _present_error_perspective(self, message: str, detail: str) -> None:
        self._error_perspective.set_message(message)
        self._error_perspective.set_detail(detail)
        self.navigation_view.replace([self._error_perspective])
        self._set_advanced_settings_enabled(False)

    def _set_advanced_settings_enabled(self, enabled: bool) -> None:
        action = self.lookup_action("advanced_settings")
        if action is not None:
            action.set_enabled(enabled)

    def _on_device_selected(
        self, _perspective: WelcomePerspective, device: RatbagdDevice
    ) -> None:
        self._present_mouse_perspective(device)
