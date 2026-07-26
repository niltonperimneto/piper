# SPDX-License-Identifier: GPL-2.0-or-later

import sys

from gettext import gettext as _
from typing import List, Optional, Union

from .ratbagd import RatbagdButton, RatbagdMacro, RatbagDeviceType

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GObject, Gtk  # noqa


class ButtonRow(Adw.ActionRow):
    """An Adw.ActionRow to implement the rows that show up in the
    ButtonDialog's Gtk.ListBox."""

    __gtype_name__ = "ButtonRow"

    def __init__(
        self,
        description: str,
        section: str,
        action_type: RatbagdButton.ActionType,
        value: Union[int, RatbagdButton.ActionSpecial, None],
        *args,
        **kwargs,
    ) -> None:
        """Instantiates a new ButtonRow."""
        super().__init__(*args, **kwargs)
        self.section = section
        self.action_type = action_type
        self.value = value

        self.set_title(description)
        self.set_activatable(True)

        self.check = Gtk.Image(icon_name="object-select-symbolic", visible=False)
        self.add_suffix(self.check)

    @property
    def description(self) -> str:
        return self.get_title()


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/ButtonDialog.ui")
class ButtonDialog(Adw.Dialog):
    """An Adw.Dialog to configure the mapping of a button."""

    __gtype_name__ = "ButtonDialog"

    __gsignals__ = {
        "response": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
    }

    LEFT_HANDED_MODE = -1000
    RIGHT_HANDED_MODE = -1001

    # Gdk uses an offset of 8 from the keycodes defined in linux/input.h.
    _XORG_KEYCODE_OFFSET = 8

    apply: Gtk.Button = Gtk.Template.Child()  # type: ignore
    cancel: Gtk.Button = Gtk.Template.Child()  # type: ignore
    check_keystroke: Gtk.Image = Gtk.Template.Child()  # type: ignore
    handedness_toggles: Adw.ToggleGroup = Gtk.Template.Child()  # type: ignore
    label_keystroke: Gtk.Label = Gtk.Template.Child()  # type: ignore
    label_preview: Gtk.Label = Gtk.Template.Child()  # type: ignore
    listbox: Gtk.ListBox = Gtk.Template.Child()  # type: ignore
    row_keystroke: Adw.ActionRow = Gtk.Template.Child()  # type: ignore
    search_entry: Gtk.SearchEntry = Gtk.Template.Child()  # type: ignore
    stack: Gtk.Stack = Gtk.Template.Child()  # type: ignore

    def __init__(
        self,
        ratbagd_button: RatbagdButton,
        buttons: List[RatbagdButton],
        device_type: RatbagDeviceType,
        *args,
        **kwargs,
    ) -> None:
        """Instantiates a new ButtonDialog.

        @param ratbagd_button The button to configure, as ratbagd.RatbagdButton.
        @param buttons The buttons on this device, as [ratbagd.RatbagdButton].
        @param device_type The type of this device, as ratbagd.RatbagDeviceType.
        """
        super().__init__(*args, **kwargs)
        self.init_template()

        self._current_macro: Optional[RatbagdMacro] = None
        self._button = ratbagd_button
        self._device_type = device_type
        self._action_type = self._button.action_type
        self._checked_row: Optional[Gtk.ListBoxRow] = None
        self._shortcuts_inhibited = False

        key_controller = Gtk.EventControllerKey()
        key_controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key_controller.connect("key-pressed", self._on_key_pressed)
        key_controller.connect("key-released", self._on_key_released)
        self.add_controller(key_controller)

        if self._action_type == RatbagdButton.ActionType.NONE:
            self._mapping = None
        elif self._action_type == RatbagdButton.ActionType.BUTTON:
            self._mapping = self._button.mapping
        elif self._action_type == RatbagdButton.ActionType.MACRO:
            self._mapping = self._button.macro
        elif self._action_type == RatbagdButton.ActionType.KEY:
            self._mapping = self._button.key
        elif self._action_type == RatbagdButton.ActionType.SPECIAL:
            self._mapping = self._button.special
        else:
            self._mapping = -1

        self.cancel.connect(
            "clicked", lambda _button: self.emit("response", Gtk.ResponseType.CANCEL)
        )
        self.connect("closed", lambda _dialog: self._release_grab())

        if (
            self._device_type is RatbagDeviceType.MOUSE
            and self._button.index in [0, 1]
        ):
            self._init_handedness_ui()
        else:
            self._init_mapping_list_ui(buttons)

    def _init_handedness_ui(self) -> None:
        # Primary buttons are configured by choosing the handedness rather
        # than by mapping them individually.
        self.stack.set_visible_child_name("handedness")

        left_handed = (
            self._button.index == 0
            and self._mapping == 2
            or self._button.index == 1
            and self._mapping == 1
        )
        self.handedness_toggles.set_active_name("left" if left_handed else "right")

    def _init_mapping_list_ui(self, buttons: List[RatbagdButton]) -> None:
        self.stack.set_visible_child_name("overview")

        self.listbox.set_header_func(self._listbox_header_func)
        self.search_entry.connect("search-changed", self._on_search_changed)
        self.listbox.set_filter_func(self._listbox_filter_func)

        if RatbagdButton.ActionType.BUTTON in self._button.action_types:
            for button in buttons:
                # We can't map a button to itself.
                if button is self._button:
                    continue

                # We map to the button's index + 1, as that is how buttons
                # are counted.
                value = button.index + 1
                if button.index in RatbagdButton.BUTTON_DESCRIPTION:
                    description = _(RatbagdButton.BUTTON_DESCRIPTION[button.index])
                else:
                    description = _("Button {}").format(value)
                row = ButtonRow(
                    description,
                    _("Mouse Buttons"),
                    RatbagdButton.ActionType.BUTTON,
                    value,
                )
                self.listbox.append(row)

                if (
                    self._action_type == RatbagdButton.ActionType.BUTTON
                    and self._mapping == value
                ):
                    self._set_checked_row(row)

        if RatbagdButton.ActionType.SPECIAL in self._button.action_types:
            for special in RatbagdButton.ActionSpecial:
                if special in (
                    RatbagdButton.ActionSpecial.INVALID,
                    RatbagdButton.ActionSpecial.UNKNOWN,
                ):
                    continue
                row = ButtonRow(
                    _(RatbagdButton.SPECIAL_DESCRIPTION[special]),
                    _("Special Actions"),
                    RatbagdButton.ActionType.SPECIAL,
                    special,
                )
                self.listbox.append(row)

                if (
                    self._action_type == RatbagdButton.ActionType.SPECIAL
                    and self._mapping == special
                ):
                    self._set_checked_row(row)

        if RatbagdButton.ActionType.MACRO in self._button.action_types:
            # Keys are treated as single-keystroke macros; the row to record
            # them is part of the ui file, at the end of the list.
            self._create_current_macro()

            if self._action_type in (
                RatbagdButton.ActionType.MACRO,
                RatbagdButton.ActionType.KEY,
            ):
                self._set_checked_row(self.row_keystroke)
        else:
            self.row_keystroke.set_visible(False)

        if RatbagdButton.ActionType.NONE in self._button.action_types:
            row = ButtonRow(
                _("Turn Off This Button"),
                _("Other"),
                RatbagdButton.ActionType.NONE,
                0,
            )
            self.listbox.append(row)

            if self._action_type == RatbagdButton.ActionType.NONE:
                self._set_checked_row(row)

    def _set_checked_row(self, row: Gtk.ListBoxRow) -> None:
        # Move the checkmark that indicates the current mapping.
        if self._checked_row is self.row_keystroke:
            self.check_keystroke.set_visible(False)
        elif isinstance(self._checked_row, ButtonRow):
            self._checked_row.check.set_visible(False)

        self._checked_row = row
        if row is self.row_keystroke:
            self.check_keystroke.set_visible(True)
        elif isinstance(row, ButtonRow):
            row.check.set_visible(True)

    def _on_search_changed(self, _entry: Gtk.SearchEntry) -> None:
        self.listbox.invalidate_filter()

    def _listbox_filter_func(self, row: Gtk.ListBoxRow) -> bool:
        if not isinstance(row, ButtonRow):
            return True

        query = self.search_entry.get_text().lower()
        return query in row.description.lower()

    def _listbox_header_func(
        self, row: Gtk.ListBoxRow, before: Optional[Gtk.ListBoxRow]
    ) -> None:
        # Adds headers to those rows where a new category starts, to separate
        # different kinds of mappings.
        if row is self.row_keystroke:
            section = _("Keystrokes")
        elif isinstance(row, ButtonRow):
            section = row.section
        else:
            return

        if (
            isinstance(before, ButtonRow)
            and before.section == section
        ):
            row.set_header(None)
            return

        label = Gtk.Label(
            label=section,
            xalign=0.0,
            margin_start=6,
            margin_top=12 if before is not None else 0,
            margin_bottom=6,
        )
        label.add_css_class("heading")
        row.set_header(label)

    def _grab_seat(self) -> bool:
        # Ask the compositor to deliver system shortcuts (Super, Alt+Tab, …)
        # to us while capturing a macro.
        root = self.get_root()
        if root is None:
            return False
        surface = root.get_surface()
        if not isinstance(surface, Gdk.Toplevel):
            return False
        surface.inhibit_system_shortcuts(None)
        self._shortcuts_inhibited = True
        return True

    def _release_grab(self) -> None:
        if not self._shortcuts_inhibited:
            return
        root = self.get_root()
        if root is not None:
            surface = root.get_surface()
            if isinstance(surface, Gdk.Toplevel):
                surface.restore_system_shortcuts()
        self._shortcuts_inhibited = False

    def _create_current_macro(self) -> None:
        if self._current_macro is not None:
            self._current_macro.disconnect_by_func(self._on_macro_set)
            self._current_macro.disconnect_by_func(self._on_macro_updated)

        if self._action_type == RatbagdButton.ActionType.KEY:
            self._current_macro = RatbagdMacro.from_ratbag(
                [
                    (RatbagdButton.Macro.KEY_PRESS, self._mapping),
                    (RatbagdButton.Macro.KEY_RELEASE, self._mapping),
                ]
            )
        elif self._action_type == RatbagdButton.ActionType.MACRO and isinstance(
            self._mapping, RatbagdMacro
        ):
            self._current_macro = RatbagdMacro.from_ratbag(self._mapping.keys)
        else:
            self._current_macro = RatbagdMacro()

        self._current_macro.connect("macro-set", self._on_macro_set)
        self._current_macro.connect("notify::keys", self._on_macro_updated)
        self._on_macro_updated(self._current_macro, None)

    def _on_key_pressed(
        self,
        _controller: Gtk.EventControllerKey,
        keyval: int,
        keycode: int,
        state: Gdk.ModifierType,
    ) -> bool:
        if self.stack.get_visible_child_name() != "capture":
            return False
        return self._do_key_event(keyval, keycode, state, pressed=True)

    def _on_key_released(
        self,
        _controller: Gtk.EventControllerKey,
        keyval: int,
        keycode: int,
        state: Gdk.ModifierType,
    ) -> bool:
        if self.stack.get_visible_child_name() != "capture":
            return False
        return self._do_key_event(keyval, keycode, state, pressed=False)

    def _do_key_event(
        self, keyval: int, keycode: int, state: Gdk.ModifierType, pressed: bool
    ) -> bool:
        # Normalize tab.
        if keyval == Gdk.KEY_ISO_Left_Tab:
            keyval = Gdk.KEY_Tab

        if keyval == Gdk.KEY_Sys_Req and (state & Gdk.ModifierType.ALT_MASK):
            keyval = Gdk.KEY_Print

        if pressed:
            macro_type = RatbagdButton.Macro.KEY_PRESS
        else:
            macro_type = RatbagdButton.Macro.KEY_RELEASE

        if not self._XORG_KEYCODE_OFFSET <= keycode <= 255:
            print("Keycode is not within the valid range.", file=sys.stderr)
        else:
            assert self._current_macro is not None
            self._current_macro.append(macro_type, keycode - self._XORG_KEYCODE_OFFSET)
        return True

    def _on_macro_updated(
        self, _macro: RatbagdMacro, _pspec: Optional[GObject.ParamSpec]
    ) -> None:
        current_macro = str(self._current_macro)
        self.label_keystroke.set_label(current_macro)
        self.label_preview.set_label(current_macro)

    def _on_macro_set(self, macro: RatbagdMacro) -> None:
        # A macro has been set; update accordingly.
        if (
            RatbagdButton.ActionType.KEY in self._button.action_types
            and len(macro.keys) == 2
        ):  # single key (press + release events)
            self._action_type = RatbagdButton.ActionType.KEY
            _macro_type, value = macro.keys[0]
            self._mapping = value
        else:
            self._action_type = RatbagdButton.ActionType.MACRO
            self._mapping = macro
        self.stack.set_visible_child_name("overview")
        self._release_grab()

    @Gtk.Template.Callback("_on_row_activated")
    def _on_row_activated(self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        if row is self.row_keystroke:
            if not self._grab_seat():
                print(
                    "Unable to inhibit system shortcuts; capturing anyway",
                    file=sys.stderr,
                )
            self._create_current_macro()
            self.stack.set_visible_child_name("capture")
        elif isinstance(row, ButtonRow):
            self._action_type = row.action_type
            self._mapping = row.value
            self._set_checked_row(row)

    @Gtk.Template.Callback("_on_apply_button_clicked")
    def _on_apply_button_clicked(self, _button: Gtk.Button) -> None:
        if self.stack.get_visible_child_name() == "capture":
            assert self._current_macro is not None
            self._current_macro.accept()

        self.emit("response", Gtk.ResponseType.APPLY)

    @Gtk.Template.Callback("_on_handedness_changed")
    def _on_handedness_changed(
        self, toggles: Adw.ToggleGroup, _pspec: GObject.ParamSpec
    ) -> None:
        self._action_type = RatbagdButton.ActionType.BUTTON
        if toggles.get_active_name() == "left":
            self._mapping = ButtonDialog.LEFT_HANDED_MODE
        else:
            self._mapping = ButtonDialog.RIGHT_HANDED_MODE

    @GObject.Property
    def action_type(self) -> RatbagdButton.ActionType:
        """The action type as last set in the dialog, one of
        RatbagdButton.ActionType.*."""
        return self._action_type

    @GObject.Property
    def mapping(self) -> Union[RatbagdMacro, int]:
        """The mapping as last set in the dialog. Note that the type depends on
        action_type, and as such you should check that before using this
        property. A custom value of ButtonDialog.LEFT_HANDED_MODE means that
        the left- and right mouse buttons should be swapped, whereas
        ButtonDialog.RIGHT_HANDED_MODE means that the buttons should be as
        usual."""
        return self._mapping
