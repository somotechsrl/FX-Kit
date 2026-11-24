"""Compact live fader legend embedded in TlZoom."""
import json
import os
from pathlib import Path
import subprocess
import sys
from gi.repository import Gtk, GLib, Pango, Gdk
from audio_inputs_panel import InputSoloControls
from context_controls import ContextButton,ContextToggleButton,set_action_context



def meter_fraction(db):
    return 0.0 if db is None else max(0.0, min(1.0, (db + 60) / 66))


def db_text(db):
    return '—' if db is None else '−∞ dB' if db < -120 else f'{db:.1f} dB'


def place_unity_mark(overlay, child, allocation, mark):
    if child is not mark:
        return False
    width = overlay.get_allocated_width()
    height = overlay.get_allocated_height()
    if overlay.get_child().get_orientation()==Gtk.Orientation.VERTICAL:
        allocation.x=0;allocation.y=max(0,round((height-2)*(1-meter_fraction(0))))
        allocation.width=min(10,max(1,width));allocation.height=min(2,max(1,height))
    else:
        allocation.x=max(0,round((width-2)*meter_fraction(0)));allocation.y=max(0,height-10)
        allocation.width=min(2,max(1,width));allocation.height=min(10,max(1,height))
    return True


class MeterGraduation(Gtk.DrawingArea):
    def __init__(self):
        super().__init__();self.set_size_request(16,80);self.connect('draw',self.draw_scale)
    def draw_scale(self,widget,context):
        height=self.get_allocated_height();context.set_source_rgb(.8,.86,.9);context.select_font_face('Sans');context.set_font_size(8)
        for db in (0,-12,-24,-36,-48,-60):
            y=(height-1)*(1-meter_fraction(db));context.move_to(0,y);context.line_to(3,y);context.stroke()
            context.move_to(4,min(height-1,max(7,y+3)));context.show_text(str(db))
        return False


