"""Drum transport, MIDI clock and looper coordination."""
import json
import socket
import time
from pathlib import Path

from gi.repository import GLib

from drums_config import RUNTIME, LOOPER_SOCKET, DRUMS_SOCKET
from looper_sync import LooperSync
from synthetic_drums import SyntheticDrums


class DrumEngine:
    def __init__(self, status, runtime=None):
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
        self.restoring = False
        self.status = status

    def restore_scene(self, settings, intro=True):
        selection = self.player.validate(settings)
        if not intro:
            selection['intro'] = 0
        self.player.selection = selection
        self.player.quantized = settings['quantized']
        self.player.db = float(settings['db'])
        self.player.stop_fade_seconds = float(settings['stop_fade_seconds'])
        self.player.save()
        self.refresh_sync()

    def set_sync_sensitive(self, active):
        pass

    def set_play_sensitive(self, active):
        pass

    def update_cycle(self, cycle):
        pass

    def set_status_hint(self, text):
        pass

    def scene_settings(self):
        return dict(self.player.selection,db=self.player.db,quantized=self.player.quantized,stop_fade_seconds=self.player.stop_fade_seconds)

    def settings_changed(self):
        if not self.restoring and self.on_settings_changed:self.on_settings_changed()

    def refresh_sync(self):
        if self.drums_paused:return
        selection=self.player.current_selection()
        clock=self.sync.clock
        self.sync.update(self.player.quantized or self.master_active,selection['tempo'],
                         self.player.patterns[selection['pattern']]['meter'],self.player)
        if self.sync.clock is not clock:self.cancel_loop_records()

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
        elif action in ('restart-at-bar','restart-at-cycle'):
            if self.record_token:
                self.send_engine('restart-failed',token);self.status.notify('Attendi la fine dell’intro REC.');return True
            self.refresh_sync()
            def ready():self.send_engine('restart-ready',token)
            if action=='restart-at-cycle' and self.player.player is not None:
                if self.drums_paused or self.master_paused or not self.sync.at_next_cycle(ready):
                    self.send_engine('restart-failed',token)
            elif not self.sync.at_next_bar(ready):ready()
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
            self.set_sync_sensitive(False)
            self.play(record=True)
        elif token in self.loop_record_tokens and action in ('cancel-intro','record-started'):
            self.loop_record_tokens.discard(token)
        elif token==self.record_token and action in ('cancel-intro','record-started'):
            self.record_token=None
            self.set_sync_sensitive(True);self.set_play_sensitive(True)
            self.player.record_intro=False
            if action=='cancel-intro':
                self.start_generation+=1;self.player.stop();self.sync.cancel_hold();self.refresh_sync()
        return True

    def transport_state(self,loops):
        """Master position comes from audio telemetry, never a GUI timer."""
        from multi_loop import master_state
        position,duration=self.player.progress()
        fallback=dict(state=14 if self.master_paused else 4,loop_pos=position,loop_seconds=duration) if self.player.player is not None else None
        return dict(master_state(loops,fallback),paused=self.master_paused)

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
        self.record_token=None;self.set_sync_sensitive(True)
        self.master_active=action=='start'
        if action=='start':
            self.send_engine('master-hold');self.player.stop();self.play(master=True)
        else:
            started=time.monotonic();seconds=self.player.stop_fade_seconds if fade is None else fade
            self.send_engine(json.dumps(dict(action='master-stop',seconds=seconds,started=started)))
            if was_paused:self.player.stop()
            else:self.player.fade_stop(seconds,started)
            self.set_play_sensitive(True);self.refresh_sync()
            self.status.set_text('Sfumatura…' if seconds else '')

    def play(self, *_, record=False, restart_token=None, master=False, local=False):
        self.cancel_loop_records()
        self.drums_paused=False
        self.start_generation+=1;generation=self.start_generation
        realign=not local and (master or len(self.sync.ports)>1 and self.player.quantized)
        if realign:
            self.sync.hold_playback(include_paused=True) if master else self.sync.hold_playback()
            self.player.stop()
        self.set_play_sensitive(False)
        self.status.set_text('')
        def complete(error):
            if self.closed or generation!=self.start_generation:return
            self.sync.preparing=False
            if error:self.sync.cancel_hold()
            self.set_play_sensitive(not record or bool(error))
            if error:self.status.notify(error)
            else:self.status.set_text('')
            self.set_status_hint(error or self.player.patterns[self.player.playing_selection['pattern']]['title'])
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
        self.set_play_sensitive(True)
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
        self.update_cycle(cycle)
        if self.sync.error:
            self.status.set_text(self.sync.error)
            self.set_status_hint(self.sync.error)
        elif self.player.error:
            self.status.set_text(self.player.error)
            self.set_status_hint(self.player.error)
        elif self.player._stop_fade is not None:
            self.status.set_text('Sfumatura…')
        else:
            # Routine transport state lives in the drum badge and beat meter.
            # Keep the shared message viewport available for notices/errors.
            self.status.set_text('')
