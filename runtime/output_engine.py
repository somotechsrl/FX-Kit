"""Own the native real-time output stage; no Python runs in its audio callback."""
import ctypes as C
from pathlib import Path
from output_level import OUTPUT_CLIENT


class OutputEngine:
    def __init__(self,library,name=OUTPUT_CLIENT):
        self.lib=lib=C.CDLL(str(library));ptr=C.c_void_p
        signatures={'fx_output_open':([C.c_char_p],ptr),'fx_output_alive':([ptr],C.c_int),
                    'fx_output_gain':([ptr,C.c_float,C.c_int],None),'fx_output_peaks':([ptr,C.POINTER(C.c_float)],None),
                    'fx_output_close':([ptr],None)}
        for symbol,(args,result) in signatures.items():
            fn=getattr(lib,symbol);fn.argtypes=args;fn.restype=result
        self.handle=lib.fx_output_open(name.encode())
        if not self.handle:raise OSError('Impossibile avviare il controllo volume JACK')
    @property
    def alive(self):return bool(self.lib.fx_output_alive(self.handle))
    def gain(self,value,reset=False):self.lib.fx_output_gain(self.handle,value,int(reset))
    def peaks(self):
        values=(C.c_float*2)();self.lib.fx_output_peaks(self.handle,values);return list(values)
    def close(self):
        if self.handle:self.lib.fx_output_close(self.handle);self.handle=None


def library_path():return Path(__file__).with_name('output_gain.so')


class NativeGraphContext:
    """Keep vendor notification callbacks entirely inside the native library."""
    def __init__(self,name):
        self.lib=lib=C.CDLL(str(library_path()));ptr=C.c_void_p
        for symbol,args,result in (('fx_graph_open',[C.c_char_p],ptr),('fx_graph_client',[ptr],ptr),
                                   ('fx_graph_alive',[ptr],C.c_int),('fx_graph_close',[ptr],None)):
            fn=getattr(lib,symbol);fn.argtypes=args;fn.restype=result
        self.handle=lib.fx_graph_open(name.encode())
        if not self.handle:raise OSError('JACK non disponibile')
        self.client=lib.fx_graph_client(self.handle)
    @property
    def alive(self):return bool(self.handle and self.lib.fx_graph_alive(self.handle))
    def close(self):
        if self.handle:self.lib.fx_graph_close(self.handle);self.handle=None