class MidimixPanel(Gtk.Box):
    def __init__(self,responsive=False,status_message=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.set_margin_start(6); self.set_margin_end(6)
        self.set_margin_top(1); self.set_margin_bottom(1)
        self.get_style_context().add_class('sonic-mixer')
        self.state={};self.status_message=status_message;self.bank_buttons=[];self.syncing_mutes=False
        self.status = Gtk.Label(label='Banco 1 · Tracce 1–8', xalign=0)
        self.status.set_ellipsize(Pango.EllipsizeMode.END)
        self.status.set_tooltip_text('Collegamento automatico ad Ardour. Bank Left/Right sul MIDImix aggiornano le otto corrispondenze.\nLe altre assegnazioni MIDI passano inalterate ad Ardour. Il collegamento originale viene ripristinato quando chiudi TlZoom.\nSe Ardour era già aperto alla prima installazione, la configurazione si applica automaticamente dopo la sua chiusura, senza riavviarlo durante il lavoro.')
        heading = Gtk.Box(spacing=4)
        heading.get_style_context().add_class("midimix-heading")
        heading.pack_start(self.status, True, True, 0)
        for title, delta in (('‹', -1), ('›', 1)):
            button = ContextButton(label=title); button.set_relief(Gtk.ReliefStyle.NONE)
            button.set_tooltip_text('Banco precedente' if delta < 0 else 'Banco successivo')
            button.connect('clicked', lambda _, step=delta: self.change_bank(step))
            heading.pack_start(button, False, False, 0);self.bank_buttons.append(button)
        info=Gtk.Button(label='i');info.get_accessible().set_name('Dettagli mixer e scala dB');info.connect('clicked',self.details);heading.pack_end(info,False,False,0)
        self.pack_start(heading, False, False, 0)
        row=Gtk.FlowBox();row.set_selection_mode(Gtk.SelectionMode.NONE);row.set_homogeneous(True)
        row.set_min_children_per_line(1);row.set_max_children_per_line(4);row.set_column_spacing(8);row.set_row_spacing(8)
        row.connect('size-allocate',self.fit_tracks);self.track_columns=None
        self.track_row=row
        self.labels = []; self.boxes = []; self.volumes = []; self.vus = []; self.mutes = []; self.solos = []
        style = Gtk.CssProvider()
        style.load_from_data(b"""
        .sonic-mixer .midimix-heading {font-size:11px;}
        .sonic-mixer .midimix-heading button {min-height:16px; min-width:20px; padding:0 4px;}
        .tsma-mute {background:#343a40;}
        .tsma-mute:checked {background:#b33939; color:#fff; font-weight:bold;}
        .tsma-track-name {font-size:10px;}
        .tonelib-solo:checked {background:#bd8d19; color:#fff; font-weight:bold;}
        .tsma-meter {font-size:10px; color:#fff; text-shadow:0 1px #111;}
        .tsma-meter trough {min-width:0; min-height:10px; background:#20272b; border:0; border-radius:2px;}
        .tsma-meter progress {min-height:10px; border:0; border-radius:2px;}
        .tsma-volume progress {background:#326b98;}
        .tsma-volume.unity progress {background:#428fa1;}
        .tsma-unity-mark {background:#f4ead2; min-width:2px;}
        .sonic-mixer .tsma-meter.vertical trough {min-width:7px;min-height:80px;}
        .sonic-mixer .tsma-meter.vertical progress {min-width:7px;min-height:0;}
        .sonic-mixer .strip-caption {font-size:9px;}
        .sonic-mixer flowboxchild {padding:0;}
        .sonic-mixer .tsma-track-name {font-size:10px;}
        .sonic-mixer .tsma-track-name {font-weight:bold;}
        .sonic-mixer .tsma-meter trough, .sonic-mixer .tsma-meter progress {min-height:8px;}
        .tsma-vu progress {background:linear-gradient(to top,#207943,#43b964);}
        .tsma-vu.warn progress {background:#c29528;}
        .tsma-vu.clip progress {background:#d64a43;}
        """)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        for number in range(1,9):
            box=Gtk.Frame();label=Gtk.Label(label=f'{number} · —',xalign=0)
            label.set_ellipsize(Pango.EllipsizeMode.END);label.set_max_width_chars(22)
            label.get_style_context().add_class('tsma-track-name');label.set_selectable(True)
            content=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=3);content.set_border_width(4)
            content.pack_start(label,False,False,0)
            buttons=Gtk.Box(spacing=4);content.pack_start(buttons,False,False,0)
            mute=ContextToggleButton(label='MUTE');mute.get_style_context().add_class('standard-toggle');mute.get_style_context().add_class('tsma-mute')
            mute.connect('toggled',self.change_mute,number-1);buttons.pack_start(mute,False,False,0);self.mutes.append(mute)
            solo=ContextToggleButton(label='SOLO');solo.set_focus_on_click(False);solo.set_halign(Gtk.Align.START)
            solo.get_style_context().add_class('tonelib-solo');solo.get_style_context().add_class('standard-toggle');buttons.pack_start(solo,False,False,0);self.solos.append(solo)
            for kind,collection in (('volume',self.volumes),('vu',self.vus)):
                bar=Gtk.ProgressBar(show_text=False);bar.set_size_request(90,8)
                bar.get_style_context().add_class('tsma-meter');bar.get_style_context().add_class('tsma-'+kind)
                bar.get_accessible().set_name('Volume' if kind=='volume' else 'Livello VU')
                if kind=='volume':
                    overlay=Gtk.Overlay();overlay.add(bar)
                    mark=Gtk.Separator(orientation=Gtk.Orientation.VERTICAL);mark.get_style_context().add_class('tsma-unity-mark')
                    mark.set_size_request(2,8);overlay.add_overlay(mark);overlay.set_overlay_pass_through(mark,True)
                    overlay.connect('get-child-position',place_unity_mark,mark);content.pack_start(overlay,False,False,0)
                else:content.pack_start(bar,False,False,0)
                collection.append(bar)
            box.add(content);row.add(box);self.labels.append(label);self.boxes.append(box)
        self.pack_start(row,False,False,0)
        self.input_solo=InputSoloControls(self.solos)
        self.buffer = b''; self.closed = False
        self.worker = subprocess.Popen([sys.executable, str(Path(__file__).with_name('midimix.py'))],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        os.set_blocking(self.worker.stdout.fileno(), False)
        self.timer = GLib.timeout_add(40, self.poll)

    def set_context_active(self,active):
        set_action_context([*self.solos,*self.mutes,*self.bank_buttons],active)

    def fit_tracks(self,widget,allocation):
        if not self.boxes:return
        width=max(box.get_preferred_width()[0] for box in self.boxes)
        columns=next((count for count in (4,2) if count*width+(count-1)*8<=allocation.width),1)
        if columns!=self.track_columns:
            self.track_columns=columns
            self.track_row.set_min_children_per_line(columns)
            self.track_row.set_max_children_per_line(columns)

    def details(self,button):
        state=self.state;lines=[state.get('status','MIDImix'), 'Scala: −60…+6 dB · tacca a 0 dB']
        for index,name in enumerate(state.get('names',[])):
            gain=state.get('gains',[]);meter=state.get('meters',[]);mutes=state.get('mutes',[])
            lines.append(f'{index+1} · {name} · Vol {db_text(gain[index] if index<len(gain) else None)} · VU {db_text(meter[index] if index<len(meter) else None)}'+(' · Mute' if index<len(mutes) and mutes[index] else ''))
        popover=Gtk.Popover.new(button);text=Gtk.Label(label='\n'.join(lines),xalign=0)
        text.set_selectable(True);text.set_line_wrap(True);text.set_max_width_chars(50)
        for side in ('top','bottom','start','end'):getattr(text,'set_margin_'+side)(8)
        popover.add(text);popover.show_all();popover.popup()

    def change_mute(self,button,index):
        if self.syncing_mutes or self.closed or not self.state.get('active'):
            return
        names=self.state.get('names',[])
        if index>=len(names) or names[index]=='—':return
        command={'strip':(self.state.get('bank',1)-1)*8+index+1,
                 'name':names[index],'mute':button.get_active()}
        try:
            self.worker.stdin.write((json.dumps(command)+'\n').encode());self.worker.stdin.flush()
        except (BrokenPipeError,OSError):
            if self.status_message:self.status_message.notify('Mixer non collegato')

    def change_bank(self, delta):
        if self.closed:
            return
        try:
            self.worker.stdin.write((json.dumps({'bank_delta': delta})+'\n').encode())
            self.worker.stdin.flush()
        except (BrokenPipeError, OSError):
            pass

    def update(self, state):
        previous=self.state;self.state=state
        bank=state.get('bank',1);first=(bank-1)*8+1
        self.status.set_text(f'Banco {bank} · Tracce {first}–{first+7}')
        if self.status_message and previous.get('active')!=state.get('active'):
            self.status_message.notify('MIDImix collegato' if state.get('active') else state['status'])
        names = state.get('names', [])
        self.input_solo.set_names(names)
        self.syncing_mutes=True
        try:
            for i,button in enumerate(self.mutes):
                values=state.get('mutes',[]);value=values[i] if i<len(values) else None
                name=names[i] if i<len(names) else '—'
                button.set_sensitive(bool(state.get('active')) and value is not None and name!='—')
                button.set_active(bool(value))
                button.set_tooltip_text('Silenzia la traccia · '+name)
        finally:self.syncing_mutes=False
        for i, label in enumerate(self.labels):
            name = names[i] if i < len(names) else '—'
            text = name
            if i == state.get('fader'):
                label.set_markup('<b>'+GLib.markup_escape_text(text)+'</b>')
            else:
                label.set_text(text)
            label.set_tooltip_text(f'Fader MIDImix {i+1} → {name}');label.get_accessible().set_name(f'Traccia {i+1}: {name}')
            for key, bar, prefix in (('gains', self.volumes[i], 'Vol'), ('meters', self.vus[i], 'VU')):
                values = state.get(key, [])
                db = values[i] if i < len(values) else None
                if name == '—': db = None
                bar.set_fraction(meter_fraction(db))
                bar.set_text(prefix+' '+db_text(db))
                bar.set_tooltip_text(('Volume del fader' if key == 'gains' else 'Picco audio letto da Ardour')+' · '+name+' · '+db_text(db))
                if key == 'gains':
                    context = bar.get_style_context()
                    if db is not None and abs(db) < .05: context.add_class('unity')
                    else: context.remove_class('unity')
                if key == 'meters':
                    context = bar.get_style_context()
                    for css, active in (('warn', db is not None and -6 <= db < 0), ('clip', db is not None and db >= 0)):
                        if active: context.add_class(css)
                        else: context.remove_class(css)

    def poll(self):
        if self.closed:
            return False
        try:
            while True:
                data = os.read(self.worker.stdout.fileno(), 65536)
                if not data:
                    self.update({'status':'Ardour Midimix · ponte fermo; riapri TlZoom per riconnettere','names':['—']*8})
                    return False
                self.buffer += data
                while b'\n' in self.buffer:
                    line, self.buffer = self.buffer.split(b'\n', 1)
                    self.update(json.loads(line))
        except BlockingIOError:
            pass
        return True

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.input_solo.close()
        GLib.source_remove(self.timer)
        # EOF releases the routing lease. Also works if the host process dies.
        self.worker.stdin.close()
        try:
            self.worker.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.worker.terminate()
        self.worker.stdout.close()
