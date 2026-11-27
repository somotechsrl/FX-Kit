"""Preserve command availability while enabling only the selected context."""
from gi.repository import Gtk
from button_size import compact_button


class ContextGate:
    def __init__(self,*args,**kwargs):
        self.context_active=True;self.command_available=True
        super().__init__(*args,**kwargs)
        compact_button(self)
    def set_sensitive(self,available):
        self.command_available=bool(available)
        super().set_sensitive(self.command_available and self.context_active)
    def set_context_active(self,active):
        self.context_active=bool(active)
        super().set_sensitive(self.command_available and self.context_active)


class ContextButton(ContextGate,Gtk.Button):pass
class ContextToggleButton(ContextGate,Gtk.ToggleButton):pass


def set_action_context(controls,active):
    for control in controls:
        if isinstance(control,ContextGate):control.set_context_active(active)
