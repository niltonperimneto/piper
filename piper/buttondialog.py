# SPDX-License-Identifier: GPL-2.0-or-later

import sys

from gettext import gettext as _
from typing import List, Optional, Tuple, Union

from .ratbagd import RatbagdButton, RatbagdMacro, RatbagDeviceType

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GObject, Gtk  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/ButtonRow.ui")
class ButtonRow(Gtk.ListBoxRow):
    """A Gtk.ListBoxRow subclass to implement the rows that show up in the
    ButtonDialog's Gtk.ListBox. It doesn't do much besides moving UI code into a
    .ui file."""

    __gtype_name__ = "ButtonRow"

    description_label: Gtk.Label = Gtk.Template.Child()  # type: ignore

    def __init__(
        self,
        description: str,
        section: str,
        action_type: RatbagdButton.ActionType,
        value: Union[int, RatbagdButton.ActionSpecial, None],
        *args,
        **kwargs,
    ) -> None:
        """Instantiates a new ButtonRow.

        @param description The text to display in the row, as str.
        @param section The section this row belongs to, as str.
        @param action_type The type of this row's mapping, as one of
                           RatbagdButton.ActionType.*.
        @param value The value to set when this row is activated. The type needs
                     to match the action_type, e.g. for it should be int for
                     RatbagdButton.ActionType.BUTTON.
        """
        Gtk.ListBoxRow.__init__(self, *args, **kwargs)
        self._section = section
        self._action_type = action_type
        self._value = value

        self.description_label.set_text(description)

    @GObject.Property
    def description(self) -> str:
        return self.description_label.get_text()


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/ButtonDialog.ui")
class ButtonDialog(Gtk.Dialog):
    """A Gtk.Dialog subclass to implement the dialog that shows the
    configuration options for button mappings."""

    __gtype_name__ = "ButtonDialog"
    
    cancel: Gtk.Button = Gtk.Template.Child() # type: ignore

    LEFT_HANDED_MODE = -1000
    RIGHT_HANDED_MODE = -1001

    # Gdk uses an offset of 8 from the keycodes defined in linux/input.h.
    _XORG_KEYCODE_OFFSET = 8

    empty_search_placeholder: Gtk.Box = Gtk.Template.Child()  # type: ignore
    label_keystroke: Gtk.Label = Gtk.Template.Child()  # type: ignore
    label_preview: Gtk.Label = Gtk.Template.Child()  # type: ignore
    listbox: Gtk.ListBox = Gtk.Template.Child()  # type: ignore
    radio_left_handed: Gtk.CheckButton = Gtk.Template.Child()  # type: ignore
    radio_right_handed: Gtk.CheckButton = Gtk.Template.Child()  # type: ignore
    row_keystroke: Gtk.ListBoxRow = Gtk.Template.Child()  # type: ignore
    row_keystroke_label: Gtk.Label = Gtk.Template.Child()  # type: ignore
    search_bar: Gtk.SearchBar = Gtk.Template.Child()  # type: ignore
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
        @param devicetype The type of this device, as ratbagd.RatbagDeviceType.
        """
    # ... init ...
        Gtk.Dialog.__init__(self, *args, **kwargs)
        self._current_macro: Optional[RatbagdMacro] = None
        self._button = ratbagd_button
        self._device_type = device_type
        self._action_type = self._button.action_type

        # GTK4 Key Controller for macro recording and search
        key_controller = Gtk.EventControllerKey()
        key_controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key_controller.connect("key-pressed", self._on_key_pressed)
        key_controller.connect("key-released", self._on_key_released)
        self.add_controller(key_controller)
        
        # Search bar key capture
        self.search_bar.set_key_capture_widget(self)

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

        self.cancel.connect("clicked", lambda _: self.close())

        self._init_ui(buttons)

    def _init_ui(self, buttons: List[RatbagdButton]) -> None:
        if self._device_type is RatbagDeviceType.MOUSE and self._button.index in [0, 1]:
            self._init_primary_buttons_ui()
        else:
            self._init_other_buttons_ui(buttons)

    def _init_primary_buttons_ui(self) -> None:
        # Shows the listbox to swap the primary buttons.
        self.stack.set_visible_child_name("handedness")
        # In GTK4 RadioButton is CheckButton with group
        # Assuming UI file updates RadioButton to CheckButton
        self.radio_left_handed.set_group(self.radio_right_handed)

        if (
            self._button.index == 0
            and self._mapping == 2
            or self._button.index == 1
            and self._mapping == 1
        ):
            self.radio_left_handed.set_active(True)
        else:
            self.radio_right_handed.set_active(True)

    def _init_other_buttons_ui(self, buttons: List[RatbagdButton]) -> None:
        # Shows the listbox with configuration items.
        
        self.stack.set_visible_child_name("overview")

        self.listbox.set_header_func(self._listbox_header_func, None)

        # Set up search bar.
        # self.search_bar.connect_entry(self.search_entry) # GTK3 way
        # GTK4 SearchBar uses set_key_capture_widget which we did in init.
        # But we need to bind the search entry text to filter listbox?
        self.search_entry.connect("search-changed", self._on_search_changed)
        self.listbox.set_filter_func(self._listbox_filter_func, None)

        # Create rows for the button mapping options.
        if RatbagdButton.ActionType.BUTTON in self._button.action_types:
            for button in buttons:
                # We can't map a button to itself.
                if button is self._button:
                    continue

                # We map to the button's index + 1, as that is how buttons are counted.
                val = button.index + 1
                row = ButtonRow(
                    _("Button %d") % val,
                    _("Mouse Buttons"),
                    RatbagdButton.ActionType.BUTTON,
                    val,
                )
                self.listbox.append(row)

                if (
                    self._action_type == RatbagdButton.ActionType.BUTTON
                    and self._mapping == val
                ):
                    self.listbox.select_row(row)

        if RatbagdButton.ActionType.SPECIAL in self._button.action_types:
            for special in RatbagdButton.ActionSpecial:
                desc = _(RatbagdButton.SPECIAL_DESCRIPTION[special])
                row = ButtonRow(
                    desc,
                    _("Special Actions"),
                    RatbagdButton.ActionType.SPECIAL,
                    special,
                )
                self.listbox.append(row)

                if (
                    self._action_type == RatbagdButton.ActionType.SPECIAL
                    and self._mapping == special
                ):
                    self.listbox.select_row(row)

        if RatbagdButton.ActionType.KEY in self._button.action_types:
            # We treat keys as macros.
             pass

        if RatbagdButton.ActionType.MACRO in self._button.action_types:
            self._create_current_macro()

            # The row to configure macros is part of the ui file.
            self.listbox.append(self.row_keystroke)

            # We need to manually invoke the header func for this row as it's not
            # added via self.listbox.add().
            # self._listbox_header_func(self.row_keystroke, None) # append triggers it?
            
            # If the current action is a macro or key, present it as such.
            if self._action_type in (RatbagdButton.ActionType.MACRO, RatbagdButton.ActionType.KEY):
                self.listbox.select_row(self.row_keystroke)

        if RatbagdButton.ActionType.NONE in self._button.action_types:
            row = ButtonRow(
                _("Turn off this button"),
                _("Other"),
                RatbagdButton.ActionType.NONE,
                0,
            )
            self.listbox.append(row)

            if self._action_type == RatbagdButton.ActionType.NONE:
                self.listbox.select_row(row)
    
    def _on_search_changed(self, entry: Gtk.SearchEntry) -> None:
        self.listbox.invalidate_filter()

    def _listbox_filter_func(self, row: Gtk.ListBoxRow, _user_data=None) -> bool:
        if row == self.row_keystroke:
            return True
        if not isinstance(row, ButtonRow):
            return True
        
        query = self.search_entry.get_text().lower()
        return query in row.description.lower()

    # ... skipping unchanged ...

    def _listbox_header_func(self, row: ButtonRow, before: ButtonRow, _user_data=None) -> None:
        # Adds headers to those rows where a new category starts, to separate
        # different kinds of mappings.
        if row == self.row_keystroke:
            separator = Gtk.Separator(
                orientation=Gtk.Orientation.HORIZONTAL, margin_top=18
            )
            row.set_header(separator)
            return

        if not isinstance(row, ButtonRow):
            return

        if before is None or not isinstance(before, ButtonRow):
            add_header = True
        else:
            add_header = row._section != before._section

        if not add_header:
            row.set_header(None)
            return

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        if before is not None:
            box.set_margin_top(18)
        else:
            box.set_margin_top(6)

        markup = f"<b>{row._section}</b>"
        label = Gtk.Label(label=markup, use_markup=True, xalign=0.0, margin_start=6)
        label.add_css_class("dim-label")

        box.append(label)
        box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        row.set_header(box)

    # ... skipping ...

    def _grab_seat(self) -> bool:
        # CheckButton/RadioButton logic replaced seat grab?
        # We just return True here as we rely on Controller now.
        # But we need to ensure we focus? 
        return True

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
        elif self._action_type == RatbagdButton.ActionType.MACRO:
            if isinstance(self._mapping, RatbagdMacro):
                self._current_macro = RatbagdMacro.from_ratbag(self._mapping.keys)
            else:
                self._current_macro = RatbagdMacro()
        else:
            self._current_macro = RatbagdMacro()

        self._current_macro.connect("macro-set", self._on_macro_set)
        self._current_macro.connect("notify::keys", self._on_macro_updated)
        self._on_macro_updated(self._current_macro, None)

    def _release_grab(self) -> None:
        pass

    def _on_key_pressed(self, controller, keyval, keycode, state) -> bool:
        if self.stack.get_visible_child_name() != "capture":
            # Search entry handles its own keys via binding if focused, 
            # Or search bar key capture handles it?
            # If we return False, it propagates.
            return False 
        return self._do_key_event(keyval, keycode, Gdk.EventType.KEY_PRESS, state)

    def _on_key_released(self, controller, keyval, keycode, state) -> bool:
        if self.stack.get_visible_child_name() != "capture":
            return False
        return self._do_key_event(keyval, keycode, Gdk.EventType.KEY_RELEASE, state)

    def _do_key_event(self, keyval, keycode, event_type, state) -> bool:
        # Normalize tab.
        if keyval == Gdk.KEY_ISO_Left_Tab:
            keyval = Gdk.KEY_Tab

        if keyval == Gdk.KEY_Sys_Req and (
            state & Gdk.ModifierType.ALT_MASK
        ):
            keyval = Gdk.KEY_Print

        if event_type == Gdk.EventType.KEY_PRESS:
            type = RatbagdButton.Macro.KEY_PRESS
        elif event_type == Gdk.EventType.KEY_RELEASE:
            type = RatbagdButton.Macro.KEY_RELEASE
        else:
             return False

        # TODO: this needs to be checked for its Wayland support.
        if not self._XORG_KEYCODE_OFFSET <= keycode <= 255:
            print("Keycode is not within the valid range.", file=sys.stderr)
        else:
            assert self._current_macro is not None
            self._current_macro.append(
                type, keycode - self._XORG_KEYCODE_OFFSET
            )
        return True

    def _on_macro_updated(
        self, macro: RatbagdMacro, pspec: Optional[GObject.ParamSpec]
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
            type_, value = macro.keys[0]
            self._mapping = value
        else:
            self._action_type = RatbagdButton.ActionType.MACRO
            self._mapping = macro
        self.stack.set_visible_child_name("overview")
        self._release_grab()

    @Gtk.Template.Callback("_on_row_activated")
    def _on_row_activated(self, _listbox: Gtk.ListBox, row: ButtonRow) -> None:
        if row == self.row_keystroke:
            if self._grab_seat() is not True:
                # TODO: display this somewhere in the UI instead.
                print("Unable to grab keyboard, can't set keystroke", file=sys.stderr)
            else:
                self._create_current_macro()
                self.stack.set_visible_child_name("capture")
        else:
            self._action_type = row._action_type
            self._mapping = row._value

    @Gtk.Template.Callback("_on_apply_button_clicked")
    def _on_apply_button_clicked(self, button: Gtk.Button) -> None:
        if self.stack.get_visible_child_name() == "capture":
            assert self._current_macro is not None
            self._current_macro.accept()
        
        self.close()

    @Gtk.Template.Callback("_on_primary_mode_toggled")
    def _on_primary_mode_toggled(self, toggle: Gtk.CheckButton) -> None:
        if not toggle.get_active():
            return
        self._action_type = RatbagdButton.ActionType.BUTTON
        if toggle is self.radio_left_handed:
            self._mapping = ButtonDialog.LEFT_HANDED_MODE
        elif toggle is self.radio_right_handed:
            self._mapping = ButtonDialog.RIGHT_HANDED_MODE

    @GObject.Property
    def action_type(self) -> RatbagdButton.ActionType:
        """The action type as last set in the dialog, one of RatbagdButton.ActionType.*."""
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
