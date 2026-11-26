"""Shared JACK graph access; never starts a JACK server."""
import ctypes as C

class JackGraph:
    def __init__(self, name="SonicMaster_Routing"):
        self.lib = lib = C.CDLL('libjack.so.0')
        ptr, array = C.c_void_p, C.POINTER(C.c_char_p)
        signatures = {
            'jack_client_open': ([C.c_char_p, C.c_int, C.POINTER(C.c_int)], ptr),
            'jack_client_close': ([ptr], C.c_int),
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
        status = C.c_int()
        self.client = lib.jack_client_open(name.encode(), 1, C.byref(status))
        if not self.client:
            raise OSError('JACK non disponibile')
        self.alive = True
        callback_type = C.CFUNCTYPE(None, ptr)
        self.shutdown = callback_type(lambda _: setattr(self, 'alive', False))
        lib.jack_on_shutdown.argtypes = [ptr, callback_type, ptr]
        lib.jack_on_shutdown(self.client, self.shutdown, None)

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

    def read(self):
        result = {}
        for name in self.strings(self.lib.jack_get_ports(self.client, None, None, 0)):
            port = self.lib.jack_port_by_name(self.client, name.encode())
            if port:
                flags=self.lib.jack_port_flags(port)
                result[name] = {'audio':self.lib.jack_port_type(port)==b'32 bit float mono audio','output':bool(flags&2),'physical':bool(flags&4), 'connections':self.strings(self.lib.jack_port_get_all_connections(self.client, port))}
        return result

    def close(self):
        self.lib.jack_client_close(self.client)
