"""Standalone PCM drum player using IntervalsMaster's exported patterns/banks.

Only local packaged assets are read. A continuous appsrc timeline loops at
sample boundaries; no file restarts, server calls or wall-clock MIDI scheduling.
"""
from drums_config import settings_path, AUDIO_CLIENT
from drum_patterns import FILL_INTERVALS, notes_for_fill
from stop_fade import StopFade, fade_seconds, DEFAULT_SECONDS
from functools import lru_cache
import gzip
import json
import math
import os
from pathlib import Path
import threading
import time

import gi
gi.require_version('Gst', '1.0')
from gi.repository import Gst
import numpy as np

from app_resources import BASE, application_id
ASSETS = BASE/'data/drums'
if not ASSETS.is_dir():ASSETS = BASE/'apps'/application_id()/'data/drums'
RATE = 44100
STARTUP_LEAD_FRAMES = round(.2*RATE)
OUTPUT_READY_TIMEOUT = 3.
_RENDER_LOCK = threading.Lock()


@lru_cache(maxsize=1)
def library():
    manifest = json.loads((ASSETS/'manifest.json').read_text())
    with gzip.open(ASSETS/'patterns.json.gz', 'rt') as source:
        patterns = json.load(source)
    return manifest, {item['id']: item for item in patterns}


@lru_cache(maxsize=1)
def samples(kit):
    """Decode the same three Ogg velocity banks used by IntervalsMaster."""
    info = library()[0]['kits'][kit]
    result = {}
    for layer in range(3):
        pipeline = Gst.ElementFactory.make('playbin', None)
        output = Gst.ElementFactory.make('appsink', None)
        output.set_property('sync', False)
        output.set_property('max-buffers', 8)
        output.set_property('caps', Gst.Caps.from_string(
            f'audio/x-raw,format=F32LE,layout=interleaved,channels=2,rate={RATE}'))
        pipeline.set_property('audio-sink', output)
        pipeline.set_property('flags', 2)
        pipeline.set_property('uri', (ASSETS/f'{kit}-{layer}.ogg').as_uri())
        chunks = []
        try:
            if pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
                raise RuntimeError('Impossibile decodificare i campioni batteria')
            while True:
                sample = output.emit('try-pull-sample', 10*Gst.SECOND)
                if sample is None:
                    error = pipeline.get_bus().pop_filtered(Gst.MessageType.ERROR)
                    if error is not None:raise RuntimeError(str(error.parse_error()[0]))
                    if not output.get_property('eos'):raise RuntimeError('Timeout campioni batteria')
                    break
                buf = sample.get_buffer()
                chunks.append(buf.extract_dup(0, buf.get_size()))
            pcm = np.frombuffer(b''.join(chunks), dtype='<f4').reshape(-1, 2)
            for index, pitch in enumerate(info['pitches']):
                start = round(index*info['slot']*RATE)
                sound = pcm[start:start+round(info['hold']*RATE)].copy()
                if len(sound) != round(info['hold']*RATE):
                    raise RuntimeError('Banco batteria incompleto')
                # Same short attack and release used by the shared browser voice.
                fade = round(.002*RATE)
                sound[:fade] *= np.linspace(0, 1, fade)[:, None]
                fade = round(.025*RATE)
                sound[-fade:] *= np.linspace(1, 0, fade)[:, None]
                result[pitch, layer] = sound
        finally:
            pipeline.set_state(Gst.State.NULL)
    return result


def voice(bank, info, midi, velocity):
    layer = min(range(3), key=lambda index: abs(info['velocities'][index]-velocity*127))
    return bank[midi, layer], min(1.5, velocity*127/info['velocities'][layer])


