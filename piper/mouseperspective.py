# SPDX-License-Identifier: GPL-2.0-or-later

from gettext import gettext as _
from typing import Optional

from .advancedpage import AdvancedDialog
from .buttonspage import ButtonsPage
from .ledspage import LedsPage
from .profilerow import ProfileRow
from .ratbagd import RatbagdDevice, RatbagdProfile
from .resolutionspage import ResolutionsPage
from .svg import get_product_name
from .util.gobject import connect_signal_with_weak_ref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GObject, Gtk, Adw  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/MousePerspective.ui")
class MousePerspective(Adw.NavigationPage):
    """The perspective to configure a mouse."""

    __gtype_name__ = "MousePerspective"

    add_profile_button: Gtk.Button = Gtk.Template.Child()  # type: ignore
    button_apply: Gtk.Button = Gtk.Template.Child()  # type: ignore
    button_menu: Gtk.MenuButton = Gtk.Template.Child()  # type: ignore
    button_profile: Gtk.MenuButton = Gtk.Template.Child()  # type: ignore
    label_profile: Gtk.Label = Gtk.Template.Child()  # type: ignore
    listbox_profiles: Gtk.ListBox = Gtk.Template.Child()  # type: ignore
    view_stack: Adw.ViewStack = Gtk.Template.Child()  # type: ignore

    def __init__(self, *args, **kwargs) -> None:
        """Instantiates a new MousePerspective."""
        super().__init__(*args, **kwargs)
        self.init_template()
        self._device: Optional[RatbagdDevice] = None
        self._profile: Optional[RatbagdProfile] = None

    @GObject.Property
    def can_shutdown(self) -> bool:
        """Whether this perspective can safely shutdown."""
        if self._device is None:
            return True
        return all(not profile.dirty for profile in self._device.profiles)

    @GObject.Property
    def device(self) -> Optional[RatbagdDevice]:
        return self._device

    @property
    def has_advanced_settings(self) -> bool:
        """Whether the current device exposes any advanced settings."""
        if self._profile is None:
            return False
        return len(self._profile.debounces) > 0 or self._profile.angle_snapping != -1

    def set_device(self, device: RatbagdDevice) -> None:
        self._device = device
        self.set_title(get_product_name(device.model) or device.name)

        connect_signal_with_weak_ref(self, device, "resync", self._on_device_resync)
        connect_signal_with_weak_ref(
            self,
            device,
            "active-profile-changed",
            self._on_active_profile_changed,
        )

        active_profile = device.active_profile
        assert active_profile is not None
        self._set_profile(active_profile)

        self.button_profile.set_visible(len(device.profiles) > 1)

        while child := self.listbox_profiles.get_first_child():
            self.listbox_profiles.remove(child)

        for profile in device.profiles:
            connect_signal_with_weak_ref(
                self, profile, "notify::disabled", self._on_profile_notify_disabled
            )
            connect_signal_with_weak_ref(
                self, profile, "notify::dirty", self._on_profile_notify_dirty
            )
            self.listbox_profiles.insert(ProfileRow(profile), profile.index)

        self._on_profile_notify_disabled(active_profile, None)
        self._on_profile_notify_dirty(active_profile, None)
        self._select_profile_row(active_profile)

    def show_advanced_settings(self) -> None:
        """Opens the preferences dialog with the advanced device settings."""
        if self._profile is None:
            return
        AdvancedDialog(self._profile).present(self.get_root())

    def _select_profile_row(self, profile: RatbagdProfile) -> None:
        row = self.listbox_profiles.get_first_child()
        while row:
            if isinstance(row, ProfileRow) and row.profile is profile:
                self.listbox_profiles.select_row(row)
                self.label_profile.set_label(row.name)
                break
            row = row.get_next_sibling()

    def _set_profile(self, profile: RatbagdProfile) -> None:
        assert self._device is not None

        self._select_profile_row(profile)
        self._profile = profile

        previous_page = self.view_stack.get_visible_child_name()

        while child := self.view_stack.get_first_child():
            self.view_stack.remove(child)

        if len(profile.resolutions) > 0:
            resolutions_page = ResolutionsPage(self._device, profile)
            page = self.view_stack.add_titled(
                resolutions_page, "sensitivity", _("Sensitivity")
            )
            page.set_icon_name("input-tablet-symbolic")

        if len(profile.buttons) > 0:
            buttons_page = ButtonsPage(self._device, profile)
            page = self.view_stack.add_titled(buttons_page, "buttons", _("Buttons"))
            page.set_icon_name("input-mouse-symbolic")

        if len(profile.leds) > 0:
            leds_page = LedsPage(self._device, profile)
            page = self.view_stack.add_titled(leds_page, "leds", _("LEDs"))
            page.set_icon_name("display-brightness-symbolic")

        # Preserve the visible page across profile switches when possible.
        if previous_page and self.view_stack.get_child_by_name(previous_page):
            self.view_stack.set_visible_child_name(previous_page)

    def _on_device_resync(self, device: RatbagdDevice) -> None:
        root = self.get_root()
        if root is not None and hasattr(root, "add_toast"):
            root.add_toast(
                _(
                    "Failed to apply changes; {} was reset to its previous configuration"
                ).format(device.name)
            )

    def _on_active_profile_changed(
        self, _device: RatbagdDevice, profile: RatbagdProfile
    ) -> None:
        self._set_profile(profile)

    @Gtk.Template.Callback("_on_profile_row_activated")
    def _on_profile_row_activated(self, _listbox: Gtk.ListBox, row: ProfileRow) -> None:
        row.set_active()
        self.button_profile.popdown()

    @Gtk.Template.Callback("_on_add_profile_button_clicked")
    def _on_add_profile_button_clicked(self, _button: Gtk.Button) -> None:
        assert self._device is not None
        # Enable the first disabled profile we find.
        for profile in self._device.profiles:
            if not profile.disabled:
                continue
            profile.disabled = False
            break

    @Gtk.Template.Callback("_on_apply_button_clicked")
    def _on_apply_button_clicked(self, _button: Gtk.Button) -> None:
        assert self._device is not None
        self._device.commit()

    def _on_profile_notify_disabled(
        self, _profile: RatbagdProfile, _pspec: Optional[GObject.ParamSpec]
    ) -> None:
        assert self._device is not None

        self.add_profile_button.set_sensitive(
            any(p.disabled for p in self._device.profiles)
        )

    def _on_profile_notify_dirty(
        self, _profile: RatbagdProfile, _pspec: Optional[GObject.ParamSpec]
    ) -> None:
        assert self._device is not None

        self.button_apply.set_sensitive(any(p.dirty for p in self._device.profiles))
