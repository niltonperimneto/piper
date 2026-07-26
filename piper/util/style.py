# SPDX-License-Identifier: GPL-2.0-or-later

"""Runtime-generated CSS for per-device tinting.

GTK cannot interpolate an arbitrary runtime color into a static stylesheet, so
widgets that need to be tinted by device state (an LED's configured color, say)
get a generated style class of their own: a tiny provider holding a single rule,
added to the display and removed again when the widget goes away.

The tint is regenerated whenever the system switches between light and dark, so
the wash stays subtle in both.
"""

from itertools import count
from typing import Optional

import gi

from .color import RGB255, is_light

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gtk  # noqa

_counter = count()

# Foreground classes, applied alongside the tint so text stays legible when the
# tint is used as a solid fill rather than a wash.
FG_ON_LIGHT = "piper-on-light"
FG_ON_DARK = "piper-on-dark"


class DynamicTint:
    """Tints a widget with a color chosen at runtime.

    The tint is applied as a soft diagonal wash rather than a solid fill, so it
    reads as atmosphere behind the content instead of a colored slab.
    """

    def __init__(self, widget: Gtk.Widget) -> None:
        self._widget = widget
        self._provider: Optional[Gtk.CssProvider] = None
        self._color: Optional[RGB255] = None
        self._css_class = f"piper-tint-{next(_counter)}"

        self._style_manager = Adw.StyleManager.get_default()
        self._dark_handler = self._style_manager.connect(
            "notify::dark", self._on_dark_changed
        )
        widget.connect("destroy", lambda _widget: self.detach())

    def set_color(self, color: Optional[RGB255]) -> None:
        """Sets the tint color, or removes the tint when given None."""
        if color == self._color:
            return
        self._color = color
        self._apply()

    def detach(self) -> None:
        """Removes the tint and releases the provider."""
        if self._dark_handler is not None:
            self._style_manager.disconnect(self._dark_handler)
            self._dark_handler = None
        self._remove_provider()
        self._widget.remove_css_class(self._css_class)
        self._widget.remove_css_class(FG_ON_LIGHT)
        self._widget.remove_css_class(FG_ON_DARK)

    def _on_dark_changed(self, *_args) -> None:
        self._apply()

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
            self._widget.remove_css_class(FG_ON_LIGHT)
            self._widget.remove_css_class(FG_ON_DARK)
            return

        red, green, blue = self._color
        dark = self._style_manager.get_dark()
        # A dark background swallows a faint wash, so lift the alpha there.
        near, mid = (0.26, 0.08) if dark else (0.18, 0.05)

        css = (
            f".{self._css_class} {{"
            f"  background-image: linear-gradient(135deg,"
            f"    rgba({red},{green},{blue},{near}) 0%,"
            f"    rgba({red},{green},{blue},{mid}) 55%,"
            f"    rgba({red},{green},{blue},0) 100%);"
            f"}}"
        )

        provider = Gtk.CssProvider()
        provider.load_from_string(css)

        display = self._widget.get_display() or Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
            self._provider = provider

        self._widget.add_css_class(self._css_class)
        if is_light(self._color):
            self._widget.add_css_class(FG_ON_LIGHT)
            self._widget.remove_css_class(FG_ON_DARK)
        else:
            self._widget.add_css_class(FG_ON_DARK)
            self._widget.remove_css_class(FG_ON_LIGHT)