def render(selection):
    """Mix a whole phrase and fold natural tails across its repeat boundary."""
    manifest, patterns = library()
    pattern = patterns[selection['pattern']]
    info = manifest['kits'][selection['kit']]
    bank = samples(selection['kit'])
    beats = selection['bars']*pattern['meter']
    frames_per_beat = RATE*60/selection['tempo']
    frames = round(beats*frames_per_beat)
    pcm = np.zeros((frames, 2), dtype='<f4')
    notes = [dict(beat=beat,midi=midi,velocity=velocity)
             for beat,midi,velocity in notes_for_fill(pattern,selection['fills']) if beat < beats]
    hat_times = sorted(round(note['beat']*frames_per_beat) for note in notes if note['midi'] in (42,44,46))
    for note in notes:
        start = round(note['beat']*frames_per_beat)
        sound, gain = voice(bank, info, note['midi'], note['velocity'])
        if note['midi'] in (42,44,46) and hat_times:
            next_hat = next((at for at in hat_times if at > start), hat_times[0]+frames)
            count = min(len(sound), next_hat-start+round(.025*RATE))
            sound = sound[:count].copy()
            fade = min(round(.025*RATE), count)
            sound[-fade:] *= np.linspace(1,0,fade)[:,None]
        offset = 0
        while offset < len(sound):
            at = (start+offset)%frames
            count = min(frames-at, len(sound)-offset)
            pcm[at:at+count] += sound[offset:offset+count]*gain
            offset += count
    # Leave dynamics intact; reduce only phrases that would exceed digital full scale.
    peak = float(np.max(np.abs(pcm)))
    if peak > .95:pcm *= .95/peak
    count = selection['intro']*pattern['meter']
    intro = np.zeros((round(count*frames_per_beat), 2), dtype='<f4')
    for beat in range(count):
        hit = info['metronome']['accent' if beat%pattern['meter']==0 else 'beat']
        sound, gain = voice(bank, info, hit['midi'], hit['velocity'])
        start = round(beat*frames_per_beat)
        length = min(round(info['metronome']['duration']*RATE), len(intro)-start)
        click = sound[:length].copy()
        fade = min(round(.01*RATE), length)
        click[-fade:] *= np.linspace(1,0,fade)[:,None]
        intro[start:start+length] += click*gain
    return pcm, intro


