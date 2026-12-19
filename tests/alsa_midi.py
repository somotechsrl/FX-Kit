"""Small ALSA sequencer transport using the runtime's existing libasound.

Subscribers can monitor a hardware port without taking it away from the kit.
No raw-MIDI device is opened, and no global subscriptions are removed.
"""
import ctypes as C
import errno
import re
from pathlib import Path
import os
ASOUND_ROOT = Path(os.environ.get('FX_KIT_ASOUND_ROOT', '/proc/asound'))


def devices(text=None, names=('TSMEGA', 'SINCO')):
    text = (ASOUND_ROOT/'seq/clients').read_text() if text is None else text
    result = []
    client = name = None
    for line in text.splitlines():
        match = re.match(r'Client\s+(\d+)\s+:\s+"([^"]+)" \[Kernel', line)
        if line.startswith('Client'):
            client, name = (int(match[1]), match[2]) if match else (None, None)
        port = re.match(r'\s+Port\s+(\d+)\s+:\s+"([^"]+)" \(([^)]+)\)', line)
        if client is not None and name in names and port and 'R' in port[3] and 'e' in port[3]:
            result.append({'client': client, 'port': int(port[1]), 'name': name, 'port_name': port[2]})
    return result


def clients_present(names,text=None):
    """Detect vendor sequencer clients before sharing their hardware protocol."""
    if not names:return False
    text=(ASOUND_ROOT/'seq/clients').read_text() if text is None else text
    return any(match and match[1] in names for line in text.splitlines()
               if (match:=re.match(r'Client\s+\d+\s+:\s+"([^"]+)" \[User',line)))


