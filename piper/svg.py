# SPDX-License-Identifier: GPL-2.0-or-later

import configparser
from functools import lru_cache, cache
from typing import Optional

from gi.repository import Gio  # noqa

_FALLBACK_SVG = "fallback.svg"


@lru_cache(maxsize=1)
def _lookup_table() -> configparser.ConfigParser:
    # The lookup table is a static resource, so parse it once rather than on
    # every device row and every device stage.
    resource = Gio.resources_lookup_data(
        "/org/freedesktop/Piper/svgs/svg-lookup.ini", Gio.ResourceLookupFlags.NONE
    )

    data = resource.get_data()
    assert data is not None
    config = configparser.ConfigParser()
    config.read_string(data.decode("utf-8"), source="svg-lookup.ini")
    assert config.sections()
    return config


@cache
def _match(model: str) -> tuple[Optional[str], str]:
    """Resolves a device model to its (product name, SVG filename).

    The product name is the lookup table's section header, something like
    "Logitech G502 Hero"; it is None for devices we have no entry for.
    """
    if not model.startswith(("usb:", "bluetooth:")):
        return None, _FALLBACK_SVG

    bus, vid, pid, version = model.split(":")
    # Where the version is 0 (virtually all devices) we drop it. This way the
    # DeviceMatch lines are less confusing.
    usbid = ":".join([bus, vid, pid]) if int(version) == 0 else model

    config = _lookup_table()
    for section in config.sections():
        matches = config[section]["DeviceMatch"].split(";")
        if usbid in matches:
            return section, config[section]["Svg"]

    return None, _FALLBACK_SVG


def get_svg(model: str) -> Optional[bytes]:
    """Returns the SVG data for the given device model."""
    _product_name, filename = _match(model)
    resource = Gio.resources_lookup_data(
        f"/org/freedesktop/Piper/svgs/{filename}", Gio.ResourceLookupFlags.NONE
    )

    return resource.get_data()


def get_product_name(model: str) -> Optional[str]:
    """Returns the product name the SVG lookup table knows this model by.

    This is usually friendlier than the kernel-provided device name. Returns
    None for unknown devices, in which case callers should fall back to it.
    """
    product_name, _filename = _match(model)
    return product_name
