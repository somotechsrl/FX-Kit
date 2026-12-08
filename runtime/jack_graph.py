"""Shared JACK graph access; never starts a JACK server."""
import ctypes as C
import errno
import os
from native_libraries import load,native_jack_notifications


def default_driver_is_dummy():
    if os.environ.get('FX_KIT_ISOLATED_JACK'):return True
    if os.environ.get('JACK_DEFAULT_SERVER', 'default') != 'default':
        return False
    try:
        import dbus
    except ImportError:
        return False
    try:
        bus = dbus.SessionBus()
        owner = bus.get_name_owner('org.jackaudio.service')
        controller = bus.get_object(owner, '/org/jackaudio/Controller', introspect=False)
        if not controller.IsStarted(dbus_interface='org.jackaudio.JackControl', timeout=1):
            return False
        _, _, driver = controller.GetParameterValue(
            ['engine', 'driver'], dbus_interface='org.jackaudio.Configure', timeout=1)
        return driver == 'dummy'
    except dbus.DBusException:
        return False

def audio_connection_pairs(value):
    if not isinstance(value, list) or not 1 <= len(value) <= 2:
        raise ValueError('Porte audio non valide')
    pairs = []
    for pair in value:
        if not isinstance(pair, list) or len(pair) != 2 or not all(
                isinstance(name, str) and name and '\0' not in name for name in pair):
            raise ValueError('Porte audio non valide')
        if pair not in pairs:
            pairs.append(pair)
    return pairs


class JackGraph:
    def __init__(self, name="SonicMaster_Routing"):
        self.lib = lib = load('jack')
        ptr, array = C.c_void_p, C.POINTER(C.c_char_p)
        signatures = {
            'jack_client_open': ([C.c_char_p, C.c_int, C.POINTER(C.c_int)], ptr),
            'jack_client_close': ([ptr], C.c_int),
            'jack_get_buffer_size': ([ptr], C.c_uint),
            'jack_get_sample_rate': ([ptr], C.c_uint),
            'jack_get_ports': ([ptr, C.c_char_p, C.c_char_p, C.c_ulong], array),
            'jack_port_by_name': ([ptr, C.c_char_p], ptr),
            'jack_port_flags': ([ptr], C.c_int),
            'jack_port_type': ([ptr], C.c_char_p),
            'jack_port_get_all_connections': ([ptr, ptr], array),
            'jack_connect': ([ptr, C.c_char_p, C.c_char_p], C.c_int),
            'jack_disconnect': ([ptr, C.c_char_p, C.c_char_p], C.c_int),
            'jack_free': ([ptr], None),
        }
        for symbol, (args, result) in signatures.items():
            fn = getattr(lib, symbol); fn.argtypes = args; fn.restype = result
        self._native_context=None;self._alive=True
        if native_jack_notifications():
            from output_engine import NativeGraphContext
            self._native_context=NativeGraphContext(name)
            self.client=self._native_context.client
        else:
            status = C.c_int()
            self.client = lib.jack_client_open(name.encode(), 1, C.byref(status))
            if not self.client:raise OSError('JACK non disponibile')
            callback_type = C.CFUNCTYPE(None, ptr)
            self.shutdown = callback_type(lambda _: setattr(self, '_alive', False))
            lib.jack_on_shutdown.argtypes = [ptr, callback_type, ptr]
            lib.jack_on_shutdown(self.client, self.shutdown, None)
        self.dummy = default_driver_is_dummy()

    @property
    def alive(self):return self._native_context.alive if self._native_context else self._alive

    def strings(self, pointer):
        result = []
        if pointer:
            try:
                i = 0
                while pointer[i]:
                    result.append(pointer[i].decode()); i += 1
            finally:
                self.lib.jack_free(C.cast(pointer, C.c_void_p))
        return result

    def timing(self):
        return dict(buffer_frames=self.lib.jack_get_buffer_size(self.client),
                    sample_rate=self.lib.jack_get_sample_rate(self.client))

    def read(self):
        result = {}
        for name in self.strings(self.lib.jack_get_ports(self.client, None, None, 0)):
            port = self.lib.jack_port_by_name(self.client, name.encode())
            if port:
                flags=self.lib.jack_port_flags(port)
                result[name] = {'audio':self.lib.jack_port_type(port)==b'32 bit float mono audio','output':bool(flags&2),'physical':bool(flags&4), 'connections':self.strings(self.lib.jack_port_get_all_connections(self.client, port))}
                if self.dummy and name.startswith('system:'):
                    result[name]['dummy'] = True
        return result

    def set_audio_connections(self, pairs, enabled):
        ports = self.read()
        pending = []
        for source, target in pairs:
            send = ports.get(source, {})
            receive = ports.get(target, {})
            if not (send.get('audio') and send['output'] and
                    receive.get('audio') and not receive['output']):
                raise ValueError('Porte audio non disponibili')
            if (target in send['connections']) != enabled:
                pending.append((source.encode(), target.encode()))

        connect, disconnect = self.lib.jack_connect, self.lib.jack_disconnect
        operation, undo = (connect, disconnect) if enabled else (disconnect, connect)
        completed = []
        for source, target in pending:
            result = operation(self.client, source, target)
            if result == 0:
                completed.append((source, target))
            elif not (enabled and result == errno.EEXIST):
                for send, receive in reversed(completed):
                    undo(self.client, send, receive)
                raise OSError('Impossibile modificare il collegamento JACK')

    def close(self):
        if self.client:
            if self._native_context:self._native_context.close()
            else:self.lib.jack_client_close(self.client)
            self.client=None;self._alive=False
