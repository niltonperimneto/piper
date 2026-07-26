# SPDX-License-Identifier: GPL-2.0-or-later

from gettext import gettext as _
from typing import Optional

from .buttondialog import ButtonDialog
from .devicestage import DeviceStage, StageMode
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
class ButtonsPage(Adw.Bin):
    """The stack page exposing the button configuration, with the mouse map
    and a configure button per physical button."""

    __gtype_name__ = "ButtonsPage"

    scrolled_window: Gtk.ScrolledWindow = Gtk.Template.Child()  # type: ignore

    def __init__(
        self, ratbagd_device: RatbagdDevice, profile: RatbagdProfile, *args, **kwargs
    ) -> None:
        """Instantiates a new ButtonsPage."""
        super().__init__(*args, **kwargs)
        self.init_template()

        self._device = ratbagd_device
        self._profile = profile
        self._sizegroup = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        content.set_margin_top(24)
        content.set_margin_bottom(24)
        content.set_margin_start(24)
        content.set_margin_end(24)
        self.scrolled_window.set_child(content)

        self._stage = DeviceStage(ratbagd_device, mode=StageMode.BUTTONS, spacing=20)
        self._stage.set_halign(Gtk.Align.CENTER)
        self._stage.set_valign(Gtk.Align.CENTER)
        self._stage.set_vexpand(True)
        # Show the lighting on the drawing here too; it is the same device.
        self._stage.set_leds(profile.leds)
        content.append(self._stage)

        placed = 0
        unplaced = []
        for ratbagd_button in profile.buttons:
            button = OptionButton()
            self._on_button_mapping_changed(ratbagd_button, None, button)
            button.connect("clicked", self._on_button_clicked, ratbagd_button)
            connect_signal_with_weak_ref(
                self,
                ratbagd_button,
                "notify::action-type",
                self._on_button_mapping_changed,
                button,
            )

            if self._stage.add(button, f"#button{ratbagd_button.index}"):
                self._sizegroup.add_widget(button)
                placed += 1
            else:
                # The drawing has no leader line for this button, so it cannot
                # be placed on the device; it still has to be configurable.
                unplaced.append(ratbagd_button)

        if placed == 0:
            # Nothing could be placed — a keyboard, or a device we have no
            # drawing for. Don't show an unannotated picture.
            self._stage.set_visible(False)

        if unplaced:
            content.append(self._build_button_list(unplaced))

    def _build_button_list(self, buttons: list[RatbagdButton]) -> Adw.PreferencesGroup:
        # Fallback presentation for buttons the drawing cannot point at.
        group = Adw.PreferencesGroup(
            title=_("Buttons"),
            description=_("Buttons that are not shown on the device drawing"),
        )
        for ratbagd_button in buttons:
            row = Adw.ActionRow(
                title=_("Button {}").format(ratbagd_button.index + 1),
                subtitle=self._get_label_for_button(ratbagd_button),
                activatable=True,
            )
            row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
            row.connect("activated", self._on_row_activated, ratbagd_button)
            connect_signal_with_weak_ref(
                self,
                ratbagd_button,
                "notify::action-type",
                self._on_row_mapping_changed,
                row,
            )
            group.add(row)
        return group

    def _on_row_activated(self, _row: Adw.ActionRow, button: RatbagdButton) -> None:
        self._open_dialog(button)

    def _on_row_mapping_changed(
        self,
        ratbagd_button: RatbagdButton,
        _pspec: Optional[GObject.ParamSpec],
        row: Adw.ActionRow,
    ) -> None:
        row.set_subtitle(self._get_label_for_button(ratbagd_button))

    def _get_label_for_button(self, ratbagd_button: RatbagdButton) -> str:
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
        optionbutton.set_label(self._get_label_for_button(ratbagd_button))

    def _on_button_clicked(
        self, _button: OptionButton, ratbagd_button: RatbagdButton
    ) -> None:
        self._open_dialog(ratbagd_button)

    def _open_dialog(self, ratbagd_button: RatbagdButton) -> None:
        dialog = ButtonDialog(
            ratbagd_button,
            self._profile.buttons,
            self._device.device_type,
            title=_("Button {}").format(ratbagd_button.index + 1),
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
                    left = self._find_button_by_index(0)
                    right = self._find_button_by_index(1)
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
                    # Keep profile switch buttons consistent across profiles,
                    # so that cycling remains possible from every profile.
                    index = ratbagd_button.index
                    for profile in self._device.profiles:
                        if profile is self._profile:
                            continue
                        profile.buttons[index].special = dialog.mapping
        dialog.close()

    def _find_button_by_index(self, index: int) -> Optional[RatbagdButton]:
        for button in self._profile.buttons:
            if button.index == index:
                return button
        return None
