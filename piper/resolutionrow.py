# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Optional
from gettext import gettext as _

import gi

from .ratbagd import RatbagdResolution
from .util.gobject import connect_signal_with_weak_ref

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GObject, Gdk, Gtk, GLib, Adw  # noqa


@Gtk.Template(resource_path="/org/freedesktop/Piper/ui/ResolutionRow.ui")
class ResolutionRow(Adw.ActionRow):
    """A Adw.ActionRow subclass to configure a resolution.
    
    We inherit from ActionRow and add a SpinButton because Adw.SpinRow is final.
    """

    __gtype_name__ = "ResolutionRow"

    CAP_SEPARATE_XY_RESOLUTION = False
    CAP_DISABLE = False

    def __init__(
        self, resolution: RatbagdResolution, resolutions_page, *args, **kwargs
    ) -> None:
        super().__init__(*args, **kwargs)

        self.resolutions_page = resolutions_page
        self._resolution = resolution
        self.resolutions = resolution.resolutions
        
        # --- Custom Layout Construction ---
        # We want "Label Above" the SpinButton.
        # AdwActionRow title is always on the left.
        # So we disable the standard title and build a vertical box in the content area.
        
        self.set_title("") # Clear standard title
        
        # Vertical Box to hold Custom Title and SpinButton
        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        content_box.set_valign(Gtk.Align.CENTER)
        content_box.set_halign(Gtk.Align.CENTER) # Align center
        content_box.set_margin_top(8)
        content_box.set_margin_bottom(8)
        
        # Custom Title Label
        self.title_label = Gtk.Label(label=_("DPI Profile {}").format(resolution.index + 1))
        self.title_label.set_halign(Gtk.Align.CENTER) # Align center
        self.title_label.add_css_class("body") 
        self.title_label.add_css_class("title") # Make it look like a title
        content_box.append(self.title_label)
        
        # SpinButton
        self.spin_button = Gtk.SpinButton()
        self.spin_button.set_valign(Gtk.Align.CENTER)
        self.spin_button.set_focusable(True)
        # Make SpinButton wider if needed
        self.spin_button.set_width_chars(8)
        content_box.append(self.spin_button)
        
        # Add the Box as the custom child of AdwActionRow
        self.set_child(content_box)
        
        # --- Value Adjustment ---
        minres = self.resolutions[0]
        maxres = self.resolutions[-1]
        
        adjustment = Gtk.Adjustment(
            value=resolution.resolution[0],
            lower=minres,
            upper=maxres,
            step_increment=50, # Default, updated dynamically
            page_increment=100,
            page_size=0
        )
        self.spin_button.set_adjustment(adjustment)
        self.spin_button.set_digits(0)
        self.spin_button.set_snap_to_ticks(True)
        
        # Connect signal for value changes
        adjustment.connect("value-changed", self._on_value_changed)

        # Capabilities
        if RatbagdResolution.CAP_SEPARATE_XY_RESOLUTION in resolution.capabilities:
            self.CAP_SEPARATE_XY_RESOLUTION = True
        if RatbagdResolution.CAP_DISABLE in resolution.capabilities:
            self.CAP_DISABLE = True
            
        # UI Elements (Suffixes/Prefixes)
        
        # 1. Set Active Button
        self._active_button = Gtk.Button(icon_name="emblem-ok-symbolic")
        self._active_button.set_tooltip_text(_("Set as Active"))
        self._active_button.add_css_class("flat")
        self._active_button.connect("clicked", self._on_active_button_clicked)
        self.add_suffix(self._active_button)
        
        # 2. Delete Button
        self._delete_button = Gtk.Button(icon_name="user-trash-symbolic")
        self._delete_button.set_tooltip_text(_("Delete Resolution"))
        self._delete_button.add_css_class("flat")
        self._delete_button.add_css_class("destructive-action")
        self._delete_button.connect("clicked", self._on_delete_button_clicked)
        self.add_suffix(self._delete_button)

        # Status Icon (Active Checkmark - Prefix)
        self._active_icon = Gtk.Image(icon_name="object-select-symbolic")
        self._active_icon.set_tooltip_text(_("Active Resolution"))
        self.add_prefix(self._active_icon)

        # Connect Ratbagd Signals
        self._active_handler = connect_signal_with_weak_ref(
            self, resolution, "notify::is-active", self._on_status_changed
        )
        self._disabled_handler = connect_signal_with_weak_ref(
            self, resolution, "notify::is-disabled", self._on_status_changed
        )
        connect_signal_with_weak_ref(
            self, resolution, "notify::resolution", self._on_profile_resolution_changed
        )

        # Initial Update
        self._on_status_changed(resolution, _pspec=None)
        
    def _on_value_changed(self, adjustment: Gtk.Adjustment) -> None:
        val = adjustment.get_value()
        
        # Snap to nearest allowed resolution
        # Find closest
        closest_res = min(self.resolutions, key=lambda x: abs(x - val))
        
        if closest_res != val:
            # Prevent feedback loop if slightly off
            if abs(closest_res - val) > 0.1: 
                adjustment.set_value(closest_res)
                return

        # Update Ratbagd
        res = int(closest_res)
        current = self._resolution.resolution[0]
        if res != current:
            new_res = (res, res) if self.CAP_SEPARATE_XY_RESOLUTION else (res,)
            self._resolution.resolution = new_res
            
        # Update increments for better spinning
        idx = self.resolutions.index(res)
        
        # Calculate next step up
        if idx < len(self.resolutions) - 1:
            step_up = self.resolutions[idx + 1] - res
        else:
            step_up = 50 # Fallback
            
        # Calculate next step down
        if idx > 0:
            step_down = res - self.resolutions[idx - 1]
        else:
            step_down = 50 # Fallback
            
        # Use simple logic or avg for standard step
        adjustment.set_step_increment(step_up)


    def _on_profile_resolution_changed(
        self, resolution: RatbagdResolution, _pspec: GObject.ParamSpec
    ) -> None:
        val = resolution.resolution[0]
        if self.spin_button.get_value() != val:
             self.spin_button.set_value(val)

    def _on_status_changed(
        self, resolution: RatbagdResolution, _pspec: Optional[GObject.ParamSpec]
    ) -> None:
        is_active = resolution.is_active
        print(f"DEBUG: ResolutionRow _on_status_changed. Active={is_active}")
        
        # "Active" Icon Prefix
        self._active_icon.set_visible(is_active)
        
        # "Set Active" Button Suffix
        self._active_button.set_visible(not is_active)
        self._active_button.set_sensitive(not is_active)
        
        # "Delete" Button Suffix
        # Can only delete if allowed and not active
        can_delete = self.CAP_DISABLE and not is_active and not resolution.is_default
        self._delete_button.set_sensitive(can_delete)
        
        if is_active:
            self.add_css_class("active-resolution")
            if self.resolutions_page and self.resolutions_page.listbox:
                self.resolutions_page.listbox.select_row(self)
        else:
            self.remove_css_class("active-resolution")

    def _on_active_button_clicked(self, btn: Gtk.Button) -> None:
        self._resolution.set_active()

    def _on_delete_button_clicked(self, btn: Gtk.Button) -> None:
        self._resolution.set_disabled(True)

