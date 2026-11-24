"""One compact popup for all device parameter schemas."""
from gi.repository import Gtk
from parameter_controls import validate_changes


class ParameterPopup(Gtk.Popover):
    def __init__(self,anchor,definition,apply,notify):
        super().__init__(relative_to=anchor)
        self.get_style_context().add_class('module-frame');self.get_style_context().add_class('module-editor')
        self.definition=definition;self.apply=apply;self.notify=notify;self.controls={}
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8);box.set_border_width(10)
        title=Gtk.Label(label=definition['name'],xalign=0);title.get_style_context().add_class('section-detail');box.pack_start(title,False,False,0)
        scroll=Gtk.ScrolledWindow();scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
        scroll.set_max_content_height(330);scroll.set_propagate_natural_height(True)
        grid=Gtk.Grid(column_spacing=12,row_spacing=6)
        for row,p in enumerate(definition['parameters']):
            label=Gtk.Label(label=p['name'],xalign=0);label.set_max_width_chars(22);label.set_line_wrap(True)
            if p.get('options'):
                control=Gtk.ComboBoxText()
                for item in p['options']:control.append(str(item['value']),item['label'])
                control.set_active_id(str(int(p['value'])))
            else:
                control=Gtk.SpinButton.new_with_range(p['min'],p['max'],p.get('step',1));control.set_numeric(True);control.set_width_chars(7)
                step=p.get('step',1);control.set_digits(0 if step>=1 else min(4,max(1,len(str(step).partition('.')[2]))));control.set_value(p['value'])
            control.set_sensitive(not p.get('readonly'));grid.attach(label,0,row,1,1);grid.attach(control,1,row,1,1);self.controls[str(p['id'])]=control
        scroll.add(grid);box.pack_start(scroll,True,True,0)
        buttons=Gtk.Box(spacing=6);buttons.set_halign(Gtk.Align.END)
        close=Gtk.Button(label='Chiudi');close.connect('clicked',lambda _:self.popdown());buttons.pack_start(close,False,False,0)
        apply_button=Gtk.Button(label='Applica');apply_button.connect('clicked',self.submit);buttons.pack_start(apply_button,False,False,0)
        apply_button.set_sensitive(bool(definition['parameters']));box.pack_start(buttons,False,False,0);self.add(box);self.show_all();self.popup()
    def submit(self,*_):
        values={}
        for p in self.definition['parameters']:
            control=self.controls[str(p['id'])]
            value=int(control.get_active_id()) if p.get('options') else control.get_value()
            if value!=p['value'] and not p.get('readonly'):values[str(p['id'])]=value
        if not values:self.popdown();return
        try:validate_changes(self.definition['parameters'],values)
        except ValueError as exc:self.notify(str(exc));return
        self.apply(self.definition,values);self.popdown()
