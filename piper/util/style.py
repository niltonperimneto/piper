# SPDX-License-Identifier: GPL-2.0-or-later

"""Runtime-generated CSS for per-device tinting.

GTK has no API to set a CSS custom property on a widget from code, and a
stylesheet cannot know a color that only exists at runtime — the color a
device's LEDs happen to be set to. So each tinted widget gets a generated style
class of its own, holding nothing but a ``--tint`` declaration. Everything
derived from it, including the light/dark difference, lives in
``data/style.css``.
"""

from itertools import count
from typing import Optional

import gi

from .color import RGB255, to_css_hex

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gtk  # noqa

_counter = count()


class DynamicTint:
    """Tints a widget with a color chosen at runtime.

    The widget needs a style rule that consumes ``--tint``; see
    ``.device-stage`` in ``data/style.css``.
    """

    def __init__(self, widget: Gtk.Widget) -> None:
        self._widget = widget
        self._provider: Optional[Gtk.CssProvider] = None
        self._color: Optional[RGB255] = None
        self._css_class = f"piper-tint-{next(_counter)}"

        widget.connect("destroy", lambda _widget: self.detach())

    def set_color(self, color: Optional[RGB255]) -> None:
        """Sets the tint color, or removes the tint when given None."""
        if color == self._color:
            return
        self._color = color
        self._apply()

    def detach(self) -> None:
        """Removes the tint and releases the provider."""
        self._remove_provider()
        self._widget.remove_css_class(self._css_class)

    def _remove_provider(self) -> None:
        if self._provider is None:
            return
        display = self._widget.get_display() or Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.remove_provider_for_display(display, self._provider)
        self._provider = None

    def _apply(self) -> None:
        self._remove_provider()

        if self._color is None:
            self._widget.remove_css_class(self._css_class)
            return

        provider = Gtk.CssProvider()
        provider.load_from_string(
            f".{self._css_class} {{ --tint: {to_css_hex(self._color)}; }}"
        )

        display = self._widget.get_display() or Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
            self._provider = provider

        self._widget.add_css_class(self._css_class)
