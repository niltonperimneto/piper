# SPDX-License-Identifier: GPL-2.0-or-later

from gettext import gettext as _
from typing import Optional

from .buttondialog import ButtonDialog
from .devicestage import DeviceStage
from .ratbagd import (
    RatbagdButton,
    RatbagdDevice,
    RatbagdProfile,
    evcode_to_str,
)
from .stagehotspot import StageHotspot
from .util.gobject import connect_signal_with_weak_ref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, GObject, Adw  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/ButtonsGroup.ui")
class ButtonsGroup(Adw.PreferencesGroup):
    """The button configuration, as a fallback list.

    Buttons are configured from hotspots placed on the device drawing. This
    group lists the same buttons for the narrow layout where there is no
    drawing, and for buttons the drawing has no leader line for; when the
    drawing can reach every button it hides itself entirely.
    """

    __gtype_name__ = "ButtonsGroup"

    def __init__(
        self,
        ratbagd_device: RatbagdDevice,
        profile: RatbagdProfile,
        stage: DeviceStage,
        *args,
        **kwargs,
    ) -> None:
        """Instantiates a new ButtonsGroup."""
        super().__init__(*args, **kwargs)
        self.init_template()

        self._device = ratbagd_device
        self._profile = profile
        self._stage = stage
        self._narrow = False
        self._rows: list[Adw.ActionRow] = []
        self._unplaced: list[RatbagdButton] = []

        for ratbagd_button in profile.buttons:
            hotspot = StageHotspot(badge=str(ratbagd_button.index + 1))
            self._on_button_mapping_changed(ratbagd_button, None, hotspot)
            hotspot.connect("clicked", self._on_button_clicked, ratbagd_button)
            connect_signal_with_weak_ref(
                self,
                ratbagd_button,
                "notify::action-type",
                self._on_button_mapping_changed,
                hotspot,
            )

            if not stage.add(hotspot, f"#button{ratbagd_button.index}"):
                # The drawing has no leader line for this button, so it can
                # never be reached from the drawing.
                self._unplaced.append(ratbagd_button)

            self._rows.append(self._build_row(ratbagd_button))

        self._update_row_visibility()

    def set_narrow(self, narrow: bool) -> None:
        """Tells the group whether the device drawing is currently shown."""
        if narrow == self._narrow:
            return
        self._narrow = narrow
        self._update_row_visibility()

    def _update_row_visibility(self) -> None:
        # With the drawing on screen its hotspots are the interface, so only
        # the buttons it cannot point at need a row of their own.
        for button, row in zip(self._profile.buttons, self._rows):
            row.set_visible(self._narrow or button in self._unplaced)

        self.set_visible(any(row.get_visible() for row in self._rows))

    def _build_row(self, ratbagd_button: RatbagdButton) -> Adw.ActionRow:
        row = Adw.ActionRow(
            title=_("Button {}").format(ratbagd_button.index + 1),
            subtitle=self._get_label_for_button(ratbagd_button),
            activatable=True,
            # The settings column is narrow; ellipsize rather than let Pango
            # hyphenate a two-word title across two lines.
            title_lines=1,
            subtitle_lines=1,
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
        self.add(row)
        return row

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
        hotspot: StageHotspot,
    ) -> None:
        hotspot.set_text(self._get_label_for_button(ratbagd_button))

    def _on_row_mapping_changed(
        self,
        ratbagd_button: RatbagdButton,
        _pspec: Optional[GObject.ParamSpec],
        row: Adw.ActionRow,
    ) -> None:
        row.set_subtitle(self._get_label_for_button(ratbagd_button))

    def _on_button_clicked(
        self, _hotspot: StageHotspot, ratbagd_button: RatbagdButton
    ) -> None:
        self._open_dialog(ratbagd_button)

    def _on_row_activated(self, _row: Adw.ActionRow, button: RatbagdButton) -> None:
        self._open_dialog(button)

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
