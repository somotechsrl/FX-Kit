"""Shared full-height tuner button and raw-input chromatic tuner popover."""
import json,math,os,subprocess,sys
from pathlib import Path
from gi.repository import Gtk,GLib,Pango
from button_size import STATUS_CONTROL_HEIGHT


class TuningFork(Gtk.DrawingArea):
    def __init__(self):
        super().__init__();self.set_size_request(22,26);self.connect('draw',self.paint)
    def paint(self,widget,cr):
        cr.translate((self.get_allocated_width()-22)/2,(self.get_allocated_height()-26)/2)
        color=self.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        cr.set_source_rgba(color.red,color.green,color.blue,color.alpha)
        cr.set_line_width(2.5);cr.set_line_cap(1);cr.set_line_join(1)
        cr.move_to(6,3);cr.line_to(6,12);cr.curve_to(6,19,16,19,16,12);cr.line_to(16,3);cr.stroke()
        cr.move_to(11,17);cr.line_to(11,24);cr.stroke()
        cr.set_source_rgba(.2,.91,.74,.7);cr.set_line_width(1)
        for x in (2,20):cr.move_to(x,5);cr.line_to(x,11);cr.stroke()
        return False


class TuningMeter(Gtk.DrawingArea):
    def __init__(self):
        super().__init__();self.pitch=None;self.set_size_request(264,62);self.connect('draw',self.paint)
    def update(self,pitch):self.pitch=pitch;self.queue_draw()
    def paint(self,widget,cr):
        width=self.get_allocated_width();middle=width/2;y=28
        cr.set_line_width(2);cr.set_source_rgb(.24,.34,.38)
        cr.move_to(12,y);cr.line_to(width-12,y);cr.stroke()
        for cents in (-50,-25,0,25,50):
            x=middle+cents/50*(middle-12)
            cr.set_source_rgb(.4,.55,.58);cr.move_to(x,y-6);cr.line_to(x,y+6);cr.stroke()
            cr.select_font_face('Sans',0,0);cr.set_font_size(9)
            text=f'{cents:+d}' if cents else '0';extent=cr.text_extents(text)
            cr.move_to(x-extent[4]/2,54);cr.show_text(text)
        if self.pitch:
            cents=self.pitch['cents'];x=middle+max(-50,min(50,cents))/50*(middle-12)
            color=(.2,.91,.74) if abs(cents)<=5 else (.96,.77,.29)
            alpha=.55 if self.pitch.get('held') else 1.
            for radius,opacity in ((11,.08),(7,.2),(4.5,alpha)):
                cr.set_source_rgba(*color,opacity);cr.arc(x,y,radius,0,2*math.pi);cr.fill()
        return False


class TunerButton(Gtk.ToggleButton):
    def __init__(self,status):
        super().__init__();self.status=status;self.process=None;self.timer=None;self.buffer=b'';self.last_issue=None;self.closing=False
        self.set_size_request(90,STATUS_CONTROL_HEIGHT);self.set_valign(Gtk.Align.FILL)
        self.get_style_context().add_class('tuner-button')
        self.get_accessible().set_name('Tuner · accordatore dell’ingresso PLAY')
        self.set_tooltip_text('Accordatore cromatico · segnale pulito dell’unico ingresso PLAY · riferimento A4 440 Hz')
        face=Gtk.Box(spacing=6);face.set_halign(Gtk.Align.CENTER)
        face.pack_start(TuningFork(),False,False,0);face.pack_start(Gtk.Label(label='Tuner'),False,False,0);self.add(face)
        self.popup=Gtk.Popover.new(self);self.popup.set_position(Gtk.PositionType.TOP)
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=5)
        for side in ('top','bottom','start','end'):getattr(box,'set_margin_'+side)(12)
        self.popup.add(box)
        title=Gtk.Label(label='ACCORDATORE · A4 440 Hz');title.get_style_context().add_class('tuner-caption');box.pack_start(title,False,False,0)
        self.note=Gtk.Label();self.note.set_size_request(264,66);box.pack_start(self.note,False,False,0)
        self.values=Gtk.Label();self.values.set_size_request(-1,22);box.pack_start(self.values,False,False,0)
        self.meter=TuningMeter();box.pack_start(self.meter,False,False,0)
        self.source=Gtk.Label(label='PLAY · —');self.source.set_max_width_chars(30);self.source.set_width_chars(30);self.source.set_ellipsize(Pango.EllipsizeMode.END)
        box.pack_start(self.source,False,False,0)
        self.render(None)
        self.connect('toggled',self.toggle);self.connect('destroy',lambda *_:self.close())
        self.popup.connect('closed',lambda *_:self.close())
    def render(self,pitch):
        if pitch:
            note=GLib.markup_escape_text(pitch['note']);color='#48d8b7' if abs(pitch['cents'])<=5 else '#f0ce76'
            self.note.set_markup(f'<span size="42000" weight="bold" foreground="{color}">{note}<span size="18000">{pitch["octave"]}</span></span>')
            self.values.set_text(f'{pitch["frequency"]:.2f} Hz · {pitch["cents"]:+.2f} cent')
        else:
            self.note.set_markup('<span size="42000" weight="bold">—</span>');self.values.set_text('— Hz · — cent')
        self.meter.update(pitch)
    def toggle(self,*_):
        if self.closing:return
        if not self.get_active():self.close();return
        self.last_issue=None;self.buffer=b'';self.render(None)
        try:
            self.process=subprocess.Popen([sys.executable,str(Path(__file__).with_name('tuner_service.py'))],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            os.set_blocking(self.process.stdout.fileno(),False)
            self.timer=GLib.timeout_add(80,self.poll);self.popup.show_all();self.popup.popup()
        except OSError as exc:self.status.notify('Tuner · '+str(exc));self.close()
    def poll(self):
        if self.process is None:return False
        if self.process.poll() is not None:
            self.status.notify('Tuner · acquisizione audio interrotta');self.close();return False
        try:
            while True:
                part=os.read(self.process.stdout.fileno(),65536)
                if not part:break
                self.buffer+=part
        except BlockingIOError:pass
        rows=self.buffer.split(b'\n');self.buffer=rows.pop()
        if rows:
            try:state=json.loads(rows[-1])
            except (ValueError,UnicodeError):return True
            self.render(state.get('pitch'))
            source='PLAY · '+(state.get('input') or '—');self.source.set_text(source);self.source.set_tooltip_text(source)
            issue=state.get('error') or (None if state.get('selected') else 'Attiva PLAY su un ingresso per accordare')
            if issue and issue!=self.last_issue:self.status.notify('Tuner · '+issue)
            self.last_issue=issue
        return True
    def close(self):
        if self.closing:return
        self.closing=True
        try:
            if self.timer:GLib.source_remove(self.timer);self.timer=None
            if self.process:
                if self.process.poll() is None:
                    self.process.terminate()
                    try:self.process.wait(timeout=1)
                    except subprocess.TimeoutExpired:self.process.kill();self.process.wait()
                self.process.stdout.close();self.process=None
            self.popup.popdown();self.set_active(False)
        finally:self.closing=False
