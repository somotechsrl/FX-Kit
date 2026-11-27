"""Action controls use the same compact height as Master Loop Control."""
from gi.repository import Gtk

CONTROL_HEIGHT=28
STATUS_CONTROL_HEIGHT=56


def compact_button(button):
    width,_=button.get_size_request()
    button.set_size_request(width,CONTROL_HEIGHT)
    button.set_valign(Gtk.Align.CENTER)
    button.get_style_context().add_class('compact-action')
    return button
