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
from gi.repository import Gdk, GLib, Gtk, Gio, Adw  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/Window.ui")
class Window(Adw.ApplicationWindow):
    """A Gtk.ApplicationWindow subclass to implement the main application
    window. This window displays the different perspectives (error, mouse and
    welcome) that each present their own behavior."""

    __gtype_name__ = "Window"

    primary_menu: Gio.Menu = Gtk.Template.Child()  # type: ignore
    stack_perspectives: Gtk.Stack = Gtk.Template.Child()  # type: ignore
    toast_overlay: Adw.ToastOverlay = Gtk.Template.Child()  # type: ignore
    _closing: bool = False

    def __init__(self, init_ratbagd_cb: Callable[[], Ratbagd], *args, **kwargs) -> None:
        """Instantiates a new Window.

        @param ratbag The ratbag instance to connect to, as ratbagd.Ratbag
        """
        super().__init__(*args, **kwargs)
        self.init_template()

        self.set_icon_name("org.freedesktop.Piper")

        self._add_perspective(ErrorPerspective(), None)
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
                    f"Incompatible ratbagd API version (required: {e.required_version}, provided: {e.ratbagd_version})"
                ),
                _("Please update both piper and libratbag to the latest versions"),
            )
            return

        self._ratbag = ratbag
        for perspective in [MousePerspective(), WelcomePerspective()]:
            self._add_perspective(perspective, ratbag)

        welcome_perspective: WelcomePerspective = self._get_child("welcome_perspective")  # type: ignore
        welcome_perspective.connect("device-selected", self._on_device_selected)


        self._setup_actions()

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
            self._present_welcome_perspective(ratbag.devices)

    def _setup_actions(self) -> None:
        # Advanced Settings
        action = Gio.SimpleAction.new("advanced_settings", None)
        action.connect("activate", self._on_advanced_settings_action)
        self.add_action(action)
        
        # About
        action = Gio.SimpleAction.new("about", None)
        action.connect("activate", self._on_about_action)
        self.add_action(action)
        
        # Quit Action
        action = Gio.SimpleAction.new("quit", None)
        action.connect("activate", lambda *_: self.close())
        self.add_action(action)

        # Shortcuts
        controller = Gtk.ShortcutController()
        controller.set_scope(Gtk.ShortcutScope.GLOBAL)
        self.add_controller(controller)

        # Ctrl+Q -> Quit
        shortcut = Gtk.Shortcut(
            trigger=Gtk.ShortcutTrigger.parse_string("<Control>q"),
            action=Gtk.NamedAction.new("win.quit")
        )
        controller.add_shortcut(shortcut)

        # Ctrl+, -> Preferences (Advanced)
        shortcut = Gtk.Shortcut(
            trigger=Gtk.ShortcutTrigger.parse_string("<Control>comma"),
            action=Gtk.NamedAction.new("win.advanced_settings")
        )
        controller.add_shortcut(shortcut)
        
        # F1 -> About (Common pattern)
        shortcut = Gtk.Shortcut(
            trigger=Gtk.ShortcutTrigger.parse_string("F1"),
            action=Gtk.NamedAction.new("win.about")
        )
        controller.add_shortcut(shortcut)

    def do_close_request(self) -> bool:
        if self._closing:
            return False

        # Check if any perspective has unsaved changes
        needs_confirmation = False
        perspective = self.stack_perspectives.get_first_child()
        while perspective:
            if hasattr(perspective, 'can_shutdown') and not perspective.can_shutdown:
                needs_confirmation = True
                break
            perspective = perspective.get_next_sibling()

        if needs_confirmation:
            dialog = Adw.MessageDialog.new(
                self,
                _("Unsaved Changes"),
                _("The device has unsaved changes. Do you want to discard them and quit?")
            )
            dialog.add_response("cancel", _("_Cancel"))
            dialog.add_response("discard", _("_Discard"))
            dialog.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.set_default_response("cancel")
            dialog.set_close_response("cancel")

            def on_response(dialog, response):
                if response == "discard":
                    self._closing = True
                    self.close()

            dialog.connect("response", on_response)
            dialog.present()
            return True

        return False

    def _on_advanced_settings_action(self, action, param) -> None:
        """Handler for the 'advanced_settings' action."""
        # Get the currently visible perspective
        perspective = self.stack_perspectives.get_visible_child()
        if hasattr(perspective, "show_advanced_settings"):
            perspective.show_advanced_settings()
            
    def _on_about_action(self, action, param) -> None:
        """Handler for the 'about' action."""
        dialog = Adw.AboutDialog.new()
        dialog.set_application_name("Piper")
        dialog.set_application_icon("org.freedesktop.Piper")
        dialog.set_developer_name("The Piper Team")
        dialog.set_version("0.8")
        dialog.set_website("https://github.com/libratbag/piper")
        dialog.set_issue_url("https://github.com/libratbag/piper/issues")
        dialog.set_license_type(Gtk.License.GPL_2_0)
        dialog.present(self)

    def _on_daemon_disappeared(self, ratbag: Ratbagd) -> None:
        self._present_error_perspective(
            _("Ooops. ratbagd has disappeared"), _("Please restart Piper")
        )

    def _on_device_added(self, ratbag: Ratbagd, device: RatbagdDevice) -> None:
        if len(ratbag.devices) == 1:
            # We went from 0 devices to 1 device; immediately configure it.
            self._present_mouse_perspective(device)
        elif self.stack_perspectives.get_visible_child_name() == "welcome_perspective":
            # We're in the welcome perspective; just add it to the list.
            welcome_perspective: WelcomePerspective = self._get_child(
                "welcome_perspective"
            )  # type: ignore
            welcome_perspective.add_device(device)
        else:
            # We're configuring another device; just notify the user.
            toast = Adw.Toast.new(_(f"Device {device.name} connected"))
            self.toast_overlay.add_toast(toast)

    def _on_device_removed(self, ratbag: Ratbagd, device: RatbagdDevice) -> None:
        mouse_perspective: MousePerspective = self._get_child("mouse_perspective")  # type: ignore

        if device is mouse_perspective.device:
            # The current device disconnected, which can only happen from the
            # mouse perspective as we'd otherwise be in the welcome screen with
            # more than one device remaining. Hence, we display the error
            # perspective.
            self._present_error_perspective(
                _("Your device disconnected!"),
                _("Please make sure your device is plugged in"),
            )
        elif self.stack_perspectives.get_visible_child_name() == "welcome_perspective":
            # We're in the welcome screen; just remove it from the list. If
            # there is nothing left, display the error perspective.
            welcome_perspective: WelcomePerspective = self._get_child("welcome_perspective")  # type: ignore
            welcome_perspective.remove_device(device)
            if len(ratbag.devices) == 0:
                self._present_error_perspective(
                    _("Cannot find any devices"),
                    _("Please make sure your device is supported and plugged in"),
                )
        else:
            # We're configuring another device; just notify the user.
            toast = Adw.Toast.new(_(f"Device {device.name} disconnected"))
            self.toast_overlay.add_toast(toast)

    def _add_perspective(self, perspective, ratbag: Optional[Ratbagd]) -> None:
        self.stack_perspectives.add_named(perspective, perspective.name)
        
        # Link primary menu
        if hasattr(perspective, "button_menu"):
            perspective.button_menu.set_menu_model(self.primary_menu)
            
        # Link back button for MousePerspective
        if perspective.name == "mouse_perspective" and ratbag is not None:
             perspective.button_back.connect(
                "clicked",
                lambda _, rb=ratbag: self._present_welcome_perspective(rb.devices)
            )
             perspective.button_back.set_visible(len(ratbag.devices) > 1)

    def _present_welcome_perspective(self, devices: List[RatbagdDevice]) -> None:
        # Present the welcome perspective for the user to select one of their
        # devices.
        welcome_perspective: WelcomePerspective = self._get_child("welcome_perspective")  # type: ignore
        welcome_perspective.set_devices(devices)

        self.stack_perspectives.set_visible_child_name(welcome_perspective.name)
        self._reset_window_size()

    def _present_mouse_perspective(self, device: RatbagdDevice) -> None:
        # Present the mouse configuration perspective for the given device.
        try:
            mouse_perspective: MousePerspective = self._get_child("mouse_perspective")  # type: ignore
            mouse_perspective.set_device(device)
            
            # Update back button visibility based on actual device count
            mouse_perspective.button_back.set_visible(len(self._ratbag.devices) > 1)
            
            self.stack_perspectives.set_visible_child_name(mouse_perspective.name)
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
        # Present the error perspective informing the user of any errors.
        error_perspective: ErrorPerspective = self._get_child("error_perspective")  # type: ignore
        error_perspective.set_message(message)
        error_perspective.set_detail(detail)

        self.stack_perspectives.set_visible_child_name(error_perspective.name)
        self._reset_window_size()

    def _on_device_selected(self, perspective, device: RatbagdDevice) -> None:
        self._present_mouse_perspective(device)

    def _reset_window_size(self) -> None:
        """Resets the window to its default minimum size."""
        self.set_default_size(1000, 720)

    def _get_child(self, name: str) -> Gtk.Widget:
        child = self.stack_perspectives.get_child_by_name(name)
        if child is None:
            raise ValueError(f"Child `{name}` was not found")
        return child
