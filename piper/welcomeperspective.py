# SPDX-License-Identifier: GPL-2.0-or-later

from typing import List

from .devicerow import DeviceRow
from .ratbagd import RatbagdDevice

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GObject, Gtk, Adw  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/WelcomePerspective.ui")
class WelcomePerspective(Adw.NavigationPage):
    """The perspective to show a selection of devices."""

    __gtype_name__ = "WelcomePerspective"

    __gsignals__ = {
        "device-selected": (
            GObject.SignalFlags.RUN_FIRST,
            None,
            (GObject.TYPE_PYOBJECT,),
        ),
    }

    listbox: Gtk.ListBox = Gtk.Template.Child()  # type: ignore
    button_menu: Gtk.MenuButton = Gtk.Template.Child()  # type: ignore

    def __init__(self, *args, **kwargs) -> None:
        """Instantiates a new WelcomePerspective."""
        super().__init__(*args, **kwargs)
        self.init_template()
        self.listbox.set_sort_func(self._listbox_sort_func)

    def set_devices(self, devices: List[RatbagdDevice]) -> None:
        """Sets the devices to present to the user.

        @param devices The devices to present, as [ratbagd.RatbagdDevice]
        """
        while child := self.listbox.get_first_child():
            self.listbox.remove(child)

        for device in devices:
            self.add_device(device)

    def add_device(self, device: RatbagdDevice) -> None:
        """Add a device to the list.

        @param device The device to add, as ratbagd.RatbagdDevice
        """
        self.listbox.append(DeviceRow(device))

    def remove_device(self, device: RatbagdDevice) -> None:
        """Remove a device from the list.

        @param device The device to remove, as ratbagd.RatbagdDevice
        """
        child = self.listbox.get_first_child()
        while child:
            next_child = child.get_next_sibling()
            if isinstance(child, DeviceRow) and child.device is device:
                self.listbox.remove(child)
                break
            child = next_child

    @Gtk.Template.Callback("_on_device_row_activated")
    def _on_device_row_activated(self, _listbox: Gtk.ListBox, row: DeviceRow) -> None:
        self.emit("device-selected", row.device)

    def _listbox_sort_func(self, row1: DeviceRow, row2: DeviceRow) -> int:
        name1 = row1.device.name.casefold()
        name2 = row2.device.name.casefold()
        if name1 < name2:
            return -1
        if name1 == name2:
            return 0
        return 1
