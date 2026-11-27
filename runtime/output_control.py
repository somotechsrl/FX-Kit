"""Fixed output card: selection, post-volume stereo VU and remembered gain."""
from gi.repository import Gtk
from audio_format import meter_fraction,db_text
from output_level import MIN_DB,level_db,set_level


class OutputControl(Gtk.Box):
    HEIGHT=94
    def __init__(self,button,names,notice):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=2)
        self.names=names;self.notice=notice;self.syncing=False;self.dragging=False
        self.get_style_context().add_class('routing-output')
        self.pack_start(button,False,False,0)
        self.meters=[]
        for channel in ('L','R'):
            row=Gtk.Box(spacing=3);row.pack_start(Gtk.Label(label=channel),False,False,0)
            meter=Gtk.ProgressBar();meter.set_hexpand(True);meter.get_style_context().add_class('output-vu')
            meter.get_accessible().set_name(channel+' · livello uscita '+names[0].partition(':')[0])
            row.pack_start(meter,True,True,0);self.pack_start(row,False,False,0);self.meters.append(meter)
        row=Gtk.Box(spacing=3)
        self.slider=Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL,MIN_DB,0,.1)
        self.slider.set_draw_value(False);self.slider.set_hexpand(True);self.slider.set_size_request(64,22)
        self.slider.get_accessible().set_name('Volume uscita '+names[0].partition(':')[0])
        self.slider.connect('value-changed',self.changed)
        self.slider.connect('button-press-event',lambda *_:self.drag(True))
        self.slider.connect('button-release-event',lambda *_:self.drag(False))
        self.value=Gtk.Label(xalign=1);self.value.set_width_chars(8)
        row.pack_start(self.slider,True,True,0);row.pack_start(self.value,False,False,0)
        self.pack_start(row,False,False,0)
    def drag(self,active):self.dragging=active;return False
    def changed(self,slider):
        if self.syncing:return
        db=slider.get_value();self.value.set_text('−∞ dB' if db<=MIN_DB else f'{db:.2f} dB')
        try:set_level(self.names,db)
        except (OSError,ValueError) as exc:self.notice('Volume uscita · '+str(exc))
    def update(self,state,prefs):
        db=level_db(self.names,prefs)
        if not self.dragging:
            self.syncing=True
            try:self.slider.set_value(db)
            finally:self.syncing=False
            self.value.set_text('−∞ dB' if db<=MIN_DB else f'{db:.2f} dB')
        levels=next((item['peaks'] for item in state.get('outputs',[]) if item['ports']==self.names),[-121.,-121.])
        if not state.get('ready'):levels=[None,None]
        for meter,peak in zip(self.meters,levels):
            meter.set_fraction(meter_fraction(peak));meter.set_tooltip_text(db_text(peak))
            meter.get_accessible().set_description(db_text(peak))
            style=meter.get_style_context()
            for name,active in (('clip',peak is not None and peak>=0),('warn',peak is not None and -6<=peak<0)):
                style.add_class(name) if active else style.remove_class(name)
