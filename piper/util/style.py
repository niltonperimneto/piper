# SPDX-License-Identifier: GPL-2.0-or-later

"""Runtime-generated CSS for the device stage's hotspot colors.

The hotspots on the device drawing are colored from the desktop accent, one hue
each, so they stay in the family the user chose while remaining tellable apart.
CSS cannot do that on its own — it has no hue arithmetic — and GTK has no API to
set a custom property on a widget from code. So the colors are computed in
Python and handed to CSS through a small generated stylesheet that declares
nothing but ``--tint`` and ``--tint-fg``; everything derived from them lives in
``data/style.css``.

One provider serves a whole stage rather than one per hotspot, and it is
regenerated when the accent or the color scheme changes.
"""

from itertools import count
from typing import Optional

import gi

from .color import RGB255, accent_variants, contrast_fg, rgba_to_rgb255, to_css_hex

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gtk  # noqa

_counter = count()

# Used when libadwaita cannot tell us the accent color, which is also what
# GNOME's own default is.
_FALLBACK_ACCENT: RGB255 = (53, 132, 228)


class HuePalette:
    """A set of accent-derived colors, exposed to CSS as ``--tint`` classes.

    Ask for a class name with :meth:`css_class` and add it to a widget; ask for
    the same index's :meth:`color` to draw with it, so a widget and whatever is
    painted for it can never disagree.
    """

    def __init__(self, widget: Gtk.Widget) -> None:
        self._widget = widget
        self._provider: Optional[Gtk.CssProvider] = None
        self._colors: list[RGB255] = []
        self._count = 0
        self._prefix = f"piper-tint-{next(_counter)}"

        manager = Adw.StyleManager.get_default()
        self._manager = manager
        self._handlers = [
            manager.connect("notify::accent-color", self._on_style_changed),
            manager.connect("notify::dark", self._on_style_changed),
        ]

    def css_class(self, index: int) -> str:
        """The style class carrying the color for this index."""
        return f"{self._prefix}-{index}"

    def color(self, index: int) -> Optional[RGB255]:
        """The color at this index, or None if the palette is not that big."""
        if 0 <= index < len(self._colors):
            return self._colors[index]
        return None

    def set_count(self, count: int) -> None:
        """Sets how many colors the palette should spread around the wheel."""
        if count == self._count:
            return
        self._count = count
        self._regenerate()

    def detach(self) -> None:
        """Releases the provider and stops following the style manager."""
        for handler in self._handlers:
            self._manager.disconnect(handler)
        self._handlers = []
        self._remove_provider()

    def _on_style_changed(self, *_args) -> None:
        self._regenerate()

    def _accent(self) -> RGB255:
        if hasattr(self._manager, "get_accent_color_rgba"):
            return rgba_to_rgb255(self._manager.get_accent_color_rgba())
        return _FALLBACK_ACCENT

    def _remove_provider(self) -> None:
        if self._provider is None:
            return
        display = self._widget.get_display() or Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.remove_provider_for_display(display, self._provider)
        self._provider = None

    def _regenerate(self) -> None:
        self._remove_provider()
        self._colors = accent_variants(
            self._accent(), self._count, self._manager.get_dark()
        )
        if not self._colors:
            return

        rules = "\n".join(
            f".{self.css_class(index)} {{"
            f" --tint: {to_css_hex(color)};"
            f" --tint-fg: {to_css_hex(contrast_fg(color))}; }}"
            for index, color in enumerate(self._colors)
        )

        provider = Gtk.CssProvider()
        provider.load_from_string(rules)

        display = self._widget.get_display() or Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
            self._provider = provider
