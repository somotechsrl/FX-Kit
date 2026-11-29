"""Dedicated native drum controls, below the application header."""
from gi.repository import Gtk, Pango
from gi.repository import GLib
import json,socket,time
from pathlib import Path
from synthetic_drums import SyntheticDrums
from looper_sync import LooperSync
from section_style import apply_section_style
from drums_config import RUNTIME, LOOPER_SOCKET, DRUMS_SOCKET
from drum_patterns import FILL_INTERVALS
from stop_fade import MAX_SECONDS
from context_controls import ContextButton,set_action_context
from looper_panel import LooperCycle


class DrumsBar(Gtk.Box):
    def __init__(self,runtime=None,responsive=False,external_status=False):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.set_margin_start(2);self.set_margin_end(2)
        self.set_margin_top(0);self.set_margin_bottom(0)
        self.get_style_context().add_class('sonic-drums')
        apply_section_style()
        self.player = SyntheticDrums()
        self.sync = LooperSync()
        self.runtime=Path(runtime) if runtime is not None else RUNTIME
        self.runtime.mkdir(parents=True,exist_ok=True)
        self.loop_record_tokens=set()
        self.record_token=None;self.closed=False;self.start_generation=0;self.on_settings_changed=None
        self.drums_paused=False;self.master_active=False;self.master_paused=False;self.master_commanded=False
        self.command_path=self.runtime/DRUMS_SOCKET.name
        self.command_path.unlink(missing_ok=True)
        self.commands=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
        self.commands.bind(str(self.command_path));self.commands.setblocking(False)
        self.command_path.chmod(0o600)
        self.command_watch=GLib.io_add_watch(self.commands,GLib.IO_IN,self.receive_command)
        self.restoring = True
        self.controls = {}
        self.fields=[];self.responsive=responsive;self.narrow=None;self.external_status=external_status
        self.grid = Gtk.Grid(column_spacing=8,row_spacing=2)
        self.grid.set_margin_start(4);self.grid.set_margin_end(4)
        self.grid.set_margin_top(2);self.grid.set_margin_bottom(2)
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

        combo('kit',[(key,item['label']) for key,item in self.player.kits.items()],'Kit',18,0)
        self.genre=Gtk.ComboBoxText()
        genres={item['genre']:item['genreLabel'] for item in self.player.patterns.values()}
        for key,label in genres.items():self.genre.append(key,label)
        genre_renderer=self.genre.get_cells()[0]
        genre_renderer.set_property('ellipsize',Pango.EllipsizeMode.END)
        genre_renderer.set_property('max-width-chars',16)
        self.genre.set_active_id(self.player.patterns[self.player.selection['pattern']]['genre'])
        self.genre.connect('changed',self.change_genre)
        field('Genere',self.genre,1,span=2)
        combo('pattern',[(key,self.groove_title(item)) for key,item in self.player.patterns.items()
                         if item['genre']==self.genre.get_active_id()],'Groove',28,3,span=3)
        from status_message import StatusMessage
        self.status=StatusMessage()
        field('Stato',self.status,6,span=2)
        gap=Gtk.Box();gap.set_size_request(-1,2);self.layout_gap=gap
        self.grid.attach(gap,0,2,8,1)

        transport=Gtk.Box(spacing=6)
        self.play_button=ContextButton(label='A · Start')
        self.play_button.set_tooltip_text('Chocolate A · avvia o riprende soltanto la batteria')
        self.play_button.connect('clicked',lambda _:self.drums_transport('start'))
        transport.pack_start(self.play_button,True,True,0)
        self.drum_buttons={'start':self.play_button}
        for action,label in (('stop','B · Stop'),('pause','C · Pause')):
            button=ContextButton(label=label)
            button.connect('clicked',lambda _,a=action:self.drums_transport(a))
            transport.pack_start(button,True,True,0);self.drum_buttons[action]=button
        for action,button in self.drum_buttons.items():button.get_style_context().add_class({'start':'transport-play','pause':'transport-pause','stop':'transport-stop'}[action])
        self.transport=transport
        transport.set_homogeneous(True)
        field('Riproduzione',transport,0,3)
        for column,key,label,low,high in ((1,'tempo','BPM',30,240),(2,'bars','Battute',1,32)):
            spin=Gtk.SpinButton.new_with_range(low,high,1)
            spin.set_value(self.player.selection[key]);spin.set_numeric(True);spin.set_width_chars(len(str(high)))
            spin.connect('value-changed',self.changed)
            self.controls[key]=spin
            field(label,spin,column,3)
        combo('fills',[(value,f'{value} batt.' if value else 'Off') for value in FILL_INTERVALS],'Fill',8,3,3)
        combo('intro',[(0,'Off'),(1,'1 batt.'),(2,'2 batt.')],'Intro',7,4,3)
        self.quantize=Gtk.ToggleButton(label='On' if self.player.quantized else 'Off')
        self.quantize.get_style_context().add_class('standard-toggle')
        self.quantize.set_active(self.player.quantized)
        self.quantize.set_tooltip_text('Imposta SooperLooper sul clock della batteria: Record e chiusura del loop a battuta. Off ripristina i comandi liberi.')
        self.quantize.connect('toggled',self.toggle_quantize)
        field('Sync',self.quantize,5,3)
        self.fade_duration=Gtk.SpinButton.new_with_range(0,MAX_SECONDS,.1)
        self.fade_duration.set_digits(1);self.fade_duration.set_numeric(True);self.fade_duration.set_width_chars(4)
        self.fade_duration.set_value(self.player.stop_fade_seconds)
        self.fade_duration.set_tooltip_text('Sfumatura Stop e Clear del pedale: batteria e looper. 0 = stop immediato.')
        self.fade_duration.connect('value-changed',self.change_fade)
        field('Fade (s)',self.fade_duration,6,3)
        self.volume=Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL,-40,0,1)
        self.volume.set_draw_value(False);self.volume.set_size_request(130,-1)
        self.volume.set_value(self.player.db)
        self.volume.set_tooltip_text('Volume batteria (dB)')
        self.volume.connect('value-changed',self.change_volume)
        field('Volume (dB)',self.volume,7,3)
        caption,volume,*_=self.fields[11]
        self.grid.remove(caption);self.grid.remove(volume)
        self.volume_header=Gtk.Box(spacing=6)
        caption.set_valign(Gtk.Align.CENTER)
        self.volume_header.pack_start(caption,False,False,0)
        self.volume_header.pack_start(volume,False,False,0)
        self.volume_header.set_halign(Gtk.Align.END)
        self.pack_start(self.volume_header,False,False,0)
        self.reorder_child(self.volume_header,0)
        self.cycle=LooperCycle()
        self.cycle.set_valign(Gtk.Align.CENTER)
        self.cycle.get_accessible().set_name('Posizione nel ciclo della batteria')
        self.cycle.set_tooltip_text('Posizione nella frase della batteria')
        self.restoring=False
        if responsive:self.build_responsive_fields(scroll)
        elif self.external_status:
            for widget in self.fields[3][:2]:self.grid.remove(widget)
        self.refresh_sync()

    def build_responsive_fields(self,scroll):
        """Two aligned control rows, with progress and transport at the bottom."""
        from compact_fields import GroupedFields,PanelAside,dock_controls
        self.remove(scroll)
        layout=GroupedFields(((0,1,2),(3,4,5,6,7)),((0,1),(2,),(3,4,5),(6,7)),spacing=8,row_spacing=6)
        layout.set_halign(Gtk.Align.FILL)
        self.field_boxes=[];self.field_flows=[layout]
        captions=Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)
        for index in (0,1,2,5,6,8,7,9):
            caption,control,*_=self.fields[index]
            self.grid.remove(caption);self.grid.remove(control)
            field=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=2)
            field.set_halign(Gtk.Align.START);caption.set_halign(Gtk.Align.START)
            captions.add_widget(caption);field.pack_start(caption,False,False,0)
            field.pack_start(control,False,False,0);layout.add(field);self.field_boxes.append(field)
        caption,transport,*_=self.fields[4];self.grid.remove(caption);self.grid.remove(transport)
        caption,fade,*_=self.fields[10];self.grid.remove(caption);self.grid.remove(fade)
        fade_field=Gtk.Box(spacing=4);caption.set_valign(Gtk.Align.CENTER)
        fade_field.pack_start(caption,False,False,0);fade_field.pack_start(fade,False,False,0)
        commands=Gtk.Box(spacing=8);commands.set_halign(Gtk.Align.END);commands.set_valign(Gtk.Align.CENTER)
        commands.pack_start(fade_field,False,False,0);commands.pack_start(transport,False,False,0)
        self.cycle.set_halign(Gtk.Align.END)
        self.footer=commands
        caption,status,*_=self.fields[3];self.grid.remove(caption);self.grid.remove(status)
        self.grid=layout
        self.progress_body=PanelAside(layout,self.cycle,aside_width=40,min_main_width=0,spacing=12)
        self.pack_start(self.progress_body,True,True,0)
        if not self.external_status:self.pack_start(status,False,False,0)
        dock_controls(self,self.footer)

    def scene_settings(self):
        return dict(self.player.selection,db=self.player.db,quantized=self.player.quantized,stop_fade_seconds=self.player.stop_fade_seconds)

    def restore_scene(self,settings,intro=True):
        selection=self.player.validate(settings)
        if not intro:selection['intro']=0
        self.restoring=True
        try:
            self.genre.set_active_id(self.player.patterns[selection['pattern']]['genre'])
            control=self.controls['pattern'];control.remove_all()
            for key,item in self.player.patterns.items():
                if item['genre']==self.genre.get_active_id():control.append(key,self.groove_title(item))
            for key,widget in self.controls.items():
                if isinstance(widget,Gtk.SpinButton):widget.set_value(selection[key])
                else:widget.set_active_id(str(selection[key]))
            self.player.selection=selection
            self.quantize.set_active(settings['quantized'])
            self.player.quantized=settings['quantized']
            self.player.db=float(settings['db']);self.player.stop_fade_seconds=float(settings['stop_fade_seconds'])
            self.fade_duration.set_value(settings['stop_fade_seconds'])
            self.volume.set_value(settings['db'])
        finally:self.restoring=False
        self.player.save();self.refresh_sync()

    def set_context_active(self,active):
        set_action_context(self.drum_buttons.values(),active)

    def settings_changed(self):
        if not self.restoring and self.on_settings_changed:self.on_settings_changed()

    def change_volume(self,slider):
        if self.restoring:return
        self.player.set_db(slider.get_value());self.settings_changed()

    def change_fade(self, control):
        if self.restoring:return
        self.player.stop_fade_seconds=control.get_value()
        self.player.save();self.settings_changed()

    def refresh_sync(self):
        if self.drums_paused:return
        selection=self.player.current_selection()
        clock=self.sync.clock
        self.sync.update(self.player.quantized or self.master_active,selection['tempo'],
                         self.player.patterns[selection['pattern']]['meter'],self.player)
        if self.sync.clock is not clock:self.cancel_loop_records()

    def toggle_quantize(self, button):
        if self.restoring:return
        self.player.quantized=button.get_active()
        button.set_label('On' if self.player.quantized else 'Off')
        self.player.save();self.settings_changed()
        self.refresh_sync()

    def cancel_loop_records(self):
        tokens,self.loop_record_tokens=self.loop_record_tokens,set()
        for token in tokens:self.send_engine('intro-failed',token)

    def close(self):
        self.cancel_loop_records()
        self.closed=True;self.start_generation+=1
        GLib.source_remove(self.command_watch)
        self.commands.close();self.command_path.unlink(missing_ok=True)
        self.sync.close()
        self.player.stop()

    def send_engine(self,command,token=None):
        payload=json.dumps(dict(action=command,token=token)) if token else command
        try:self.commands.sendto(payload.encode(),str(self.runtime/LOOPER_SOCKET.name))
        except OSError as exc:GLib.idle_add(self.status.notify,f'Looper non disponibile: {exc}')

    def receive_command(self,*_):
        try:data=json.loads(self.commands.recv(2048))
        except (OSError,ValueError):return True
        if not isinstance(data,dict):return True
        action,token=data.get('action'),data.get('token')
        if action in ('drums:start','drums:stop','drums:pause'):
            self.drums_transport(action.partition(':')[2])
        elif action=='drums:toggle':
            self.toggle_drums()
        elif action in ('master:start','master:stop','master:pause','master:toggle'):
            self.master_transport(action.partition(':')[2])
        elif action=='fade-stop' and isinstance(token,dict):
            self.player.fade_stop(token.get('seconds'),token.get('started'))
        elif action=='restart-at-bar':
            if self.record_token:
                self.send_engine('restart-failed',token);self.status.notify('Attendi la fine dell’intro REC.');return True
            self.refresh_sync()
            def ready():self.send_engine('restart-ready',token)
            if not self.sync.at_next_bar(ready):ready()
        elif action=='record-loop' and self.player.quantized:
            if self.record_token:
                self.send_engine('intro-failed',token);return True
            pipeline=self.player.player
            if pipeline is not None and not self.drums_paused and not self.master_paused and not self.player.loading:
                self.loop_record_tokens.add(token)
                def arm():
                    if token in self.loop_record_tokens and self.player.player is pipeline:
                        self.send_engine('intro-ready',token)
                if not self.sync.record_at_next_loop(arm):
                    self.loop_record_tokens.discard(token)
                    self.send_engine('intro-failed',token)
                    self.status.notify('REC annullato: clock Sync non disponibile.')
                return True
            action='record-intro'
        if action=='record-intro' and self.player.quantized:
            if len(self.sync.ports)>1 and self.record_token and self.record_token!=token:
                self.send_engine('intro-failed',token);return True
            self.record_token=token
            self.quantize.set_sensitive(False)
            self.play(record=True)
        elif token in self.loop_record_tokens and action in ('cancel-intro','record-started'):
            self.loop_record_tokens.discard(token)
        elif token==self.record_token and action in ('cancel-intro','record-started'):
            self.record_token=None
            self.quantize.set_sensitive(True);self.play_button.set_sensitive(True)
            self.player.record_intro=False
            if action=='cancel-intro':
                self.start_generation+=1;self.player.stop();self.sync.cancel_hold();self.refresh_sync()
        return True

    def transport_state(self,loops):
        """Master position comes from audio telemetry, never a GUI timer."""
        from multi_loop import master_state
        position,duration=self.player.progress()
        fallback=dict(state=14 if self.master_paused else 4,loop_pos=position,loop_seconds=duration) if self.player.player is not None else None
        return master_state(loops,fallback)

    def toggle_drums(self,*_):
        self.send_engine('select:drums')
        if self.player.player is not None or self.player.loading or self.sync.preparing:self.stop()
        else:self.play(local=True)

    def drums_transport(self,action):
        if action in ('pause','stop'):self.cancel_loop_records()
        from gi.repository import Gst
        self.send_engine('select:drums')
        if action=='stop':self.stop();return
        if self.player.loading or self.sync.preparing:
            if action=='pause':self.stop()
            return
        if self.player.player is None:
            if action=='start':self.play(local=True)
            return
        if action=='start' and not self.drums_paused:return
        self.drums_paused=not self.drums_paused if action=='pause' else False
        if self.drums_paused:
            if self.sync.clock is not None:self.sync.clock.stop();self.sync.clock=None
            self.player.player.set_state(Gst.State.PAUSED)
        else:
            self.player.clock_resuming=True
            self.player.player.set_state(Gst.State.PLAYING)
            self.sync.key=None;self.refresh_sync()
        self.status.set_text('')

    def master_transport(self,action,fade=None):
        self.cancel_loop_records()
        from gi.repository import Gst
        if action=='start' and self.master_paused:
            self.master_transport('pause');return
        if action=='toggle':
            running=self.player.player is not None or self.player.loading or self.sync.preparing or self.master_paused
            if not self.master_commanded:
                running=running or any(self.sync.read_loop(path).get('state') in (2,3,4,5) for path in self.sync.status_paths)
            self.master_transport('stop' if running else 'start');return
        if action=='pause':
            self.drums_paused=False
            # Pausing during preparation cancels that start before it can fire.
            if self.player.loading or self.sync.preparing:
                self.master_transport('stop');return
            if self.master_paused:
                self.master_paused=False;self.sync.master_paused=False
                self.player.clock_resuming=True
                if self.player.player is not None:self.player.player.set_state(Gst.State.PLAYING)
                self.send_engine('master-resume');self.sync.key=None;self.refresh_sync()
                if self.sync.held:self.sync.at_next_bar(self.sync.commit_start)
                self.status.set_text('')
            else:
                self.master_paused=True;self.sync.master_paused=True
                if self.sync.clock is not None:self.sync.clock.stop();self.sync.clock=None
                if self.player.player is not None:self.player.player.set_state(Gst.State.PAUSED)
                self.send_engine('master-pause')
                self.status.set_text('')
            return
        was_paused=self.master_paused or self.drums_paused
        self.start_generation+=1;self.master_commanded=True
        self.master_paused=False;self.drums_paused=False;self.sync.master_paused=False
        self.player.clock_resuming=False
        if self.sync.clock is not None:self.sync.clock.stop();self.sync.clock=None
        self.sync.key=None
        self.sync.held.clear();self.sync.preparing=False
        if self.record_token:self.send_engine('intro-failed',self.record_token)
        self.record_token=None;self.quantize.set_sensitive(True)
        self.master_active=action=='start'
        if action=='start':
            self.send_engine('master-hold');self.player.stop();self.play(master=True)
        else:
            started=time.monotonic();seconds=self.player.stop_fade_seconds if fade is None else fade
            self.send_engine(json.dumps(dict(action='master-stop',seconds=seconds,started=started)))
            if was_paused:self.player.stop()
            else:self.player.fade_stop(seconds,started)
            self.play_button.set_sensitive(True);self.refresh_sync()
            self.status.set_text('Sfumatura…' if seconds else '')

    def change_genre(self, *_):
        if self.restoring:return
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
        self.player.save();self.settings_changed()
        self.refresh_sync()
        self.status.notify('Impostazioni batteria salvate · premi A Start')

    def play(self, *_, record=False, restart_token=None, master=False, local=False):
        self.cancel_loop_records()
        self.drums_paused=False
        self.start_generation+=1;generation=self.start_generation
        realign=not local and (master or len(self.sync.ports)>1 and self.player.quantized)
        if realign:
            self.sync.hold_playback(include_paused=True) if master else self.sync.hold_playback()
            self.player.stop()
        self.play_button.set_sensitive(False)
        self.status.set_text('')
        def complete(error):
            if self.closed or generation!=self.start_generation:return
            self.sync.preparing=False
            if error:self.sync.cancel_hold()
            self.play_button.set_sensitive(not record or bool(error))
            if error:self.status.notify(error)
            else:self.status.set_text('')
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
        self.cancel_loop_records()
        if self.record_token:
            self.send_engine('intro-failed',self.record_token);return
        self.start_generation+=1;self.sync.cancel_hold()
        if self.drums_paused and self.player.player is not None:
            from gi.repository import Gst
            self.player.player.set_state(Gst.State.PLAYING)
        self.drums_paused=False
        self.player.fade_stop()
        self.play_button.set_sensitive(True)
        self.update_progress()

    def update_progress(self,loops=None):
        self.refresh_sync()
        if loops is not None:self.progress_loops=loops
        position,duration = self.player.progress()
        intro = self.player.intro_progress()
        from transport_clock import beat_clock
        selection=self.player.current_selection()
        tempo=selection['tempo'];meter=self.player.patterns[selection['pattern']]['meter']
        running=not (self.drums_paused or self.master_paused)
        if intro:
            clock=beat_clock(max(0,intro[0]-1)*60/tempo,intro[1]*60/tempo,tempo,meter,running and intro[0]>0)
        elif duration:
            clock=beat_clock(position,duration,tempo,meter,running,bars=selection['bars'])
        else:
            from multi_loop import master_state
            state=master_state([loop for loop in getattr(self,'progress_loops',[]) if loop.get('ready')])
            clock=beat_clock(state.get('loop_pos',0),state.get('loop_seconds',0),tempo,meter,
                             running and state.get('state')==4)
        activity='error' if self.sync.error or self.player.error else 'starting' if self.player.loading else 'paused' if self.player.player is not None and not running else 'playing' if self.player.player is not None else 'stopped'
        self.status.update_transport(clock,activity)
        cycle=(min(1.,max(0.,position/duration)) if duration>0 else 0.,
               14 if self.drums_paused or self.master_paused else 4,
               duration>0,duration)
        routings=getattr(self.status,'routings',None)
        if routings is not None:
            routings.map.update_cycles(getattr(self,'progress_loops',()),cycle)
        self.cycle.update(*cycle)
        if self.sync.error:
            self.status.set_text(self.sync.error)
            self.status.set_tooltip_text(self.sync.error)
        elif self.player.error:
            self.status.set_text(self.player.error)
            self.status.set_tooltip_text(self.player.error)
        elif self.player._stop_fade is not None:
            self.status.set_text('Sfumatura…')
        else:
            # Routine transport state lives in the drum badge and beat meter.
            # Keep the shared message viewport available for notices/errors.
            self.status.set_text('')
