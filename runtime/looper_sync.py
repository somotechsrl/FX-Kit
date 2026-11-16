"""Private drum MIDI clock and automatic SooperLooper OSC configuration.

Uses the audio pipeline's clock/position, never the GTK timer or JACK transport.
The MIDI destination is only the kit's named SooperLooper ALSA client.
"""
import json
import ctypes as C
import math
import os
from pathlib import Path
from hardware import ASOUND_ROOT
import re
import socket
import subprocess
import threading
import time

from drums_config import STATUS, MIDI_CLIENT
from alsa_midi import Sequencer
from osc import encode

from app_resources import application_root
ROOT=application_root()
CONFIG=json.loads((ROOT/'config/kit.json').read_text())

# GI's transfer-full annotation for the void* ClockID unref emits a warning on
# every tick. Release that opaque ID through the same native GStreamer function.
_gst=C.CDLL('libgstreamer-1.0.so.0')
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
           'mute_quantized':float(enabled),'overdub_quantized':float(enabled)}
    return [('/sl/0/set',(key,value)) for key,value in loops.items()]+[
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

    def next_bar(self, frame):
        if frame<self.intro and self.intro_ticks:
            tick=(frame-self.intro)*self.intro_ticks/(self.intro-self.lead)
        else:tick=(frame-self.intro+self.offset)*self.ticks/self.frames
        return math.ceil(tick/self.bar)*self.bar


class DrumClock:
    def __init__(self, player, meter, target_name):
        self.player=player
        self.pipeline=player.player
        self.grid=TickGrid(player,meter)
        self.target=midi_target((ASOUND_ROOT/'seq/clients').read_text(),target_name)
        self.lead_ns=processing_lead_ns()
        self.seq=Sequencer(MIDI_CLIENT)
        self.cancel=threading.Event()
        self.lock=threading.Lock()
        self.wait_id=None
        self.bar_actions=[]
        self.error=''
        self.thread=threading.Thread(target=self.run,daemon=True)

    def at_next_bar(self, action):
        with self.lock:self.bar_actions.append(action)

    def start(self):self.thread.start()

    def run(self):
        from gi.repository import Gst
        try:
            _,state,_=self.pipeline.get_state(5*Gst.SECOND)
            if state!=Gst.State.PLAYING:raise RuntimeError('Clock batteria: audio non pronto')
            clock=self.pipeline.get_clock()
            # Position is the presented audio timeline, including sink latency.
            before=clock.get_time()
            ok,position=self.pipeline.query_position(Gst.Format.TIME)
            after=clock.get_time()
            if not ok:raise RuntimeError('Clock batteria: posizione audio non disponibile')
            anchor=(before+after)//2-position
            # ALSA clock events are consumed by the next JACK process cycle.
            # Deliver the boundary before the first audio transient reaches it.
            anchor-=self.lead_ns
            record_intro=getattr(self.player,'record_intro',False)
            tick=(-self.grid.intro_ticks if record_intro
                  else self.grid.next_bar(position*self.grid.rate/Gst.SECOND))
            first=True
            while not self.cancel.is_set():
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
                self.seq.send_clock(self.target,0xFA if first else 0xF8)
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
                tick+=1
        except Exception as exc:self.error=str(exc)
        finally:self.seq.close()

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
        self.socket=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        self.key=None
        self.clock=None
        self.error=''
        self.retry_at=0
        self.closed=False

    def update(self, enabled, tempo, meter, player):
        if self.closed:return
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
                self.clock=DrumClock(player,meter,self.client)
            for path,args in configuration(enabled,tempo,meter,self.clock is not None):
                self.socket.sendto(encode(path,*args),('127.0.0.1',self.port))
            if self.clock is not None:self.clock.start()
            self.key=key
        except (OSError,RuntimeError) as exc:
            self.error=str(exc);self.key=None;self.retry_at=time.monotonic()+1

    def at_next_bar(self, action):
        if self.closed or self.clock is None or self.clock.error:return False
        self.clock.at_next_bar(action)
        return True

    def close(self):
        self.closed=True
        if self.clock is not None:self.clock.stop();self.clock=None
        self.socket.close()
