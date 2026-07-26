# SPDX-License-Identifier: GPL-2.0-or-later

"""Color helpers shared by the LED UI and the device stage.

ratbagd expresses LED colors as 0-255 RGB triples while GTK works in 0.0-1.0
``Gdk.RGBA``, so the conversion happens in several places; keep it here rather
than inlining it each time.
"""

import colorsys

import gi

gi.require_version("Gdk", "4.0")
from gi.repository import Gdk  # noqa

# Coefficients of the perceived-brightness approximation used to decide whether
# a background needs light or dark foreground text.
_LUMA_R, _LUMA_G, _LUMA_B = 0.299, 0.587, 0.114

# Perceived brightness (0-255) above which a background counts as "light".
LUMINANCE_THRESHOLD = 130.0

RGB255 = tuple[int, int, int]


def rgb255_to_rgba(color: RGB255, alpha: float = 1.0) -> Gdk.RGBA:
    """Converts a ratbagd 0-255 RGB triple to a Gdk.RGBA."""
    red, green, blue = color
    return Gdk.RGBA(red / 255.0, green / 255.0, blue / 255.0, alpha)


def rgba_to_rgb255(rgba: Gdk.RGBA) -> RGB255:
    """Converts a Gdk.RGBA to a ratbagd 0-255 RGB triple."""
    return (
        round(rgba.red * 255.0),
        round(rgba.green * 255.0),
        round(rgba.blue * 255.0),
    )


def perceived_brightness(color: RGB255) -> float:
    """Returns the perceived brightness of an RGB triple, on a 0-255 scale."""
    red, green, blue = color
    return _LUMA_R * red + _LUMA_G * green + _LUMA_B * blue


def is_light(color: RGB255) -> bool:
    """Whether the given color is light enough to need dark foreground text."""
    return perceived_brightness(color) > LUMINANCE_THRESHOLD


def hue_rotate(color: RGB255, degrees: float) -> RGB255:
    """Rotates the hue of an RGB triple, keeping saturation and value.

    Used to animate the LED cycle effect, where the device sweeps through the
    whole hue wheel.
    """
    red, green, blue = (channel / 255.0 for channel in color)
    hue, saturation, value = colorsys.rgb_to_hsv(red, green, blue)
    hue = (hue + degrees / 360.0) % 1.0
    red, green, blue = colorsys.hsv_to_rgb(hue, saturation, value)
    return (round(red * 255.0), round(green * 255.0), round(blue * 255.0))


def scale_brightness(color: RGB255, brightness: int) -> RGB255:
    """Scales an RGB triple by a ratbagd brightness value (0-255)."""
    factor = max(0, min(255, brightness)) / 255.0
    red, green, blue = color
    return (round(red * factor), round(green * factor), round(blue * factor))


def to_css_hex(color: RGB255) -> str:
    """Formats an RGB triple as a CSS hex color."""
    red, green, blue = (max(0, min(255, channel)) for channel in color)
    return f"#{red:02x}{green:02x}{blue:02x}"
