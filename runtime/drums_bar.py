"""Dedicated native drum controls, below the application header."""
from gi.repository import Gtk, Pango, GdkPixbuf
from gi.repository import GLib
import json,os,socket,time
from pathlib import Path
from synthetic_drums import ASSETS, SyntheticDrums
from looper_sync import LooperSync
from section_style import apply_section_style
from drums_config import RUNTIME, LOOPER_SOCKET, DRUMS_SOCKET
from app_resources import app_icon, APPS, application_id
from drum_patterns import FILL_INTERVALS
from stop_fade import MAX_SECONDS


class DrumsBar(Gtk.Box):
    def __init__(self,runtime=None,responsive=False):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.set_margin_start(2);self.set_margin_end(2)
        self.set_margin_top(0);self.set_margin_bottom(0)
        self.get_style_context().add_class('sonic-drums')
        apply_section_style()
        self.player = SyntheticDrums()
        self.sync = LooperSync()
        self.runtime=Path(runtime) if runtime is not None else RUNTIME
        self.runtime.mkdir(parents=True,exist_ok=True)
        self.record_token=None;self.closed=False;self.start_generation=0
        self.command_path=self.runtime/DRUMS_SOCKET.name
        self.command_path.unlink(missing_ok=True)
        self.commands=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
        self.commands.bind(str(self.command_path));self.commands.setblocking(False)
        self.command_path.chmod(0o600)
        self.command_watch=GLib.io_add_watch(self.commands,GLib.IO_IN,self.receive_command)
        self.restoring = True
        self.controls = {}
        self.fields=[];self.responsive=responsive;self.narrow=None
        self.grid = Gtk.Grid(column_spacing=8,row_spacing=2)
        self.grid.set_margin_start(4);self.grid.set_margin_end(4)
        self.grid.set_margin_top(2);self.grid.set_margin_bottom(2)
        if app_icon().is_file():
            self.drums_icon=Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(
                str(app_icon()),44,40,True))
            self.drums_icon.set_halign(Gtk.Align.END);self.drums_icon.set_valign(Gtk.Align.START)
            self.drums_icon.set_tooltip_text(APPS[application_id()]['name'])
            self.drums_icon.get_accessible().set_name(APPS[application_id()]['name'])
            self.grid.attach(self.drums_icon,8,0,1,2)
        scroll=Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC,Gtk.PolicyType.NEVER)
        scroll.set_propagate_natural_height(True)
        scroll.add(self.grid)
        self.pack_start(scroll,False,False,0)
        self.control_heights=Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)

        def field(label,widget,column,row=0,span=1,expand=False):
            caption=Gtk.Label(label=label,xalign=0)
            caption.get_style_context().add_class('sonic-field-label')
            self.grid.attach(caption,column,row,span,1)
            self.fields.append((caption,widget,column,row,span))
            widget.set_valign(Gtk.Align.CENTER)
            widget.set_hexpand(expand)
            if not isinstance(widget,Gtk.ScrolledWindow):self.control_heights.add_widget(widget)
            self.grid.attach(widget,column,row+1,span,1)

        def combo(key,entries,label,width,column,row=0,span=1):
            control=Gtk.ComboBoxText()
            for value,text in entries:control.append(str(value),text)
            renderer=control.get_cells()[0]
            renderer.set_property('ellipsize',Pango.EllipsizeMode.END)
            renderer.set_property('max-width-chars',width)
            if key=='pattern' and not responsive:
                renderer.set_property('ellipsize',Pango.EllipsizeMode.NONE)
                renderer.set_property('max-width-chars',-1)
                control.set_popup_fixed_width(False)
            control.set_active_id(str(self.player.selection[key]))
            control.set_tooltip_text(control.get_active_text())
            control.connect('changed',lambda widget:widget.set_tooltip_text(widget.get_active_text()))
            control.connect('changed',self.changed)
            self.controls[key]=control
            field(label,control,column,row,span)

        combo('kit',[(key,item['label']) for key,item in self.player.kits.items()],'Batteria',18,0)
        self.genre=Gtk.ComboBoxText()
        genres={item['genre']:item['genreLabel'] for item in self.player.patterns.values()}
        for key,label in genres.items():self.genre.append(key,label)
        self.genre.set_active_id(self.player.patterns[self.player.selection['pattern']]['genre'])
        self.genre.connect('changed',self.change_genre)
        field('Genere',self.genre,1,span=2)
        combo('pattern',[(key,self.groove_title(item)) for key,item in self.player.patterns.items()
                         if item['genre']==self.genre.get_active_id()],'Groove',28,3,span=3)
        from status_message import StatusMessage
        self.status=StatusMessage(f'Pronta · {len(self.player.patterns)} groove · {len(self.player.kits)} kit')
        field('Stato',self.status,6,span=2)
        gap=Gtk.Box();gap.set_size_request(-1,2);self.layout_gap=gap
        self.grid.attach(gap,0,2,8,1)

        transport=Gtk.Box(spacing=6)
        self.record_button=Gtk.Button(label='● REC')
        self.record_button.set_tooltip_text('REC del looper: con quantizzazione On avvia intro e registrazione in sync; una seconda pressione chiude il loop.')
        self.record_button.connect('clicked',lambda *_:self.send_engine('record'))
        transport.pack_start(self.record_button,True,True,0)
        self.play_button=Gtk.Button(label='▶ Avvia')
        self.play_button.connect('clicked',self.play)
        transport.pack_start(self.play_button,True,True,0)
        self.stop_button=Gtk.Button(label='■ Stop')
        self.stop_button.connect('clicked',self.stop)
        transport.pack_start(self.stop_button,True,True,0)
        field('Riproduzione',transport,0,3)
        for column,key,label,low,high in ((1,'tempo','BPM',30,240),(2,'bars','Battute',1,32)):
            spin=Gtk.SpinButton.new_with_range(low,high,1)
            spin.set_value(self.player.selection[key]);spin.set_numeric(True)
            spin.connect('value-changed',self.changed)
            self.controls[key]=spin
            field(label,spin,column,3)
        combo('fills',[(value,f'{value} batt.' if value else 'Off') for value in FILL_INTERVALS],'Fill',8,3,3)
        combo('intro',[(0,'Off'),(1,'1 batt.'),(2,'2 batt.')],'Intro',7,4,3)
        self.quantize=Gtk.ToggleButton(label='On' if self.player.quantized else 'Off')
        self.quantize.set_active(self.player.quantized)
        self.quantize.set_tooltip_text('Imposta SooperLooper sul clock della batteria: Record e chiusura del loop a battuta. Off ripristina i comandi liberi.')
        self.quantize.connect('toggled',self.toggle_quantize)
        field('Quantizzazione',self.quantize,5,3)
        self.fade_duration=Gtk.SpinButton.new_with_range(0,MAX_SECONDS,.1)
        self.fade_duration.set_digits(1);self.fade_duration.set_numeric(True)
        self.fade_duration.set_value(self.player.stop_fade_seconds)
        self.fade_duration.set_tooltip_text('Sfumatura Stop e Clear del pedale: batteria e looper. 0 = stop immediato.')
        self.fade_duration.connect('value-changed',self.change_fade)
        field('Fade Stop/Clear (s)',self.fade_duration,6,3)
        self.volume=Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL,-40,0,1)
        self.volume.set_draw_value(False);self.volume.set_size_request(130,-1)
        self.volume.set_value(self.player.db)
        self.volume.set_tooltip_text('Volume batteria (dB)')
        self.volume.connect('value-changed',lambda slider:self.player.set_db(slider.get_value()))
        field('Volume (dB)',self.volume,7,3)
        timeline=Gtk.Box(spacing=8)
        self.progress=Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL,0,1,.1)
        self.progress.set_draw_value(False);self.progress.set_sensitive(False)
        self.progress.set_size_request(120,-1)
        self.progress.connect('change-value',self.seek)
        self.progress.set_tooltip_text('Posizione nella frase ripetuta')
        timeline.pack_start(self.progress,True,True,0)
        self.time=Gtk.Label(label='0:00 / 0:00')
        timeline.pack_start(self.time,False,False,0)
        field('Avanzamento',timeline,8,3,expand=True)
        self.restoring=False
        if responsive:self.build_responsive_fields(scroll)
        self.refresh_sync()

    def build_responsive_fields(self,scroll):
        """Wrap complete shared fields according to their theme's real widths."""
        self.remove(scroll)
        layout=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=2)
        self.field_boxes=[];self.field_flows=[]
        captions=Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)
        # Keep library choices together and transport settings together.
        for entries in (self.fields[:4],self.fields[4:]):
            flow=Gtk.FlowBox();flow.set_selection_mode(Gtk.SelectionMode.NONE)
            flow.set_min_children_per_line(1);flow.set_max_children_per_line(9)
            flow.set_column_spacing(4);flow.set_row_spacing(2)
            flow.set_homogeneous(False);layout.pack_start(flow,False,False,0)
            self.field_flows.append(flow)
            for caption,control,_,_,_ in entries:
                self.grid.remove(caption);self.grid.remove(control)
                field=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=2)
                caption.set_halign(Gtk.Align.START);captions.add_widget(caption)
                if not isinstance(control,Gtk.ScrolledWindow):self.control_heights.add_widget(control)
                field.pack_start(caption,False,False,0);field.pack_start(control,False,False,0)
                flow.add(field);self.field_boxes.append(field)
        self.grid=layout
        self.pack_start(layout,False,False,0)

    def change_fade(self, control):
        self.player.stop_fade_seconds=control.get_value()
        self.player.save()

    def refresh_sync(self):
        selection=self.player.playing_selection if self.player.player is not None else self.player.selection
        self.sync.update(self.player.quantized,selection['tempo'],
                         self.player.patterns[selection['pattern']]['meter'],self.player)

    def toggle_quantize(self, button):
        self.player.quantized=button.get_active()
        button.set_label('On' if self.player.quantized else 'Off')
        self.player.save()
        self.refresh_sync()

    def close(self):
        self.closed=True;self.start_generation+=1
        GLib.source_remove(self.command_watch)
        self.commands.close();self.command_path.unlink(missing_ok=True)
        self.sync.close()
        self.player.stop()

    def send_engine(self,command,token=None):
        payload=json.dumps(dict(action=command,token=token)) if token else command
        try:self.commands.sendto(payload.encode(),str(self.runtime/LOOPER_SOCKET.name))
        except OSError as exc:GLib.idle_add(self.status.set_text,f'Looper non disponibile: {exc}')

    def receive_command(self,*_):
        try:data=json.loads(self.commands.recv(2048))
        except (OSError,ValueError):return True
        if not isinstance(data,dict):return True
        action,token=data.get('action'),data.get('token')
        if action=='fade-stop' and isinstance(token,dict):
            self.player.fade_stop(token.get('seconds'),token.get('started'))
        elif action=='restart-at-bar':
            if self.record_token:
                self.send_engine('restart-failed',token);self.status.set_text('Attendi la fine dell’intro REC.');return True
            self.refresh_sync()
            def ready():self.send_engine('restart-ready',token)
            if len(self.sync.ports)>1 or not self.sync.at_next_bar(ready):
                self.play(restart_token=token)
        elif action=='record-intro' and self.player.quantized:
            if len(self.sync.ports)>1 and self.record_token and self.record_token!=token:
                self.send_engine('intro-failed',token);return True
            self.record_token=token
            self.quantize.set_sensitive(False)
            self.record_button.set_label('Annulla REC')
            self.play(record=True)
        elif token==self.record_token and action in ('cancel-intro','record-started'):
            self.record_token=None
            self.quantize.set_sensitive(True);self.play_button.set_sensitive(True)
            self.record_button.set_label('● REC')
            self.player.record_intro=False
            if action=='cancel-intro':
                self.start_generation+=1;self.player.stop();self.sync.cancel_hold();self.refresh_sync()
        return True

    def change_genre(self, *_):
        self.restoring = True
        control = self.controls['pattern']
        control.remove_all()
        for key,item in self.player.patterns.items():
            if item['genre']==self.genre.get_active_id():control.append(key,self.groove_title(item))
        control.set_active(0)
        self.restoring = False
        self.changed(control)

    @staticmethod
    def groove_title(item):
        return item['title'].removeprefix(item['genreLabel']+' · ')

    def changed(self, control):
        if self.restoring:return
        draft = {key:widget.get_value_as_int() if isinstance(widget,Gtk.SpinButton)
                 else widget.get_active_id() for key,widget in self.controls.items()}
        if control is self.controls['pattern']:
            self.restoring = True
            self.controls['tempo'].set_value(self.player.patterns[draft['pattern']]['tempo'])
            draft['tempo'] = self.controls['tempo'].get_value_as_int()
            self.restoring = False
        self.player.selection = self.player.validate(draft)
        self.player.save()
        self.refresh_sync()
        self.status.set_text('Impostazioni salvate · premi Avvia')

    def play(self, *_, record=False, restart_token=None):
        self.start_generation+=1;generation=self.start_generation
        realign=len(self.sync.ports)>1 and self.player.quantized
        if realign:
            self.sync.hold_playback();self.player.stop()
        self.play_button.set_sensitive(False)
        self.status.set_text('Preparazione batteria…')
        def complete(error):
            if self.closed or generation!=self.start_generation:return
            self.sync.preparing=False
            if error:self.sync.cancel_hold()
            self.play_button.set_sensitive(not record or bool(error))
            self.status.set_text(error or 'In riproduzione')
            self.status.set_tooltip_text(error or self.player.patterns[self.player.playing_selection['pattern']]['title'])
            if record and self.record_token:
                token=self.record_token
                self.player.record_arm=lambda:self.send_engine('intro-ready',token)
                if error:self.send_engine('intro-failed',token)
            self.refresh_sync()
            if realign and not error:self.sync.at_next_bar(self.sync.commit_start)
            if restart_token:
                ready=lambda:self.send_engine('restart-ready',restart_token)
                if error or not self.sync.at_next_bar(ready):self.send_engine('restart-failed',restart_token)
            if record and not error and self.record_token and not self.player.playing_selection['intro']:
                self.player.record_arm()
        deadline=time.monotonic()+2
        def start():
            if self.closed or generation!=self.start_generation:return False
            if realign and not self.sync.playback_held():
                if time.monotonic()<deadline:return True
                complete('Avvio annullato: i loop non hanno confermato la pausa.');return False
            self.player.play(self.player.selection,complete,record=record,realign=realign)
            return False
        if start():GLib.timeout_add(10,start)

    def stop(self, *_):
        if self.record_token:
            self.send_engine('intro-failed',self.record_token);return
        self.start_generation+=1;self.sync.cancel_hold()
        self.player.fade_stop()
        self.play_button.set_sensitive(True)
        self.status.set_text('Batteria ferma')
        self.update_progress()

    def seek(self, slider, scroll, value):
        if self.player.seek(value):slider.set_value(value)
        return True

    def update_progress(self):
        self.refresh_sync()
        position,duration = self.player.progress()
        intro = self.player.intro_progress()
        self.progress.set_range(0,max(1,duration))
        self.progress.set_sensitive(duration>0 and intro is None)
        self.progress.set_value(position)
        def stamp(value):
            minutes,seconds = divmod(int(value),60)
            return f'{minutes}:{seconds:02d}'
        self.time.set_text(f'{stamp(position)} / {stamp(duration)}')
        if self.sync.error:
            self.status.set_text(self.sync.error)
            self.status.set_tooltip_text(self.sync.error)
        elif self.player.error:
            self.status.set_text(self.player.error)
            self.status.set_tooltip_text(self.player.error)
        elif intro:
            self.status.set_text(f'Intro · {intro[0]} / {intro[1]}' if intro[0] else ('Preparazione REC…' if self.player.record_intro else 'Preparazione batteria…'))
        elif self.player._stop_fade is not None:
            self.status.set_text('Sfumatura…')
        elif not duration and not self.player.loading:
            self.status.set_text('Batteria ferma')
        elif duration:
            playing = self.player.playing_selection
            pattern = self.player.patterns[playing['pattern']]
            beat = int(position*playing['tempo']/60)
            self.status.set_text(f'{pattern["meter"]}/4 · Battuta {beat//pattern["meter"]+1}/{playing["bars"]} · Beat {beat%pattern["meter"]+1}')