class Sequencer:
    def __init__(self, name='TSMA Pedal Check',port_name='Pedal diagnostics'):
        self.lib = lib = C.CDLL('libasound.so.2')
        self.handle = C.c_void_p()
        self.decoder = C.c_void_p(); self.encoder = C.c_void_p()
        self.subscribed = set()
        self.outputs = set()
        self.closed = False
        signatures = {
            'snd_seq_open': ([C.POINTER(C.c_void_p), C.c_char_p, C.c_int, C.c_int], C.c_int),
            'snd_seq_close': ([C.c_void_p], C.c_int),
            'snd_seq_set_client_name': ([C.c_void_p, C.c_char_p], C.c_int),
            'snd_seq_client_id': ([C.c_void_p], C.c_int),
            'snd_seq_create_simple_port': ([C.c_void_p, C.c_char_p, C.c_uint, C.c_uint], C.c_int),
            'snd_seq_connect_from': ([C.c_void_p, C.c_int, C.c_int, C.c_int], C.c_int),
            'snd_seq_connect_to': ([C.c_void_p, C.c_int, C.c_int, C.c_int], C.c_int),
            'snd_seq_drop_input': ([C.c_void_p], C.c_int),
            'snd_seq_event_input': ([C.c_void_p, C.POINTER(C.c_void_p)], C.c_int),
            'snd_seq_event_output_direct': ([C.c_void_p, C.c_void_p], C.c_int),
            'snd_midi_event_new': ([C.c_size_t, C.POINTER(C.c_void_p)], C.c_int),
            'snd_midi_event_free': ([C.c_void_p], None),
            'snd_midi_event_no_status': ([C.c_void_p, C.c_int], None),
            'snd_midi_event_reset_encode': ([C.c_void_p], None),
            'snd_midi_event_decode': ([C.c_void_p, C.c_void_p, C.c_long, C.c_void_p], C.c_long),
            'snd_midi_event_encode': ([C.c_void_p, C.c_void_p, C.c_long, C.c_void_p], C.c_long),
            'snd_strerror': ([C.c_int], C.c_char_p),
        }
        for key, (args, result) in signatures.items():
            fn = getattr(lib, key); fn.argtypes = args; fn.restype = result
        try:
            self.check(lib.snd_seq_open(C.byref(self.handle), b'default', 3, 1))
            self.check(lib.snd_seq_set_client_name(self.handle, name.encode()))
            self.client = self.check(lib.snd_seq_client_id(self.handle))
            self.port = self.check(lib.snd_seq_create_simple_port(self.handle, port_name.encode(), 1 | 2 | 32 | 64, 1 << 20))
            self.check(lib.snd_midi_event_new(65536, C.byref(self.decoder)))
            self.check(lib.snd_midi_event_new(65536, C.byref(self.encoder)))
            lib.snd_midi_event_no_status(self.decoder, 1)
        except Exception:
            self.close(); raise

    def check(self, result):
        if result < 0: raise OSError(-result, self.lib.snd_strerror(result).decode())
        return result

    def connect(self, source):
        pair = source['client'], source['port']
        rc = self.lib.snd_seq_connect_from(self.handle, self.port, *pair)
        if rc not in (0, -errno.EBUSY): self.check(rc)
        self.subscribed.add(pair)

    def pending(self):
        result = []
        for _ in range(256):
            event = C.c_void_p()
            rc = self.lib.snd_seq_event_input(self.handle, C.byref(event))
            if rc in (-errno.EAGAIN, -errno.EINTR): break
            self.check(rc)
            header = C.string_at(event, 16)
            raw = C.create_string_buffer(65536)
            length = self.lib.snd_midi_event_decode(self.decoder, raw, len(raw), event)
            if length > 0: result.append(((header[12], header[13]), raw.raw[:length]))
        return result

    def discard_pending(self):
        """Discard only this client's stale replies before a new transaction."""
        self.check(self.lib.snd_seq_drop_input(self.handle))

    def send(self, target, data):
        if not data or data[0] != 0xF0 or data[-1] != 0xF7: raise ValueError('Only complete configuration SysEx is accepted.')
        self._send_midi(target,data)

    def send_program(self,target,bank,program):
        if type(bank) is not int or type(program) is not int or not 0<=bank<=127 or not 0<=program<=127:
            raise ValueError('Bank and program must be MIDI values 0..127.')
        for data in (bytes((0xb0,0,0)),bytes((0xb0,32,bank)),bytes((0xc0,program))):self._send_midi(target,data)

    def send_clock(self, target, message):
        if message not in (0xF8,0xFA,0xFC):raise ValueError('Only MIDI clock/start/stop is accepted.')
        self._send_midi(target,bytes([message]))

    def application_input(self,pid,port_name):
        """Resolve the input of our owned application, without global subscriptions."""
        lib=self.lib;pointer=C.c_void_p
        signatures={
            'snd_seq_client_info_malloc':([C.POINTER(pointer)],C.c_int),
            'snd_seq_client_info_free':([pointer],None),
            'snd_seq_client_info_set_client':([pointer,C.c_int],None),
            'snd_seq_query_next_client':([pointer,pointer],C.c_int),
            'snd_seq_client_info_get_client':([pointer],C.c_int),
            'snd_seq_client_info_get_pid':([pointer],C.c_int),
            'snd_seq_port_info_malloc':([C.POINTER(pointer)],C.c_int),
            'snd_seq_port_info_free':([pointer],None),
            'snd_seq_port_info_set_client':([pointer,C.c_int],None),
            'snd_seq_port_info_set_port':([pointer,C.c_int],None),
            'snd_seq_query_next_port':([pointer,pointer],C.c_int),
            'snd_seq_port_info_get_name':([pointer],C.c_char_p),
            'snd_seq_port_info_get_capability':([pointer],C.c_uint),
            'snd_seq_port_info_get_port':([pointer],C.c_int),
        }
        for name,(args,result) in signatures.items():
            function=getattr(lib,name);function.argtypes=args;function.restype=result
        client=pointer();port=pointer();self.check(lib.snd_seq_client_info_malloc(C.byref(client)))
        try:
            self.check(lib.snd_seq_port_info_malloc(C.byref(port)));lib.snd_seq_client_info_set_client(client,-1)
            while lib.snd_seq_query_next_client(self.handle,client)>=0:
                if lib.snd_seq_client_info_get_pid(client)!=pid:continue
                number=lib.snd_seq_client_info_get_client(client);lib.snd_seq_port_info_set_client(port,number);lib.snd_seq_port_info_set_port(port,-1)
                while lib.snd_seq_query_next_port(self.handle,port)>=0:
                    if lib.snd_seq_port_info_get_name(port).decode()==port_name and lib.snd_seq_port_info_get_capability(port)&2:
                        return dict(client=number,port=lib.snd_seq_port_info_get_port(port))
        finally:
            if port:lib.snd_seq_port_info_free(port)
            lib.snd_seq_client_info_free(client)
        raise OSError('Porta MIDI dell’editor non disponibile')

    def send_control(self,target,controller,value,channel=0,subscribe=True):
        if any(type(v) is not int for v in (controller,value,channel)) or not 0<=controller<=127 or not 0<=value<=127 or not 0<=channel<=15:
            raise ValueError('Controller MIDI non valido')
        self._send_midi(target,bytes((0xb0+channel,controller,value)),subscribe=subscribe)

    def _send_midi(self, target, data,subscribe=True):
        pair = target['client'], target['port']
        if subscribe and pair not in self.outputs:
            # A subscription activates the kernel's USB-MIDI output stream.
            self.check(self.lib.snd_seq_connect_to(self.handle, self.port, *pair))
            self.outputs.add(pair)
        raw = C.create_string_buffer(bytes(data))
        event = C.create_string_buffer(64)
        self.lib.snd_midi_event_reset_encode(self.encoder)
        count = self.lib.snd_midi_event_encode(self.encoder, raw, len(data), event)
        self.check(count)
        if count != len(data): raise ValueError('Incomplete MIDI configuration event.')
        event[3] = bytes([253])  # direct queue
        event[12] = bytes([self.client]); event[13] = bytes([self.port])
        event[14] = bytes([target['client']]); event[15] = bytes([target['port']])
        self.check(self.lib.snd_seq_event_output_direct(self.handle, event))

    def close(self):
        if self.closed: return
        self.closed = True
        for codec in (self.decoder, self.encoder):
            if codec: self.lib.snd_midi_event_free(codec)
        if self.handle: self.lib.snd_seq_close(self.handle)

    def __enter__(self): return self
    def __exit__(self, *_): self.close()


class MidiFrames:
    """ALSA may split SysEx at arbitrary byte boundaries."""
    def __init__(self):self.buffer=bytearray()
    def feed(self,raw):
        if raw and raw[0]==0xf0:self.buffer.clear()
        if not self.buffer and (not raw or raw[0]!=0xf0):return [raw]
        if raw and (0x80<=raw[0]<0xf0 or raw[0]>=0xf8):return [raw]
        self.buffer.extend(raw)
        if len(self.buffer)>65536:self.buffer.clear();raise ValueError('Risposta Zoom troppo lunga')
        if self.buffer and self.buffer[-1]==0xf7:
            frame=bytes(self.buffer);self.buffer.clear();return [frame]
        return []
