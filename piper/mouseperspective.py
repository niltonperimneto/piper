# SPDX-License-Identifier: GPL-2.0-or-later

from gettext import gettext as _
from typing import Optional

from .advancedpage import AdvancedDialog
from .buttonspage import ButtonsPage
from .devicestage import DeviceStage, StageMode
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
    layout_view: Adw.MultiLayoutView = Gtk.Template.Child()  # type: ignore
    listbox_profiles: Gtk.ListBox = Gtk.Template.Child()  # type: ignore
    view_stack: Adw.ViewStack = Gtk.Template.Child()  # type: ignore

    # Which page of the stack wants which emphasis on the device drawing.
    _PAGE_MODES = {
        "sensitivity": StageMode.SENSITIVITY,
        "buttons": StageMode.BUTTONS,
        "leds": StageMode.LIGHTING,
    }

    def __init__(self, *args, **kwargs) -> None:
        """Instantiates a new MousePerspective."""
        super().__init__(*args, **kwargs)
        self.init_template()
        self._device: Optional[RatbagdDevice] = None
        self._profile: Optional[RatbagdProfile] = None
        self._stage: Optional[DeviceStage] = None

        self.view_stack.connect(
            "notify::visible-child-name", self._on_visible_page_changed
        )
        self.layout_view.connect("notify::layout-name", self._on_layout_changed)

    @property
    def is_narrow(self) -> bool:
        """Whether the current layout has no room for the device drawing."""
        return self.layout_view.get_layout_name() == "narrow"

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

    def _build_stage(self, profile: RatbagdProfile) -> None:
        # One drawing for the whole perspective, so it stays put while the
        # user moves between pages instead of being rebuilt inside each one.
        assert self._device is not None

        self._stage = DeviceStage(self._device, spacing=20)
        # FILL, not CENTER: a non-fill alignment caps the allocation at the
        # widget's natural size, and the stage needs to see the real width to
        # know how far to scale the drawing down.
        self._stage.set_halign(Gtk.Align.FILL)
        self._stage.set_valign(Gtk.Align.FILL)
        self._stage.set_margin_top(24)
        self._stage.set_margin_bottom(24)
        self._stage.set_margin_start(24)
        self._stage.set_margin_end(24)
        self._stage.set_leds(profile.leds)
        self.layout_view.set_child("stage", self._stage)

    def _set_profile(self, profile: RatbagdProfile) -> None:
        assert self._device is not None

        self._select_profile_row(profile)
        self._profile = profile

        previous_page = self.view_stack.get_visible_child_name()

        while child := self.view_stack.get_first_child():
            self.view_stack.remove(child)

        self._build_stage(profile)

        if len(profile.resolutions) > 0:
            resolutions_page = ResolutionsPage(self._device, profile)
            page = self.view_stack.add_titled(
                resolutions_page, "sensitivity", _("Sensitivity")
            )
            page.set_icon_name("input-tablet-symbolic")

        if len(profile.buttons) > 0:
            buttons_page = ButtonsPage(self._device, profile, self._stage)
            page = self.view_stack.add_titled(buttons_page, "buttons", _("Buttons"))
            page.set_icon_name("input-mouse-symbolic")

        if len(profile.leds) > 0:
            leds_page = LedsPage(self._device, profile)
            page = self.view_stack.add_titled(leds_page, "leds", _("LEDs"))
            page.set_icon_name("display-brightness-symbolic")

        # Preserve the visible page across profile switches when possible.
        if previous_page and self.view_stack.get_child_by_name(previous_page):
            self.view_stack.set_visible_child_name(previous_page)

        # A drawing with no callouts and no LEDs — a keyboard, or a device we
        # have no artwork for — is decoration, so don't give it half the window.
        assert self._stage is not None
        self._stage.set_visible(self._stage.has_annotations)

        self._sync_stage_to_page()
        self._sync_pages_to_layout()

    def _on_visible_page_changed(self, *_args) -> None:
        self._sync_stage_to_page()

    def _on_layout_changed(self, *_args) -> None:
        self._sync_pages_to_layout()

    def _sync_stage_to_page(self) -> None:
        # The drawing follows the page, emphasising the buttons on the Buttons
        # page and the LEDs on the LEDs page.
        if self._stage is None:
            return
        name = self.view_stack.get_visible_child_name()
        self._stage.set_mode(self._PAGE_MODES.get(name, StageMode.SENSITIVITY))

    def _sync_pages_to_layout(self) -> None:
        # Any page that relies on the drawing for interaction has to offer a
        # list instead whenever the drawing is not on screen — either because
        # the layout is too narrow for it, or because this device has no
        # artwork worth showing.
        stage_hidden = (
            self.is_narrow or self._stage is None or not self._stage.get_visible()
        )
        child = self.view_stack.get_first_child()
        while child is not None:
            if hasattr(child, "set_narrow"):
                child.set_narrow(stage_hidden)
            child = child.get_next_sibling()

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
