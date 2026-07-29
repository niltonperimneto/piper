# SPDX-License-Identifier: GPL-2.0-or-later

from gettext import gettext as _

import sys

import gi

from .ratbagd import RatbagdDevice
from .svg import get_product_name, get_svg

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GdkPixbuf, GObject, Gtk, Rsvg  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/DeviceRow.ui")
class DeviceRow(Adw.ActionRow):
    """An Adw.ActionRow to present a device in the welcome perspective."""

    __gtype_name__ = "DeviceRow"

    image: Gtk.Image = Gtk.Template.Child()  # type: ignore

    def __init__(self, device: RatbagdDevice, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._device = device

        # The SVG lookup table knows most devices by a friendlier product name
        # than the kernel reports; fall back to the kernel name when it doesn't.
        self.set_title(get_product_name(device.model) or device.name)
        fw_version = device.firmware_version
        if fw_version:
            self.set_subtitle(_("Firmware {}").format(fw_version))

        try:
            svg_bytes = get_svg(device.model)
            assert svg_bytes is not None
            handle = Rsvg.Handle.new_from_data(svg_bytes)
            assert handle is not None
            pixbuf = handle.get_pixbuf_sub("#Device")
            if pixbuf is None:
                print(
                    f"Device {device.name}'s SVG is incompatible",
                    file=sys.stderr,
                )
            else:
                pixbuf = pixbuf.scale_simple(64, 64, GdkPixbuf.InterpType.BILINEAR)
                if pixbuf is None:
                    print("Cannot resize device SVG", file=sys.stderr)
                else:
                    self.image.set_from_paintable(Gdk.Texture.new_for_pixbuf(pixbuf))
        except FileNotFoundError:
            print(
                f"Device {device.name} has no image or its path is invalid",
                file=sys.stderr,
            )

    @GObject.Property
    def device(self) -> RatbagdDevice:
        return self._device