class SyntheticDrums:
    def __init__(self):
        Gst.init(None)
        manifest, self.patterns = library()
        self.kits = manifest['kits']
        self.settings = settings_path()
        try:saved = json.loads(self.settings.read_text())
        except (OSError, ValueError):saved = {}
        if not isinstance(saved, dict):saved = {}
        self.selection = self.validate(saved)
        self.quantized = saved.get('quantized',application_id()=='triple-looper-kit') is True
        try:self.db = max(-40., min(0., float(saved.get('db', -18))))
        except (ValueError, TypeError):self.db = -18.
        self.stop_fade_seconds = fade_seconds(saved.get('stop_fade_seconds', DEFAULT_SECONDS))
        self._stop_fade = None
        self._fade_source = None
        self.player = None
        self.pcm = None
        self.loading = False
        self.error = ''
        self._generation = 0
        self.record_intro=False
        self.realign_on_start=False
        self.program=None;self.pending_program=None;self.program_eos=False
        self._intro_lead=0
        self._startup_source=None;self._startup_graph=None;self._startup_complete=None;self._startup_pending=False

    def validate(self, saved):
        def integer(key, default, low, high):
            try:return max(low,min(high,int(saved.get(key, default))))
            except (ValueError, TypeError):return default
        pattern = saved.get('pattern', 'rock-pocket')
        if not isinstance(pattern,str) or pattern not in self.patterns:pattern = 'rock-pocket'
        kit = saved.get('kit', 'black_pearl')
        if not isinstance(kit,str) or kit not in self.kits:kit = 'black_pearl'
        fills = integer('fills', 4, 0, max(FILL_INTERVALS))
        return dict(pattern=pattern, kit=kit, tempo=integer('tempo',100,30,240),
                    bars=integer('bars',4,1,32), fills=fills if fills in FILL_INTERVALS else 4,
                    intro=integer('intro',1,0,2))

    def save(self):
        self.settings.parent.mkdir(parents=True, exist_ok=True)
        temporary=self.settings.with_suffix('.tmp')
        temporary.write_text(json.dumps(dict(self.selection, db=self.db, quantized=self.quantized, stop_fade_seconds=self.stop_fade_seconds))+'\n')
        temporary.replace(self.settings)

    def set_db(self, db):
        self.db = max(-40., min(0., db))
        if self.player is not None:self.volume.set_property('volume',self.level_gain()*(self._stop_fade.gain() if self._stop_fade else 1.))
        self.save()

    def level_gain(self):
        scene=(self.program.frozen if self.program.frozen is not None else self.program.locate(self._elapsed_frames())[0]) if self.program else None
        base=self.program.scenes[scene]['db'] if scene is not None else 0.
        return 10**((self.db-base)/20)

    def play(self, selection, completed, record=False, realign=False):
        """Prepare off the GTK thread; invoke completed(error) on its main loop."""
        from gi.repository import GLib
        prepared_program=self.pending_program;self.pending_program=None
        self.stop()
        self.program=prepared_program;self.program_eos=False
        self.clock_resuming=False
        self.record_intro=record
        self.realign_on_start=realign
        self._intro_lead=STARTUP_LEAD_FRAMES
        self.selection = self.validate(selection)
        self.save()
        self.loading = True
        self.error = ''
        generation = self._generation
        selected = dict(self.selection)
        self.playing_selection = selected
        def ready(result, error):
            if generation != self._generation:return False
            if not error:
                try:
                    self.pcm, self.intro = result
                    if self._intro_lead:
                        self.intro=np.concatenate((np.zeros((self._intro_lead,2),dtype='<f4'),self.intro))
                    self._start(0, True,completed)
                    return False
                except Exception as exc:error = str(exc)
            self.loading=False
            self.error = error
            completed(error)
            return False
        def worker():
            try:
                with _RENDER_LOCK:
                    if generation != self._generation:return
                    result, error = ((self.program.scenes[0]['pcm'],self.program.scenes[0]['intro']) if self.program else render(selected)), ''
            except Exception as exc:result, error = None, str(exc)
            GLib.idle_add(ready, result, error)
        threading.Thread(target=worker, daemon=True).start()

    def _start(self, offset, intro, completed=None):
        if self.player is not None:
            self.player.set_state(Gst.State.NULL)
            self.player.get_bus().remove_signal_watch()
        self._intro_frames = len(self.intro) if intro else 0
        self._start_offset = offset
        self._sent = 0
        self.player = Gst.Pipeline.new(None)
        self.source = Gst.ElementFactory.make('appsrc', None)
        convert = Gst.ElementFactory.make('audioconvert', None)
        resample = Gst.ElementFactory.make('audioresample', None)
        self.volume = Gst.ElementFactory.make('volume', None)
        sink = Gst.ElementFactory.make('jackaudiosink', None)
        if any(element is None for element in (self.source, convert, resample, self.volume, sink)):
            raise RuntimeError('Plugin GStreamer per batteria non disponibili')
        self.source.set_property('caps', Gst.Caps.from_string(
            f'audio/x-raw,format=F32LE,layout=interleaved,channels=2,rate={RATE}'))
        self.source.set_property('format', Gst.Format.TIME)
        self.source.set_property('block', True)
        self.source.set_property('max-bytes', 32768)
        self.source.connect('need-data', self._feed)
        self.volume.set_property('volume', 1. if self.program else 10**(self.db/20))
        sink.set_property('client-name', AUDIO_CLIENT)
        sink.set_property('connect', 0)
        for element in (self.source, convert, resample, self.volume, sink):self.player.add(element)
        self.source.link(convert);convert.link(resample);resample.link(self.volume);self.volume.link(sink)
        bus = self.player.get_bus();bus.add_signal_watch();bus.connect('message', self._message)
        self.loading=True;self._startup_pending=True;self._startup_complete=completed
        if self.player.set_state(Gst.State.PAUSED) == Gst.StateChangeReturn.FAILURE:
            self.stop()
            raise RuntimeError('Impossibile preparare la batteria JACK')
        from gi.repository import GLib
        pipeline=self.player;generation=self._generation;deadline=time.monotonic()+OUTPUT_READY_TIMEOUT
        def start_when_connected():
            if generation!=self._generation or self.player is not pipeline:return False
            try:
                result,state,_=pipeline.get_state(0)
                if result==Gst.StateChangeReturn.FAILURE:raise RuntimeError('Impossibile preparare la batteria JACK')
                if state==Gst.State.PAUSED:
                    if self._startup_graph is None:
                        from jack_graph import JackGraph
                        self._startup_graph=JackGraph('FXKit_Drums_Ready')
                    if not self._startup_graph.alive:raise OSError('JACK non disponibile')
                    graph=self._startup_graph.read()
                    ports=[data for name,data in graph.items() if name.startswith(AUDIO_CLIENT+':') and data.get('audio') and data['output']]
                    connected=len(ports)>=2 and all(any(target in graph and graph[target].get('audio') and not graph[target]['output'] for target in port['connections']) for port in ports)
                    if connected:
                        if pipeline.set_state(Gst.State.PLAYING)==Gst.StateChangeReturn.FAILURE:raise RuntimeError('Impossibile avviare la batteria JACK')
                        self._startup_done('');return False
                if time.monotonic()>=deadline:raise RuntimeError('Batteria: uscita audio non collegata')
            except (OSError,RuntimeError) as exc:self._startup_done(str(exc));return False
            return True
        if start_when_connected():self._startup_source=GLib.timeout_add(10,start_when_connected)

    def _clear_startup(self):
        if self._startup_source is not None:
            from gi.repository import GLib
            GLib.source_remove(self._startup_source);self._startup_source=None
        if self._startup_graph is not None:self._startup_graph.close();self._startup_graph=None
        self._startup_complete=None;self._startup_pending=False

    def _startup_done(self,error):
        completed=self._startup_complete
        self._clear_startup()
        if error:self.stop()
        self.loading=False;self.error=error
        if completed:completed(error)

    def _feed(self, source, length):
        count = 1024
        program=self.program
        if program:
            chunk=program.chunk(self._sent,count)
            if chunk is None:
                if not self.program_eos:source.emit('end-of-stream');self.program_eos=True
                return
            count=len(chunk)
        elif self._sent < self._intro_frames:
            count = min(count, self._intro_frames-self._sent)
            chunk = self.intro[self._sent:self._sent+count]
        else:
            at = (self._sent-self._intro_frames+self._start_offset)%len(self.pcm)
            count = min(count, len(self.pcm)-at)
            chunk = self.pcm[at:at+count]
        buf = Gst.Buffer.new_wrapped(chunk.tobytes())
        buf.pts = self._sent*Gst.SECOND//RATE
        buf.duration = (self._sent+count)*Gst.SECOND//RATE-buf.pts
        self._sent += count
        source.emit('push-buffer', buf)

    def _message(self, bus, message):
        if message.type==Gst.MessageType.EOS and self.program:
            complete=self.program.on_finished;self.stop()
            if complete:complete()
        if message.type == Gst.MessageType.ERROR:
            error=str(message.parse_error()[0])
            if self._startup_pending:self._startup_done(error)
            else:self.error=error;self.stop()

    def _elapsed_frames(self):
        if self.player is None:return 0
        ok, position = self.player.query_position(Gst.Format.TIME)
        return round(position*RATE/Gst.SECOND) if ok and position >= 0 else 0

    def current_selection(self):
        """Use the audible scene's tempo/meter, including batch transitions."""
        if self.program and self.player is not None:
            index=self.program.frozen if self.program.frozen is not None else self.program.locate(self._elapsed_frames())[0]
            return self.program.scenes[index]['selection']
        return self.playing_selection if self.player is not None else self.selection

    def intro_progress(self):
        if self.program and self.player is not None:
            index,at=self.program.locate(self._elapsed_frames());scene=self.program.scenes[index]
            if at>=scene['intro_frames']:return None
            beat=0 if at<scene['lead'] else 1+int((at-scene['lead'])/RATE*scene['selection']['tempo']/60)
            return beat,scene['selection']['intro']*scene['meter']
        if self.player is None:return None
        frame = self._elapsed_frames()
        if frame >= self._intro_frames:return None
        return (0 if frame<self._intro_lead else 1+int((frame-self._intro_lead)/RATE*self.playing_selection['tempo']/60),
                self.playing_selection['intro']*self.patterns[self.playing_selection['pattern']]['meter'])

    def progress(self):
        if self.program and self.player is not None:
            return self.program.position(self._elapsed_frames())[2:]
        if self.player is None or self.pcm is None:return 0., 0.
        frame = max(0,self._elapsed_frames()-self._intro_frames)
        return ((frame+self._start_offset)%len(self.pcm))/RATE, len(self.pcm)/RATE

    def seek(self, seconds):
        if self.program or self.loading or self.player is None or self._stop_fade is not None or not math.isfinite(seconds):return False
        self._start(min(len(self.pcm)-1,max(0,round(seconds*RATE))), False)
        return True

    def fade_stop(self, seconds=None, started=None):
        from gi.repository import GLib
        if self._stop_fade is not None:return
        seconds = self.stop_fade_seconds if seconds is None else fade_seconds(seconds)
        if not seconds or self.player is None or self.loading:
            self.stop();return
        self._stop_fade = StopFade(seconds, started)
        def tick():
            gain = self._stop_fade.gain()
            self.volume.set_property('volume',self.level_gain()*gain)
            if gain <= 0:
                self._fade_source = None
                self.stop()
                return False
            return True
        self._fade_source = GLib.timeout_add(20, tick)

    def stop(self):
        self._clear_startup()
        if self.program:self.program.stopped=True
        self.program=None
        if self._fade_source is not None:
            from gi.repository import GLib
            GLib.source_remove(self._fade_source)
            self._fade_source = None
        self._stop_fade = None
        self._generation += 1
        self.loading = False
        if self.player is not None:
            self.player.set_state(Gst.State.NULL)
            bus = self.player.get_bus()
            bus.remove_signal_watch()
            self.player = None
