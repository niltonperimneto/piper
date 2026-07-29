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


# Hotspot colors are derived from the desktop accent so they stay in the family
# the user picked. A hue alone is not enough, though: a brown or a grey accent
# would produce a row of dots nobody can tell apart, and a very light one would
# lose its label. Saturation and lightness are therefore pinned to a band that
# stays legible in both color schemes, and only the hue is allowed to vary.
_VARIANT_SATURATION = 0.62
_VARIANT_LIGHTNESS_LIGHT = 0.42
_VARIANT_LIGHTNESS_DARK = 0.54


def accent_variants(accent: RGB255, count: int, dark: bool = False) -> list[RGB255]:
    """Spreads `count` distinguishable colors around the accent's hue.

    The first variant sits on the accent's own hue and the rest are spaced
    evenly around the wheel from it, so adjacent hotspots are always as far
    apart as the count allows.
    """
    if count <= 0:
        return []

    red, green, blue = (channel / 255.0 for channel in accent)
    base_hue = colorsys.rgb_to_hls(red, green, blue)[0]
    lightness = _VARIANT_LIGHTNESS_DARK if dark else _VARIANT_LIGHTNESS_LIGHT

    variants = []
    for index in range(count):
        hue = (base_hue + index / count) % 1.0
        red, green, blue = colorsys.hls_to_rgb(hue, lightness, _VARIANT_SATURATION)
        variants.append((round(red * 255.0), round(green * 255.0), round(blue * 255.0)))
    return variants


def contrast_fg(color: RGB255) -> RGB255:
    """Black or white, whichever reads better on the given color."""
    red, green, blue = (channel / 255.0 for channel in color)
    # Rec. 709 relative luminance, without the gamma step: the colors this is
    # asked about all come from accent_variants(), which keeps them mid-toned,
    # so the cheap approximation never lands near the boundary.
    luminance = 0.2126 * red + 0.7152 * green + 0.0722 * blue
    return (0, 0, 0) if luminance > 0.55 else (255, 255, 255)


def scale_brightness(color: RGB255, brightness: int) -> RGB255:
    """Scales an RGB triple by a ratbagd brightness value (0-255)."""
    factor = max(0, min(255, brightness)) / 255.0
    red, green, blue = color
    return (round(red * factor), round(green * factor), round(blue * factor))


def to_css_hex(color: RGB255) -> str:
    """Formats an RGB triple as a CSS hex color."""
    red, green, blue = (max(0, min(255, channel)) for channel in color)
    return f"#{red:02x}{green:02x}{blue:02x}"
