# SPDX-License-Identifier: GPL-2.0-or-later

from gettext import gettext as _
from typing import Optional

from .buttondialog import ButtonDialog
from .mousemap import MouseMap
from .optionbutton import OptionButton
from .ratbagd import (
    RatbagdButton,
    RatbagdDevice,
    RatbagdProfile,
    evcode_to_str,
)
from .util.gobject import connect_signal_with_weak_ref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, GObject, Adw  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/ButtonsPage.ui")
class ButtonsPage(Gtk.ScrolledWindow):
    """The second stack page, exposing the button configuration."""

    __gtype_name__ = "ButtonsPage"
    
    def __init__(
        self, ratbagd_device: RatbagdDevice, profile: RatbagdProfile, *args, **kwargs
    ) -> None:
        """Instantiates a new ButtonsPage."""
        super().__init__(*args, **kwargs)
        self.init_template()

        self._device = ratbagd_device
        self._profile = profile
        self._sizegroup = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)

    def set_mouse_map(self, mousemap) -> None:
        mousemap.clear_children()
        
        # Add OptionButtons to the shared mousemap
        for ratbagd_button in self._profile.buttons:
            button = OptionButton()
            self._on_button_mapping_changed(ratbagd_button, None, button)
            button.connect("clicked", self._on_button_clicked, ratbagd_button)
            # Link signals to update label on map
            connect_signal_with_weak_ref(
                self, ratbagd_button, "notify::mapping", self._on_button_mapping_changed, button
            )
            # ... and others (special, macro, etc) - existing logic
            connect_signal_with_weak_ref(self, ratbagd_button, "notify::special", self._on_button_mapping_changed, button)
            connect_signal_with_weak_ref(self, ratbagd_button, "notify::macro", self._on_button_mapping_changed, button)
            connect_signal_with_weak_ref(self, ratbagd_button, "notify::key", self._on_button_mapping_changed, button)
            connect_signal_with_weak_ref(self, ratbagd_button, "notify::action-type", self._on_button_mapping_changed, button)

            mousemap.add(button, f"#button{ratbagd_button.index}")
            self._sizegroup.add_widget(button)



    def _get_label_for_button(self, ratbagd_button) -> str:
        # Reuse logic from _on_button_mapping_changed but return string
        action_type = ratbagd_button.action_type
        if action_type == RatbagdButton.ActionType.BUTTON:
            if ratbagd_button.mapping - 1 in RatbagdButton.BUTTON_DESCRIPTION:
                label = _(RatbagdButton.BUTTON_DESCRIPTION[ratbagd_button.mapping - 1])
            else:
                label = _("Button {} click").format(ratbagd_button.mapping - 1)
        elif action_type == RatbagdButton.ActionType.SPECIAL:
            label = _(RatbagdButton.SPECIAL_DESCRIPTION[ratbagd_button.special])
        elif action_type == RatbagdButton.ActionType.MACRO:
            label = _("Macro: {}").format(str(ratbagd_button.macro))
        elif action_type == RatbagdButton.ActionType.KEY:
            label = _("Key: {}").format(evcode_to_str(ratbagd_button.key))
        elif action_type == RatbagdButton.ActionType.NONE:
            label = _("Disabled")
        else:
            label = _("Unknown")
        return label

    def _on_button_mapping_changed(
        self,
        ratbagd_button: RatbagdButton,
        _pspec: Optional[GObject.ParamSpec],
        optionbutton: OptionButton,
    ) -> None:
        label = self._get_label_for_button(ratbagd_button)
        optionbutton.set_label(label)



    def _on_button_clicked(
        self, button: OptionButton, ratbagd_button: RatbagdButton
    ) -> None:
        self._open_dialog(ratbagd_button)

    def _open_dialog(self, ratbagd_button):
        # Presents the ButtonDialog
        buttons = self._profile.buttons
        device_type = self._device.device_type
        dialog = ButtonDialog(
            ratbagd_button,
            buttons,
            device_type,
            title=_("Configure button {}").format(ratbagd_button.index),
        )
        dialog.connect("response", self._on_dialog_response, ratbagd_button)
        dialog.present(self.get_root())

    def _on_dialog_response(
        self,
        dialog: ButtonDialog,
        response: Gtk.ResponseType,
        ratbagd_button: RatbagdButton,
    ) -> None:
        if response == Gtk.ResponseType.APPLY:
            if dialog.action_type == RatbagdButton.ActionType.NONE:
                ratbagd_button.disable()
            elif dialog.action_type == RatbagdButton.ActionType.BUTTON:
                if dialog.mapping in [
                    ButtonDialog.LEFT_HANDED_MODE,
                    ButtonDialog.RIGHT_HANDED_MODE,
                ]:
                    left = self._find_button_type(0)
                    right = self._find_button_type(1)
                    if left is None or right is None:
                        return
                    if dialog.mapping == ButtonDialog.LEFT_HANDED_MODE:
                        left.mapping, right.mapping = 2, 1
                    elif dialog.mapping == ButtonDialog.RIGHT_HANDED_MODE:
                        left.mapping, right.mapping = 1, 2
                else:
                    ratbagd_button.mapping = dialog.mapping
            elif dialog.action_type == RatbagdButton.ActionType.MACRO:
                ratbagd_button.macro = dialog.mapping
            elif dialog.action_type == RatbagdButton.ActionType.KEY:
                ratbagd_button.key = dialog.mapping
            elif dialog.action_type == RatbagdButton.ActionType.SPECIAL:
                ratbagd_button.special = dialog.mapping
                lower = RatbagdButton.ActionSpecial.PROFILE_CYCLE_UP
                upper = RatbagdButton.ActionSpecial.PROFILE_DOWN
                if lower <= dialog.mapping <= upper:
                    index = ratbagd_button.index
                    for profile in self._device.profiles:
                        if profile is self._profile:
                            continue
                        profile.buttons[index].special = dialog.mapping
                        profile.buttons[index].special = dialog.mapping
        dialog.close()

    def _find_button_type(self, button_type: int) -> Optional[RatbagdButton]:
        for button in self._profile.buttons:
            if button.index == button_type:
                return button
        return None
