"""MIDImix bank proxy, live Ardour names and input SOLO mute handoff.

A private map adds absolute bank selection on MIDI channel 16. All hardware
messages except Bank Left/Right and the unity detent pass to Generic MIDI. The worker's
stdin is a lifetime lease: even a crashed GUI restores the physical connection.
"""
import ctypes as C
import json
import math
import os
from pathlib import Path
import selectors
import signal
import socket
import struct
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from alsa_midi import Sequencer, devices
from osc import encode, decode
from midimix_setup import prepare, ardour_running
sys.path.insert(0, '/opt/fx-kit/runtime')
from tonelib_inputs import ARDOUR_TRACK, load_controls, update_controls

ROOT = Path(__file__).resolve().parents[1]
MAP_NAME = 'Akai MidiMix TSMA Live'
CLIENT = 'TSMA MIDImix bridge'


def install_map(config):
    target = config / 'midi_maps/TSMA_MIDIMix_Live.map'
    root = ET.Element('ArdourMIDIBindings', version='1.1.0', name=MAP_NAME)
    ET.SubElement(root, 'DeviceInfo', **{'bank-size': '8'})
    for number, cc in enumerate((19,23,27,31,49,53,57,61), 1):
        for offset, control in enumerate(('mute', 'solo', 'recenable')):
            ET.SubElement(root, 'Binding', channel='1', note=str((number-1)*3+offset+1),
                          uri=f'/route/{control} B{number}')
        ET.SubElement(root, 'Binding', channel='1', ctl=str(cc), uri=f'/route/gain B{number}')
    ET.SubElement(root, 'Binding', channel='1', note='25', function='prev-bank')
    ET.SubElement(root, 'Binding', channel='1', note='26', function='next-bank')
    ET.SubElement(root, 'Binding', channel='1', ctl='62', uri='/bus/gain master')
    tree = ET.ElementTree(root)
    for bank in range(128):
        ET.SubElement(tree.getroot(), 'Binding', channel='16', note=str(bank),
                      function='set-bank', arg=str(bank))
    target.parent.mkdir(parents=True, exist_ok=True)
    data = ET.tostring(tree.getroot(), encoding='utf-8', xml_declaration=True)
    if not target.exists() or target.read_bytes() != data:
        target.write_bytes(data)


class Bank:
    def __init__(self):
        self.index = 0
        self.last_fader = None
        self.touched = 0

    def consume(self, raw):
        if len(raw) == 3 and raw[0] in (0x80, 0x90) and raw[1] in (25, 26):
            if raw[0] == 0x90 and raw[2]:
                self.index = min(127, max(0, self.index + (1 if raw[1] == 26 else -1)))
            return True
        if len(raw) == 3 and raw[0] == 0xB0 and raw[1] in (19,23,27,31,49,53,57,61):
            self.last_fader = (19,23,27,31,49,53,57,61).index(raw[1])
            self.touched = time.monotonic()
        return False

    @property
    def command(self):
        return bytes((0x9F, self.index, 127))


class UnityDetent:
    """Snap only physical track-fader moves; preserve native MIDI elsewhere.

    The curve and (CC-1)/126 normalization match Ardour 8 Generic MIDI.
    A narrower entry band and wider release band prevent jitter at unity.
    """
    def __init__(self):
        self.latched = set()

    @staticmethod
    def db_for_cc(value, max_gain=2.0):
        if value <= 1:
            return -math.inf
        position = (value-1)/126
        gain = math.exp(((position**(1/8)*198)-192)/6*math.log(2))*max_gain/2
        return 20*math.log10(gain)

    def target(self, raw, bank, max_gain=2.0):
        if len(raw) != 3 or raw[0] != 0xB0 or raw[1] not in (19,23,27,31,49,53,57,61):
            return None
        index = (19,23,27,31,49,53,57,61).index(raw[1])
        target = bank*8+index+1
        band = .9 if target in self.latched else .45
        if abs(self.db_for_cc(raw[2], max_gain)) <= band:
            self.latched.add(target)
            return target
        self.latched.discard(target)
        return None


def maximum_gain(config):
    try:
        node = ET.parse(config/'config').find(".//Option[@name='max-gain']")
        value = float(node.get('value'))
        return value if math.isfinite(value) and value > 0 else 2.0
    except (OSError, ET.ParseError, AttributeError, ValueError):
        return 2.0


