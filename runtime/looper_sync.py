"""Private drum MIDI clock and automatic SooperLooper OSC configuration.

Uses the audio pipeline's clock/position, never the GTK timer or JACK transport.
The MIDI destination is only the kit's named SooperLooper ALSA client.
"""
import json,secrets
import ctypes as C
import math
from hardware import ASOUND_ROOT
import re
import socket
import subprocess
import threading
import time

from drums_config import STATUS, MIDI_CLIENT, RUNTIME
from alsa_midi import Sequencer
from osc import encode,decode
from native_libraries import load
from clock_transport import OscClock,osc_targets

from app_resources import application_root
ROOT=application_root()
CONFIG=json.loads((ROOT/'config/kit.json').read_text())

# GI's transfer-full annotation for the void* ClockID unref emits a warning on
# every tick. Release that opaque ID through the same native GStreamer function.
_gst=load('gstreamer')
_gst.gst_clock_id_unref.argtypes=[C.c_void_p]
_gst.gst_clock_id_unref.restype=None


def midi_target(text, name):
    client=None
    for line in text.splitlines():
        if line.startswith('Client'):
            match=re.match(r'Client\s+(\d+)\s*:\s*"([^"]+)"',line)
            client=int(match[1]) if match and match[2]==name else None
        match=re.match(r'\s+Port\s+(\d+)\s*:\s*"[^"]+"\s*\(([^)]+)\)',line)
        if client is not None and match and 'W' in match[2]:
            return dict(client=client,port=int(match[1]))
    raise RuntimeError('Clock batteria: SooperLooper non disponibile')


def configuration(enabled, tempo, meter, running):
    globals_={'smart_eighths':0.,'eighth_per_cycle':float(2*meter),
              'use_midi_start':0.,'use_midi_stop':0.,
              'output_midi_clock':0.,'send_midi_start_on_trigger':0.,
              'sync_source':float(-2 if running else -3) if enabled else 0.,
              'tempo':float(tempo)}
    # Keep playback aligned at loop wraps as well as quantizing record edges.
    loops={'quantize':float(enabled),'round':float(enabled),'sync':float(enabled),
           'playback_sync':float(enabled),'relative_sync':0.,
           'mute_quantized':float(enabled),'overdub_quantized':0.}
    return [('/sl/-3/set',(key,value)) for key,value in loops.items()]+[
            ('/set',(key,value)) for key,value in globals_.items()]


def processing_lead_ns():
    """Allow two actual JACK periods for delivery and engine consumption."""
    frames, rate = CONFIG['buffer_size'], CONFIG['sample_rate']
    try:
        measured_frames = int(subprocess.check_output(['jack_bufsize'], stderr=subprocess.DEVNULL, timeout=1))
        measured_rate = int(subprocess.check_output(['jack_samplerate'], stderr=subprocess.DEVNULL, timeout=1))
        if measured_frames > 0 and measured_rate > 0:
            frames, rate = measured_frames, measured_rate
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return round(2*frames/rate*1_000_000_000)


class TickGrid:
    """Musical ticks (24/beat) mapped to the exact rendered frame counts."""
    def __init__(self, player, meter):
        self.rate=44100
        self.bar=24*meter
        self.ticks=player.playing_selection['bars']*self.bar
        self.frames=len(player.pcm)
        self.intro=player._intro_frames
        self.lead=getattr(player,'_intro_lead',0)
        self.intro_ticks=player.playing_selection['intro']*self.bar if self.intro else 0
        self.offset=player._start_offset

    def frame(self, tick):
        if tick<0 and self.intro_ticks:
            return self.intro+tick*(self.intro-self.lead)/self.intro_ticks
        return self.intro+tick*self.frames/self.ticks-self.offset

    def next_tick(self, frame):
        if frame<self.intro and self.intro_ticks:
            tick=(frame-self.intro)*self.intro_ticks/(self.intro-self.lead)
        else:tick=(frame-self.intro+self.offset)*self.ticks/self.frames
        return math.ceil(tick)

    def next_bar(self,frame):
        return math.ceil(self.next_tick(frame)/self.bar)*self.bar


