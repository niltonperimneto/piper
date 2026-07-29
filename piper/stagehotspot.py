# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Optional

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GObject, Gtk  # noqa

# .stage-hotspot's horizontal padding, from data/style.css. The stage needs to
# know how wide a collapsed hotspot is in order to size the drawing, and it must
# get the same answer whether or not this particular hotspot happens to be open
# at the time — otherwise the drawing would resize under the pointer.
_CHROME_WIDTH = 6


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/StageHotspot.ui")
class StageHotspot(Gtk.Button):
    """A hotspot marking one configurable part of the device drawing.

    At rest it is a small colored disc carrying the part's number, so a drawing
    with a dozen of them stays readable. It opens out into a labelled pill when
    the pointer is over it or over the part it marks, when it takes focus, or
    when the whole stage is asked to show its labels.
    """

    __gtype_name__ = "StageHotspot"

    badge: Gtk.Label = Gtk.Template.Child()  # type: ignore
    box: Gtk.Box = Gtk.Template.Child()  # type: ignore
    label: Gtk.Label = Gtk.Template.Child()  # type: ignore
    revealer: Gtk.Revealer = Gtk.Template.Child()  # type: ignore

    def __init__(
        self,
        badge: str = "",
        text: Optional[str] = None,
        *args,
        **kwargs,
    ) -> None:
        """Instantiates a new StageHotspot."""
        super().__init__(*args, **kwargs)

        self._highlighted = False
        self._labels_visible = False
        self._hue_class: Optional[str] = None

        self.badge.set_text(badge)
        if text is not None:
            self.set_text(text)

        # Keyboard users never hover, so focus has to reveal the label too.
        self.connect("notify::has-focus", self._on_focus_changed)

    def set_text(self, text: str) -> None:
        """Sets the hotspot's label.

        The text stays on the tooltip and the accessible name whether or not
        the label is revealed, so a collapsed hotspot is still identifiable.
        """
        self.label.set_text(text)
        self.set_tooltip_text(text)
        self.update_property([Gtk.AccessibleProperty.LABEL], [text])

    def get_collapsed_width(self) -> int:
        """The width this hotspot occupies with its label hidden."""
        return self.badge.measure(Gtk.Orientation.HORIZONTAL, -1)[1] + _CHROME_WIDTH

    def set_side(self, is_left: bool) -> None:
        """Tells the hotspot which side of the drawing it sits on.

        Hotspots to the left of the device grow leftwards, away from it, so the
        badge stays put against the leader line as the label appears.
        """
        if is_left:
            self.box.reorder_child_after(self.badge, self.revealer)
            self.revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_LEFT)
            self.label.set_xalign(1.0)
            self.label.set_margin_end(0)
            self.label.set_margin_start(6)
        else:
            self.box.reorder_child_after(self.revealer, self.badge)
            self.revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_RIGHT)
            self.label.set_xalign(0.0)
            self.label.set_margin_start(0)
            self.label.set_margin_end(6)

    def set_hue_class(self, css_class: str) -> None:
        """Sets the generated style class supplying this hotspot's color."""
        if self._hue_class is not None:
            self.remove_css_class(self._hue_class)
        self._hue_class = css_class
        self.add_css_class(css_class)

    def set_highlighted(self, highlighted: bool) -> None:
        """Marks the hotspot as the one the pointer is currently on."""
        if highlighted == self._highlighted:
            return
        self._highlighted = highlighted
        if highlighted:
            self.add_css_class("highlighted")
        else:
            self.remove_css_class("highlighted")
        self._sync_revealed()

    def set_labels_visible(self, visible: bool) -> None:
        """Asks the hotspot to keep its label revealed regardless of hover."""
        if visible == self._labels_visible:
            return
        self._labels_visible = visible
        self._sync_revealed()

    @GObject.Property(type=bool, default=False)
    def expanded(self) -> bool:
        """Whether the label is currently revealed."""
        return self.revealer.get_reveal_child()

    def _on_focus_changed(self, *_args) -> None:
        self._sync_revealed()

    def _sync_revealed(self) -> None:
        revealed = self._labels_visible or self._highlighted or self.has_focus()
        if revealed == self.revealer.get_reveal_child():
            return
        self.revealer.set_reveal_child(revealed)
        self.notify("expanded")