class Midi(Sequencer):
    def emit(self, data):
        """Send to this client's subscribers (a2j), never to the hardware."""
        raw = C.create_string_buffer(bytes(data))
        event = C.create_string_buffer(64)
        self.lib.snd_midi_event_reset_encode(self.encoder)
        count = self.lib.snd_midi_event_encode(self.encoder, raw, len(data), event)
        self.check(count)
        if count != len(data):
            raise ValueError('Incomplete MIDI event')
        event[3] = bytes([253])
        event[12] = bytes([self.client])
        event[13] = bytes([self.port])
        event[14] = bytes([254]); event[15] = bytes([0])
        self.check(self.lib.snd_seq_event_output_direct(self.handle, event))


def command(*args):
    return subprocess.run(args, capture_output=True, text=True, timeout=2)


def connections():
    graph = {}
    port = None
    result = command('jack_lsp', '-c')
    if result.returncode:
        raise OSError('JACK non disponibile')
    for line in result.stdout.splitlines():
        if line.startswith('   ') and port:
            graph[port].add(line.strip())
        else:
            port = line; graph[port] = set()
    return graph


class Patch:
    def __init__(self):
        self.original = None
        self.proxy = None

    def restore(self):
        if self.original:
            command('jack_connect', *self.original)
        if self.proxy:
            command('jack_disconnect', *self.proxy)
        self.original = self.proxy = None

    def activate(self, auto_connect=False):
        graph = connections()
        source = next((p for p in graph if p.startswith('a2j:MIDI Mix ') and '(capture)' in p), None)
        proxy = next((p for p in graph if p.startswith('a2j:'+CLIENT+' ') and '(capture)' in p), None)
        target = next((p for p in graph if p.endswith(':MIDI Control In')), None)
        if not all((source, proxy, target)):
            return False
        had_original = target in graph[source]
        if not had_original and not auto_connect:
            return False
        self.original = (source, target)
        self.proxy = (proxy, target)
        try:
            if command('jack_connect', *self.proxy).returncode:
                raise OSError('Collegamento MIDImix non riuscito')
            if had_original and command('jack_disconnect', *self.original).returncode:
                raise OSError('Passaggio MIDImix non riuscito')
        except Exception:
            self.restore(); raise
        return True


def active_map(config):
    try:
        root = ET.parse(config/'config').getroot()
        return any(p.get('binding') == MAP_NAME and p.get('active') == '1'
                   for p in root.findall('.//Protocol'))
    except (OSError, ET.ParseError):
        return False


class Names:
    def __init__(self, port=3819, strip_types=1039, feedback=16515):
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1048576)
        self.udp.bind(('127.0.0.1', 0)); self.udp.setblocking(False)
        self.target = ('127.0.0.1', port)
        self.strip_types = strip_types; self.feedback = feedback
        self.rows = {}; self.pending = None
        self.gains = {}; self.meters = {}; self.mutes = {}
        self.last_reply = 0; self.next_query = 0; self.next_config = 0; self.configured = False

    def send(self, path, *args):
        self.udp.sendto(encode(path, *args), self.target)

    def poll(self, now):
        if now >= self.next_query:
            if not self.configured or (now - self.last_reply > 3 and now >= self.next_config):
                # All visible routes, excluding master/monitor/VCA, in the same
                # presentation order as Generic MIDI's /route/... Bn bindings.
                # Auto reply mode keeps both local surfaces independent. A
                # manual port is shared per host and steals the other's feed.
                self.send('/set_surface', 0, self.strip_types, self.feedback, 0, 0, 0, 0)
                self.configured = True
                self.next_config = now + 5
                # Drain Ardour's initial observer burst before requesting an
                # atomic list: that burst can overflow Linux's UDP receive cap.
                self.next_query = now + .2
            else:
                self.pending = {}
                self.send('/strip/list')
                self.next_query = now + 1
        for _ in range(4096):
            try:
                packet, peer = self.udp.recvfrom(65535)
            except BlockingIOError:
                break
            if peer != self.target:
                continue
            try:
                path, args = decode(packet)
            except (ValueError, IndexError, UnicodeError, TypeError, struct.error):
                continue
            if path == '/reply' and args and args[0] == 'end_route_list':
                if self.pending is not None:
                    self.rows = self.pending; self.pending = None
                    self.last_reply = now
            elif path == '/reply' and len(args) >= 7 and self.pending is not None:
                self.pending[int(args[6])] = str(args[1])
                self.mutes[int(args[6])] = bool(args[4])
            elif path == '/strip/name' and len(args) == 2:
                index, name = int(args[0]), str(args[1])
                if self.pending is None:
                    self.rows[index] = name
            elif path == '/strip/mute' and len(args) == 2:
                self.mutes[int(args[0])] = bool(args[1])
            elif path in ('/strip/gain', '/strip/meter') and len(args) == 2:
                index, value = int(args[0]), float(args[1])
                if math.isfinite(value):
                    (self.gains if path == '/strip/gain' else self.meters)[index] = value
            elif path == '/strip/list':
                self.next_query = 0
        return bool(self.last_reply and now - self.last_reply < 3)

    def close(self):
        # Drop observers belonging only to this UDP client.
        self.send('/set_surface/feedback', 0)
        self.udp.close()


