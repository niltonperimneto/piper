# SPDX-License-Identifier: GPL-2.0-or-later

from gettext import gettext as _
from typing import Optional

from .mousemap import MouseMap
from .buttonspage import ButtonsPage
from .profilerow import ProfileRow
from .ratbagd import RatbagdDevice, RatbagdProfile
from .resolutionspage import ResolutionsPage
from .advancedpage import AdvancedPage
from .ledspage import LedsPage
from .util.gobject import connect_signal_with_weak_ref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GLib, GObject, Gtk, Adw  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/MousePerspective.ui")
class MousePerspective(Gtk.Box):
    """The perspective to configure a mouse."""

    __gtype_name__ = "MousePerspective"


    add_profile_button: Gtk.Button = Gtk.Template.Child()  # type: ignore
    button_back: Gtk.Button = Gtk.Template.Child()  # type: ignore
    button_menu: Gtk.MenuButton = Gtk.Template.Child()  # type: ignore
    button_profile: Gtk.Button = Gtk.Template.Child()  # type: ignore
    label_profile: Gtk.Label = Gtk.Template.Child()  # type: ignore
    listbox_profiles: Gtk.ListBox = Gtk.Template.Child()  # type: ignore
    view_stack: Adw.ViewStack = Gtk.Template.Child()  # type: ignore
    mousemap_container: Gtk.Box = Gtk.Template.Child() # type: ignore
    split_view: Adw.OverlaySplitView = Gtk.Template.Child() # type: ignore

    def __init__(self, *args, **kwargs) -> None:
        """Instantiates a new MousePerspective."""
        super().__init__(*args, **kwargs)
        self.init_template()
        self._device: Optional[RatbagdDevice] = None
        self._profile: Optional[RatbagdProfile] = None
        self._mousemap: Optional[MouseMap] = None

        self.view_stack.connect("notify::visible-child", self._on_view_stack_notify_visible_child)

    @GObject.Property
    def name(self) -> str:
        """The name of this perspective."""
        return "mouse_perspective"

    @GObject.Property
    def can_go_back(self) -> bool:
        """Whether this perspective wants a back button to be displayed in case
        there is more than one connected device."""
        return True

    @GObject.Property
    def can_shutdown(self) -> bool:
        if self._device is None:
            return True

        """Whether this perspective can safely shutdown."""
        return all(not profile.dirty for profile in self._device.profiles)

    @GObject.Property
    def device(self) -> RatbagdDevice:
        assert self._device is not None
        return self._device

    def set_device(self, device: RatbagdDevice) -> None:
        self._device = device
        connect_signal_with_weak_ref(
            self, device, "resync", lambda _: None # Notification handled by AdwToast in Window
        )
        connect_signal_with_weak_ref(
            self,
            self._device,
            "active-profile-changed",
            self._on_active_profile_changed,
        )

        # Initialize Shared MouseMap
        while child := self.mousemap_container.get_first_child():
            self.mousemap_container.remove(child)

        self._mousemap = MouseMap("#Buttons", device)
        self._mousemap.set_margin_top(20)
        self._mousemap.set_margin_bottom(20)
        self._mousemap.set_margin_start(20)
        self._mousemap.set_margin_end(20)
        
        self.mousemap_container.append(self._mousemap)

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
            row = ProfileRow(profile)
            self.listbox_profiles.insert(row, profile.index)

        self._on_profile_notify_disabled(active_profile, None)

        self._select_profile_row(active_profile)

    def _select_profile_row(self, profile: RatbagdProfile) -> None:
        row = self.listbox_profiles.get_first_child()
        while row:
            if hasattr(row, 'profile') and row.profile is profile:
                self.listbox_profiles.select_row(row)
                self.label_profile.set_label(row.name)
                break
            row = row.get_next_sibling()

    def _set_profile(self, profile: RatbagdProfile) -> None:
        assert self._device is not None

        self._select_profile_row(profile)
        
        # Reset window size to minimum defaults when content changes
        self._reset_window_size()

        self._profile = profile

        # Remove existing pages
        while child := self.view_stack.get_first_child():
             self.view_stack.remove(child)

        # Add the pages to the stack
        self.resolutions_page = ResolutionsPage(self._device, profile)
        page = self.view_stack.add_titled(self.resolutions_page, "sensitivity", _("Sensitivity"))
        page.set_icon_name("preferences-system-symbolic")

        self.buttons_page = ButtonsPage(self._device, profile)
        page = self.view_stack.add_titled(self.buttons_page, "buttons", _("Buttons"))
        page.set_icon_name("input-mouse-symbolic")
        
        if len(profile.leds) > 0:
            self.leds_page = LedsPage(self._device, profile)
            page = self.view_stack.add_titled(self.leds_page, "leds", _("LEDs"))
            page.set_icon_name("weather-clear-night-symbolic") # Example icon for LEDs

        # Select the first page
        self.view_stack.set_visible_child_name("sensitivity")
        
        self._on_profile_notify_dirty(profile, None)
        
        # Trigger update for initial page
        visible_child = self.view_stack.get_visible_child()
        self._update_mousemap_for_page(visible_child)
        self._update_sidebar_state(visible_child)

    def show_advanced_settings(self) -> None:
        """Opens the Advanced Settings dialog."""
        # Create a new AdvancedPage instance for the dialog
        # This prevents issues with widget destruction when the dialog closes
        advanced_page = AdvancedPage(self._device, self._profile)

        dialog = Adw.Window(
            transient_for=self.get_root(),
            modal=True,
            default_width=600,
            default_height=500,
            title=_("Advanced Settings"),
            content=None # Set via toolbar view
        )
        
        toolbar_view = Adw.ToolbarView()
        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)
        
        toolbar_view.set_content(advanced_page)
        
        dialog.set_content(toolbar_view)
        dialog.present()


    def _on_active_profile_changed(
        self, _device: RatbagdDevice, profile: RatbagdProfile
    ) -> None:
        # TODO: preserve the active tab.
        self._set_profile(profile)

    def _on_view_stack_notify_visible_child(self, stack: Adw.ViewStack, _pspec: GObject.ParamSpec) -> None:
        visible_child = stack.get_visible_child()
        self._update_mousemap_for_page(visible_child)
        self._update_sidebar_state(visible_child)
        
        # Reset window size to minimum defaults when tab changes
        self._reset_window_size()

    def _update_sidebar_state(self, page: Adw.TabPage) -> None:
        if page is None:
            return
        
        child_name = self.view_stack.get_visible_child_name()
        
        # Auto-retract sidebar for Buttons page to give focus to the visual map
        # User requested this specifically for buttons.
        if child_name == "buttons":
            self.split_view.set_show_sidebar(False)
        else:
            self.split_view.set_show_sidebar(True)
            
        self.split_view.set_collapsed(False)

    def _update_mousemap_for_page(self, page: Adw.TabPage) -> None:
        if page is None or self._mousemap is None:
            return
        
        content = page
        if hasattr(content, "set_mouse_map"):
            content.set_mouse_map(self._mousemap)







    @Gtk.Template.Callback("_on_profile_row_activated")
    def _on_profile_row_activated(self, listbox: Gtk.ListBox, row: ProfileRow) -> None:
        row.set_active()

    @Gtk.Template.Callback("_on_add_profile_button_clicked")
    def _on_add_profile_button_clicked(self, button: Gtk.Button) -> None:
        assert self._device is not None
        # Enable the first disabled profile we find.
        for profile in self._device.profiles:
            if not profile.disabled:
                continue
            profile.disabled = False
            break

    def _on_profile_notify_disabled(
        self, profile: RatbagdProfile, pspec: Optional[GObject.ParamSpec]
    ) -> None:
        assert self._device is not None

        self.add_profile_button.set_sensitive(
            any(p.disabled for p in self._device.profiles)
        )

    def _on_profile_notify_dirty(
        self, profile: RatbagdProfile, pspec: Optional[GObject.ParamSpec]
    ) -> None:
        assert self._device is not None

        device_dirty = any(p.dirty for p in self._device.profiles)

        if device_dirty:
            self._device.commit()
    def _reset_window_size(self) -> None:
        """Resets the window to its default minimum size to shrink it if content allows."""
        root = self.get_root()
        if root and isinstance(root, Gtk.Window):
             root.set_default_size(1000, 720)

