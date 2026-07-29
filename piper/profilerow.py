# SPDX-License-Identifier: GPL-2.0-or-later

import sys
from gettext import gettext as _
from typing import Optional

import gi

from .ratbagd import RatbagdProfile
from .util.gobject import connect_signal_with_weak_ref

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GObject, Gtk, Adw  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/ProfileRow.ui")
class ProfileRow(Adw.ActionRow):
    """An Adw.ActionRow to display a profile in the profile popover."""

    __gtype_name__ = "ProfileRow"

    def __init__(self, profile: RatbagdProfile, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._profile = profile
        connect_signal_with_weak_ref(
            self, profile, "notify::disabled", self._on_profile_notify_disabled
        )

        self.set_title(profile.name or _("Profile {}").format(profile.index + 1))
        self.set_visible(not profile.disabled)

    def _on_profile_notify_disabled(
        self, profile: RatbagdProfile, _pspec: Optional[GObject.ParamSpec]
    ) -> None:
        self.set_visible(not profile.disabled)

    @Gtk.Template.Callback("_on_delete_button_clicked")
    def _on_delete_button_clicked(self, _button: Gtk.Button) -> None:
        if not self._profile.is_active:
            self._profile.disabled = True
        else:
            print("Trying to disable the active profile", file=sys.stderr)

    def set_active(self) -> None:
        """Activates the profile paired with this row."""
        self._profile.set_active()

    @GObject.Property
    def name(self) -> str:
        return self.get_title()

    @GObject.Property
    def profile(self) -> RatbagdProfile:
        return self._profile