class InputSoloMute:
    """Own only the mute change made for the internally selected input."""
    def __init__(self, names):
        self.names = names
        self.held = None

    def restore(self):
        if self.held:
            name, original = self.held
            index = next((i for i, n in self.names.rows.items() if n == name), None)
            if index is not None and not original:
                self.names.send('/strip/mute', index, 0)
                self.names.mutes[index] = False
        self.held = None

    def update(self, selected, live):
        if not live:
            return
        name = selected.partition(':')[2] if selected else None
        if self.held and self.held[0] == name:
            return
        self.restore()
        index = next((i for i, n in self.names.rows.items() if n == name), None)
        if index is None or index not in self.names.mutes or name == ARDOUR_TRACK:
            return
        original = self.names.mutes[index]
        self.held = (name, original)
        if not original:
            self.names.send('/strip/mute', index, 1)
            self.names.mutes[index] = True


    def logical_mute(self, name, muted):
        return self.held[1] if self.held and self.held[0] == name else muted

    def set_mute(self, name, muted):
        """Keep the dry source muted while changing its user-owned state."""
        if self.held and self.held[0] == name:
            self.held = (name, muted)
            return True
        return False


def restore_scene_tracks(names,input_mute,tracks):
    by_name={name:index for index,name in names.rows.items()}
    if len(by_name)!=len(names.rows):raise ValueError('Nomi traccia ambigui')
    for track in tracks:
        if type(track['mute']) is not bool or type(track['gain']) not in (int,float) or not math.isfinite(track['gain']):raise ValueError('Mixer della scena incompatibile')
    for track in tracks:
        if track['name'] not in by_name:continue
        index=by_name[track['name']]
        set_track_mute(names,input_mute,dict(strip=index,name=track['name'],mute=track['mute']))
        names.send('/strip/gain',index,float(track['gain']))


def set_track_mute(names, input_mute, command):
    """Validate identity as well as index: stale bank clicks cannot hit another strip."""
    index=command.get('strip');name=command.get('name');muted=command.get('mute')
    if type(index) is not int or type(muted) is not bool or names.rows.get(index)!=name:
        return False
    if not input_mute.set_mute(name,muted):
        names.send('/strip/mute',index,int(muted))
        names.mutes[index]=muted
    return True


