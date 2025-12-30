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
    
    buttons_group: Adw.PreferencesGroup = Gtk.Template.Child() # type: ignore

    def __init__(
        self, ratbagd_device: RatbagdDevice, profile: RatbagdProfile, *args, **kwargs
    ) -> None:
        """Instantiates a new ButtonsPage."""
        super().__init__(*args, **kwargs)
        self.init_template()

        self._device = ratbagd_device
        self._profile = profile
        self._sizegroup = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)

        # In the new design, we don't add rows here? 
        # The original code added option buttons to the mouse map, AND 
        # "ButtonsPage" itself was just a Box with the MouseMap.
        # It didn't have a list of buttons on the side? 
        # Checking original code: "self.append(self._mousemap)". It was ONLY the mousemap.
        # But MouseMap had OptionButtons on it.
        # Where was the list?
        # The OptionButtons *were* the interactive elements on the map.
        # Oh.
        # If I move MouseMap to the left, and ButtonsPage is on the right...
        # What goes on the right?
        # A list of buttons?
        # Yes, standardizing usually means list of settings.
        # If the user clicks a button on the MAP, it opens a dialog.
        # Do we want a list on the right too?
        # "ButtonsPage" originally just showed the Map with buttons on it.
        # If we split it, we probably want a list of buttons on the right that corresponds to the map.
        # Ideally, `AdwActionRow` for each button.
        
        # Let's populate the right side with AdwActionRows for each button.
        for ratbagd_button in profile.buttons:
            row = Adw.ActionRow()
            row.set_title(_("Button {}").format(ratbagd_button.index + 1))
            
            # We can put the OptionButton (which opens the dialog) as the suffix of the row?
            # Or make the row itself clickable? 
            # OptionButton is a Custom Button widget.
            # Let's reuse OptionButton logic but maybe just as a button used in the map layer.
            # And for the list, we use standard rows.
            
            # For now, to keep feature parity with "click to configure", we can make the row activated open the dialog.
            self.buttons_group.add(row)
            
            # Bind row subtitle to mapping
            self._update_row_subtitle(row, ratbagd_button)
            connect_signal_with_weak_ref(
                self, ratbagd_button, "notify::mapping", self._update_row_subtitle_cb, row
            )
            connect_signal_with_weak_ref(
                self, ratbagd_button, "notify::action-type", self._update_row_subtitle_cb, row
            )
            # connect other notifies... macro, key, special
            connect_signal_with_weak_ref(self, ratbagd_button, "notify::special", self._update_row_subtitle_cb, row)
            connect_signal_with_weak_ref(self, ratbagd_button, "notify::macro", self._update_row_subtitle_cb, row)
            connect_signal_with_weak_ref(self, ratbagd_button, "notify::key", self._update_row_subtitle_cb, row)
            
            # Click handling
            # AdwActionRow is not a button, but AdwActionRow (if activatable) emits activated?
            # But simpler: wrap it or usage `AdwActionRow` with `activatable=True`.
            # We need to access `row` in handler.
            # Let's use a GestureClick or just use AdwActionRow properties.
            # AdwActionRow is GtkListBoxRow? Yes.
            # We can connect to "activated" signal on the group's listbox? 
            # AdwPreferencesGroup doesn't expose the listbox directly easily.
            # But we can add a GtkButton as suffix. "Configure".
            
            configure_btn = Gtk.Button(icon_name="emblem-system-symbolic")
            configure_btn.set_valign(Gtk.Align.CENTER)
            configure_btn.connect("clicked", self._on_configure_clicked, ratbagd_button)
            row.add_suffix(configure_btn)
            row.set_activatable_widget(configure_btn)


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

    def _update_row_subtitle_cb(self, ratbagd_button, pspec, row):
        self._update_row_subtitle(row, ratbagd_button)

    def _update_row_subtitle(self, row, ratbagd_button):
        label = self._get_label_for_button(ratbagd_button)
        row.set_subtitle(label)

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
        pspec: Optional[GObject.ParamSpec],
        optionbutton: OptionButton,
    ) -> None:
        label = self._get_label_for_button(ratbagd_button)
        optionbutton.set_label(label)

    def _on_configure_clicked(self, btn, ratbagd_button):
        self._open_dialog(ratbagd_button)

    def _on_button_clicked(
        self, button: OptionButton, ratbagd_button: RatbagdButton
    ) -> None:
        self._open_dialog(ratbagd_button)

    def _open_dialog(self, ratbagd_button):
        # Presents the ButtonDialog
        buttons = self._profile.buttons
        device_type = self._device.device_type
        # TODO: Update ButtonDialog to AdwDialog (next task), for now use GtkDialog
        dialog = ButtonDialog(
            ratbagd_button,
            buttons,
            device_type,
            title=_("Configure button {}").format(ratbagd_button.index),
            use_header_bar=True,
            transient_for=self.get_root(),
        )
        dialog.connect("response", self._on_dialog_response, ratbagd_button)
        dialog.present()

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
        dialog.destroy()

    def _find_button_type(self, button_type: int) -> Optional[RatbagdButton]:
        for button in self._profile.buttons:
            if button.index == button_type:
                return button
        return None
