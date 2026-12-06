"""GTK view for the shared effect engine."""
from gi.repository import Gtk, Pango

from context_controls import ContextButton, set_action_context
from effect_engine import EffectEngine


class EffectPanel(Gtk.Box, EffectEngine):
    def __init__(self,config,runtime,command_for,status,*,context='editor',initial_device=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=3)
        self.get_style_context().add_class('effect-controls')
        EffectEngine.__init__(self,config,runtime,command_for,status,context=context,initial_device=initial_device)
        self.buttons={}
        self.patch=Gtk.Label(label='Patch —',xalign=0);self.effect=Gtk.Label(label='Effetto —',xalign=0)
        for label in (self.patch,self.effect):
            label.set_ellipsize(Pango.EllipsizeMode.END);label.set_width_chars(28)
            label.set_selectable(True);self.pack_start(label,False,False,0)
        row=Gtk.Box(spacing=4);row.set_halign(Gtk.Align.END);row.get_style_context().add_class('effect-controls');self.control_row=row
        for label,action,role in (('A · Patch ↓','record_play','transport-play'),
                                  ('A lungo · ↑','patch_previous','context-switch'),
                                  ('B · Effetto','overdub','transport-pause'),('B lungo · ↑','effect_previous','context-switch'),('C · On/Off','pause','transport-stop')):
            button=ContextButton(label=label);button.get_style_context().add_class(role)
            button.connect('clicked',lambda _,a=action:command_for('editor',a))
            row.pack_start(button,False,False,0);self.buttons[action]=button
        from compact_fields import dock_controls
        dock_controls(self,row)
        self.render({})

    def render(self,state):
        self.state=state
        lines=self.describe().split('\n') if state else ['Patch —','Effetto —']
        for label,text in zip((self.patch,self.effect),lines):label.set_text(text);label.set_tooltip_text(text)
        for button in self.buttons.values():button.set_sensitive(bool(state))
        if state:
            for action in ('record_play','patch_previous'):self.buttons[action].set_sensitive(state['patch_count']>1)
            for action in ('overdub','effect_previous'):self.buttons[action].set_sensitive(state['effect_count']>1)
            self.buttons['pause'].set_sensitive(state['effect_count']>0)
            selected=next((e for e in state.get('effects',[]) if e['slot']==state.get('effect_slot')),None)
            if selected and not selected.get('toggle_available',True):self.buttons['pause'].set_sensitive(False)

    def poll(self, selected):
        if not self.closed:
            set_action_context(self.buttons.values(), selected == 'editor')
        EffectEngine.poll(self, selected)