def worker():
    config = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'ardour8'
    install_map(config)
    names = Names(int(os.environ.get('TSMA_ARDOUR_OSC_PORT', '3819')))
    # Separate surface: include hidden inputs and disable grouped mute changes.
    input_names = Names(int(os.environ.get('TSMA_ARDOUR_OSC_PORT', '3819')), strip_types=751, feedback=16385)
    input_mute = InputSoloMute(input_names)
    lease = selectors.DefaultSelector(); lease.register(sys.stdin, selectors.EVENT_READ)
    patch = Patch(); midi = None; source = None; bank = Bank(); detent = UnityDetent()
    max_gain = maximum_gain(config)
    next_scan = 0; last_state = None; next_bank = 0; buffer=b''; muted_tracks=None;scene_result=None
    status = 'Ardour Midimix · configurazione automatica in corso…'
    try:
        while True:
            commands=[]
            if lease.select(.02):
                data = os.read(sys.stdin.fileno(), 4096)
                if not data:
                    break
                buffer+=data
                while b'\n' in buffer:
                    line,buffer=buffer.split(b'\n',1)
                    try:
                        command=json.loads(line)
                        delta=command.get('bank_delta')
                        if delta in (-1, 1):
                            bank.index = min(127, max(0, bank.index + delta)); next_bank = 0
                        elif names.last_reply and time.monotonic()-names.last_reply<3:
                            commands.append(command)
                    except (ValueError, AttributeError):
                        pass
            now = time.monotonic()
            live = names.poll(now)
            try:
                input_live = input_names.poll(now)
                try:
                    selected = load_controls()['solo']
                except (OSError, ValueError):
                    selected = None
                input_mute.update(selected, input_live)
                for command in commands:
                    if 'scene_tracks' in command:
                        try:
                            restore_scene_tracks(names,input_mute,command['scene_tracks'])
                            scene_result=dict(token=command['token'],error='')
                        except (ValueError,KeyError,TypeError) as exc:scene_result=dict(token=command['token'],error=str(exc))
                    else:set_track_mute(names,input_mute,command)
                if now >= next_scan:
                    next_scan = now + 1
                    prepare(config)
                    max_gain = maximum_gain(config)
                    status = 'Ardour Midimix · in attesa di Ardour'
                    hardware = next((d for d in devices(names=('MIDI Mix',)) if d['name'] == 'MIDI Mix'), None)
                    current = (hardware['client'], hardware['port']) if hardware else None
                    ready = live and active_map(config)
                    if current != source or not ready:
                        patch.restore()
                        if midi: midi.close()
                        midi = None; source = None; bank = Bank(); detent = UnityDetent()
                    if current and ready and midi is None:
                        midi = Midi(CLIENT); midi.connect(hardware); source = current
                    if midi and not patch.original:
                        if patch.activate(auto_connect=True):
                            midi.emit(bank.command); next_bank = now + .5
                    if live and not active_map(config):
                        status = 'Ardour Midimix · configurazione automatica al prossimo avvio di Ardour'
                    elif not live and ardour_running():
                        status = ('Ardour Midimix · collegamento OSC in corso…' if active_map(config) else 'Ardour Midimix · configurazione automatica al prossimo avvio di Ardour')
                    elif not current:
                        status = 'MIDImix non collegato'
                    elif live:
                        status = 'MIDImix: collegamento in corso…'
                if midi:
                    for sender, raw in midi.pending():
                        if sender != source:
                            continue
                        consumed = bank.consume(raw)
                        if patch.original:
                            target = detent.target(raw, bank.index, max_gain) if not consumed else None
                            if target is not None and live and target in names.rows:
                                names.send('/strip/gain', target, 0.0)
                            else:
                                midi.emit(bank.command if consumed else raw)
                    if patch.original and now >= next_bank:
                        midi.emit(bank.command); next_bank = now + .5
                active = bool(live)
                if active:
                    muted=[name for index,name in names.rows.items()
                           if input_mute.logical_mute(name,names.mutes.get(index,False))]
                    if muted != muted_tracks:
                        update_controls({'muted_tracks':muted});muted_tracks=muted

                if active:
                    status = f'Ardour Midimix · Banco {bank.index+1} · Tracce {bank.index*8+1}–{bank.index*8+8}'
                    if not patch.original:
                        status += ' · lettura OSC, mappa MIDI esistente'
                state = {'active': active, 'status': status, 'bank': bank.index+1,
                         'scene_result':scene_result,
                         'tracks':[dict(name=name,gain=names.gains.get(index),mute=input_mute.logical_mute(name,names.mutes.get(index,False))) for index,name in names.rows.items()],
                         'names': [names.rows.get(bank.index*8+i+1, '—') if active else '—' for i in range(8)],
                         'mutes': [input_mute.logical_mute(names.rows[bank.index*8+i+1], names.mutes.get(bank.index*8+i+1)) if active and bank.index*8+i+1 in names.rows else None for i in range(8)],
                         'gains': [names.gains.get(bank.index*8+i+1) if active and bank.index*8+i+1 in names.rows else None for i in range(8)],
                         'meters': [names.meters.get(bank.index*8+i+1) if active and bank.index*8+i+1 in names.rows else None for i in range(8)],
                         'fader': bank.last_fader if active and now-bank.touched < 1 else None}
            except (OSError, subprocess.SubprocessError, ValueError) as exc:
                patch.restore()
                if midi: midi.close()
                midi = None; source = None
                state = {'active': False, 'status': 'MIDImix: '+str(exc), 'names': ['—']*8, 'fader': None}
            if state != last_state:
                print(json.dumps(state), flush=True); last_state = state
    finally:
        input_mute.restore(); input_names.close()
        patch.restore()
        if midi: midi.close()
        names.close(); lease.close()


if __name__ == '__main__':
    def stop(*_):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, stop)
    worker()