class DrumClock:
    def __init__(self, player, meter, target_name, realign=None):
        self.player=player
        self.realign=realign
        self.pipeline=player.player
        self.grid=TickGrid(player,meter)
        names=target_name if isinstance(target_name,(list,tuple)) else [target_name]
        transport=CONFIG.get('clock_transport','alsa')
        if transport=='osc':
            self.targets=osc_targets(CONFIG,names)
            self.seq=OscClock()
        elif transport=='alsa':
            clients=(ASOUND_ROOT/'seq/clients').read_text()
            self.targets=[midi_target(clients,name) for name in names]
            self.seq=Sequencer(MIDI_CLIENT)
        else:raise ValueError('Trasporto clock non valido: '+str(transport))
        self.lead_ns=processing_lead_ns()
        self.cancel=threading.Event()
        self.lock=threading.Lock()
        self.wait_id=None
        self.bar_actions=[]
        self.loop_actions=[]
        self.error=''
        self.thread=threading.Thread(target=self.run,daemon=True)

    def at_next_bar(self, action):
        with self.lock:self.bar_actions.append(action)

    def at_next_loop(self, action, seconds=None):
        """Arm a quantized command before the next full cycle, on the audio clock."""
        from gi.repository import Gst
        ok,position=self.pipeline.query_position(Gst.Format.TIME)
        if not ok:return False
        tick=self.grid.next_tick((position+self.lead_ns)*self.grid.rate/Gst.SECOND)
        cycle=self.grid.ticks if seconds is None else max(self.grid.bar,round(seconds*self.grid.rate/self.grid.frames*self.grid.ticks/self.grid.bar)*self.grid.bar)
        boundary=(tick//cycle+1)*cycle
        # Leave enough time for IPC/OSC; the native engine quantizes to the downbeat.
        if boundary-tick<4:boundary+=cycle
        with self.lock:self.loop_actions.append((max(tick+1,boundary-12),action))
        return True

    def start(self):self.thread.start()

    def run(self):
        from gi.repository import Gst
        try:
            _,state,_=self.pipeline.get_state(5*Gst.SECOND)
            if state!=Gst.State.PLAYING:raise RuntimeError('Clock batteria: audio non pronto')
            clock=self.pipeline.get_clock()
            anchor,position=self.timeline_anchor(clock)
            record_intro=getattr(self.player,'record_intro',False)
            tick=(-self.grid.intro_ticks if record_intro or self.realign
                  else self.grid.next_bar(position*self.grid.rate/Gst.SECOND))
            if getattr(self.player,'clock_resuming',False):
                tick=self.grid.next_tick(position*self.grid.rate/Gst.SECOND)
            first=True
            if self.realign and tick==0:self.realign(True)
            while not self.cancel.is_set():
                if not first and tick%self.grid.bar==0:
                    anchor,_=self.timeline_anchor(clock)
                at=anchor+round(self.grid.frame(tick)*Gst.SECOND/self.grid.rate)
                ident=clock.new_single_shot_id(max(0,at))
                with self.lock:
                    self.wait_id=ident
                    if self.cancel.is_set():Gst.Clock.id_unschedule(ident)
                result,_=Gst.Clock.id_wait(ident)
                with self.lock:self.wait_id=None
                _gst.gst_clock_id_unref(ident)
                if self.cancel.is_set():break
                if result not in (Gst.ClockReturn.OK,Gst.ClockReturn.EARLY):
                    raise RuntimeError('Clock batteria interrotto')
                # MIDI Start at the first groove downbeat resets the clock and
                # retriggers only the peers armed for playback realignment.
                if self.realign and tick==-1:self.realign(True)
                start=first or self.realign is not None and tick==0
                for target in self.targets:self.seq.send_clock(target,0xFA if start else 0xF8)
                if self.realign and tick==1:self.realign(False)
                first=False
                # Negative ticks are intro bars; queued playback starts at
                # tick zero or a later groove boundary, never during count-in.
                if tick >= 0 and tick % self.grid.bar == 0:
                    with self.lock:
                        actions,self.bar_actions=self.bar_actions,[]
                    for action in actions:action()
                if record_intro and tick==-24:
                    arm=getattr(self.player,'record_arm',None)
                    if arm:arm()
                with self.lock:
                    due=[action for when,action in self.loop_actions if when<=tick]
                    self.loop_actions=[(when,action) for when,action in self.loop_actions if when>tick]
                for action in due:action()
                tick+=1
        except Exception as exc:self.error=str(exc)
        finally:
            if self.realign:self.realign(False)
            self.seq.close()

    def timeline_anchor(self,clock):
        """Follow the presented audio after sink calibration or latency corrections."""
        from gi.repository import Gst
        before=clock.get_time()
        ok,position=self.pipeline.query_position(Gst.Format.TIME)
        after=clock.get_time()
        if not ok:raise RuntimeError('Clock batteria: posizione audio non disponibile')
        return (before+after)//2-position-self.lead_ns,position

    def stop(self):
        from gi.repository import Gst
        self.cancel.set()
        with self.lock:
            if self.wait_id is not None:Gst.Clock.id_unschedule(self.wait_id)
        if self.thread.is_alive():self.thread.join(timeout=1)
        else:self.seq.close()


class LooperSync:
    def __init__(self, port=None, client=None):
        self.port=port or CONFIG['osc_port']
        self.client=client or CONFIG['jack_client']
        self.ports=[self.port]
        self.status_paths=[]
        if CONFIG.get('instances',1)>1 and client is None and port is None:
            from multi_loop import instance
            specs=[instance(CONFIG,i)['config'] for i in range(1,CONFIG['instances']+1)]
            self.client=[spec['jack_client'] for spec in specs]
            self.ports=[spec['osc_port'] for spec in specs]
            self.status_paths=[RUNTIME/instance(CONFIG,i)['status'] for i in range(1,CONFIG['instances']+1)]
        self.socket=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        self.socket.bind(('127.0.0.1',0));self.socket.setblocking(False)
        self.url=f'osc.udp://127.0.0.1:{self.socket.getsockname()[1]}/'
        self.hold_token=None;self.hold_stage=None;self.hold_states={};self.hold_query_at=0
        self.key=None
        self.clock=None
        self.error=''
        self.retry_at=0
        self.closed=False
        self.master_paused=False;self.hold_all=False
        self.preparing=False;self.held={};self.restoring={};self.restore_until=0

    def update(self, enabled, tempo, meter, player):
        if self.closed or self.preparing or self.master_paused:return
        # Preparing or fading pipelines must not create another MIDI Start.
        if getattr(player,'loading',False) or getattr(player,'_stop_fade',None) is not None:
            if self.clock is not None:self.clock.stop();self.clock=None
            self.key=None
            return
        if self.restoring:
            for port,(path,pid) in list(self.restoring.items()):
                state=self.read_loop(path)
                if state.get('engine_pid')!=pid or state.get('state')!=14:self.restoring.pop(port,None)
            if self.restoring and time.monotonic()<self.restore_until:return
            self.restoring.clear()
        try:
            status=json.loads(STATUS.read_text())
            if not status.get('ready',True):
                self.key=None
                return
            pid=status.get('engine_pid')
        except (OSError,ValueError):pid=None
        pipeline=player.player
        key=(enabled,tempo,meter,id(pipeline) if pipeline else None,pid)
        if self.clock is not None and self.clock.error:
            self.error=self.clock.error;self.key=None
        if key==self.key or time.monotonic()<self.retry_at:return
        if self.clock is not None:self.clock.stop();self.clock=None
        self.error=''
        try:
            if enabled and pipeline is not None:
                self.clock=DrumClock(player,meter,self.client,
                                     self.realign_playback if self.status_paths and getattr(player,'realign_on_start',False) else None)
            for path,args in configuration(enabled,tempo,meter,self.clock is not None):
                for port in self.ports:self.socket.sendto(encode(path,*args),('127.0.0.1',port))
            if self.clock is not None:self.clock.start()
            self.key=key
        except (OSError,RuntimeError) as exc:
            self.error=str(exc);self.key=None;self.retry_at=time.monotonic()+1

    @staticmethod
    def read_loop(path):
        try:
            state=json.loads(path.read_text())
            if state.get('ready') and time.time()-state.get('updated',0)<1:return state
        except (OSError,ValueError):pass
        return {}

    def query_hold(self):
        """Fresh OSC acknowledgements avoid stale GUI/status snapshots."""
        prefix=f'/hold/{self.hold_token}/{self.hold_stage}/'
        while True:
            try:path,args=decode(self.socket.recv(65536))
            except BlockingIOError:break
            except (ValueError,IndexError):continue
            if path.startswith(prefix) and len(args)>=3 and args[1]=='state':
                try:port=int(path[len(prefix):])
                except ValueError:continue
                if port in self.ports:self.hold_states[port]=int(args[2])
        if time.monotonic()>=self.hold_query_at:
            for port in self.ports:
                self.socket.sendto(encode('/sl/-3/get','state',self.url,prefix+str(port)),('127.0.0.1',port))
            self.hold_query_at=time.monotonic()+.03

    def hold_playback(self,include_paused=False):
        """Pause live playback and wait for engine acknowledgement before count-in."""
        self.hold_all=include_paused
        self.preparing=True;self.restoring.clear()
        if self.clock is not None:self.clock.stop();self.clock=None
        self.key=None;self.hold_token=secrets.token_hex(8)
        self.hold_stage='snapshot';self.hold_states={};self.hold_query_at=0
        self.query_hold()

    def playback_held(self):
        self.query_hold()
        if self.hold_stage=='snapshot':
            if len(self.hold_states)!=len(self.ports):return False
            held={}
            for port,path in zip(self.ports,self.status_paths):
                state=self.read_loop(path);actual=self.hold_states[port];previous=self.held.get(port)
                if self.hold_all and actual in (1,2,3,4,5,14):
                    held[port]=(path,state.get('engine_pid'))
                elif previous and state.get('engine_pid')==previous[1] and actual==14:
                    held[port]=previous
                elif actual==4 and (not state.get('transport_busy') or state.get('intro_pending')):
                    held[port]=(path,state.get('engine_pid'))
                    for name in ('quantize','mute_quantized'):
                        self.socket.sendto(encode('/sl/-3/set',name,0.),('127.0.0.1',port))
                    self.socket.sendto(encode('/sl/-3/hit','pause_on'),('127.0.0.1',port))
            self.held=held;self.hold_stage='pause';self.hold_states={};self.hold_query_at=0
            self.query_hold()
        return all(self.hold_states.get(port)==14 for port in self.held)

    def commit_start(self):self.held.clear();self.hold_stage=None;self.hold_all=False

    def cancel_hold(self):
        """Cancel preparation and restore only the playback we suspended."""
        self.preparing=False
        if self.clock is not None:self.clock.stop();self.clock=None
        self.restoring={}
        for port,(path,pid) in self.held.items():
            state=self.read_loop(path)
            if state.get('engine_pid')==pid and (state.get('state')==14 or self.hold_states.get(port)==14) and (not state.get('transport_busy') or state.get('intro_pending')):
                self.socket.sendto(encode('/sl/-3/set','quantize',0.),('127.0.0.1',port))
                self.socket.sendto(encode('/sl/-3/hit','trigger'),('127.0.0.1',port))
                self.restoring[port]=(path,pid)
        self.held={};self.hold_stage=None;self.restore_until=time.monotonic()+2;self.key=None

    def realign_playback(self, armed):
        """Resume held playback on MIDI Start; preserve loops already paused."""
        for port,path in zip(self.ports,self.status_paths):
            playing=False
            if armed:
                state=self.read_loop(path)
                held=self.held.get(port)
                waiting=held and state.get('engine_pid')==held[1] and state.get('state')==14
                playing=(state.get('state')==4 or waiting) and not state.get('transport_busy')
            self.socket.sendto(encode('/set','use_midi_start',float(bool(playing))),('127.0.0.1',port))

    def record_at_next_loop(self, action):
        if self.closed or self.preparing or self.clock is None or self.clock.error:return False
        from multi_loop import master_state
        loops=[self.read_loop(path) for path in self.status_paths]
        live=[state for state in loops if state.get('state') in (4,5)]
        reference=master_state(live)
        return self.clock.at_next_loop(action,reference.get('loop_seconds'))

    def at_next_cycle(self, action):
        if self.closed or self.preparing or self.clock is None or self.clock.error:return False
        return self.clock.at_next_loop(action)

    def at_next_bar(self, action):
        if self.closed or self.clock is None or self.clock.error:return False
        self.clock.at_next_bar(action)
        return True

    def close(self):
        self.closed=True
        if self.clock is not None:self.clock.stop();self.clock=None
        self.socket.close()
