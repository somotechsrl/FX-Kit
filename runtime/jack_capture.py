"""Reusable read-only JACK capture; analysis never runs in the audio callback."""
from collections import deque
import ctypes as C
import numpy as np
from jack_graph import JackGraph


class JackCapture:
    def __init__(self,name,channels=2,window=8192):
        self.graph=JackGraph(name);self.window=window;self.chunks=deque(maxlen=1024)
        self.ports=[];self.last_routes=None
        lib=self.graph.lib;ptr=C.c_void_p
        signatures={
            'jack_port_register':([ptr,C.c_char_p,C.c_char_p,C.c_ulong,C.c_ulong],ptr),
            'jack_port_get_buffer':([ptr,C.c_uint],ptr),
            'jack_port_name':([ptr],C.c_char_p),
            'jack_get_sample_rate':([ptr],C.c_uint),
            'jack_activate':([ptr],C.c_int),'jack_deactivate':([ptr],C.c_int)}
        for symbol,(args,result) in signatures.items():
            fn=getattr(lib,symbol);fn.argtypes=args;fn.restype=result
        self.rate=lib.jack_get_sample_rate(self.graph.client)
        self.window=max(window,1<<int(np.ceil(np.log2(self.rate/35*4))))
        try:
            for channel in range(channels):
                port=lib.jack_port_register(self.graph.client,f'input_{channel+1}'.encode(),b'32 bit float mono audio',1,0)
                if not port:raise OSError('Impossibile creare l’ingresso del tuner')
                self.ports.append(port)
            callback_type=C.CFUNCTYPE(C.c_int,C.c_uint,ptr)
            def capture(frames,_):
                block=np.empty((frames,channels),dtype=np.float32)
                for channel,port in enumerate(self.ports):
                    buffer=lib.jack_port_get_buffer(port,frames)
                    block[:,channel]=np.ctypeslib.as_array((C.c_float*frames).from_address(buffer))
                self.chunks.append(block);return 0
            self.callback=callback_type(capture)
            lib.jack_set_process_callback.argtypes=[ptr,callback_type,ptr]
            lib.jack_set_process_callback(self.graph.client,self.callback,None)
            if lib.jack_activate(self.graph.client):raise OSError('Avvio audio tuner non riuscito')
        except Exception:self.close();raise
    def route(self,sources,ports):
        wanted=tuple(tuple(sorted(channel)) for channel in sources)
        changed=wanted!=self.last_routes
        for port,channel in zip(self.ports,wanted):
            name=self.graph.lib.jack_port_name(port).decode()
            existing=ports.get(name,{}).get('connections',[])
            for source in set(existing)-set(channel):self.graph.lib.jack_disconnect(self.graph.client,source.encode(),name.encode())
            for source in set(channel)-set(existing):self.graph.lib.jack_connect(self.graph.client,source.encode(),name.encode())
        if changed:self.chunks.clear();self.last_routes=wanted
        return changed
    def samples(self):
        chunks=list(self.chunks)
        if not chunks:return None
        kept=[];frames=0
        for chunk in reversed(chunks):
            kept.append(chunk);frames+=len(chunk)
            if frames>=self.window:break
        samples=np.concatenate(kept[::-1],axis=0)[-self.window:]
        if len(samples)<self.window:return None
        # Select the louder channel; summing stereo can cancel an inverted input.
        channel=int(np.argmax(np.mean(samples*samples,axis=0)))
        return samples[:,channel]
    def close(self):
        if self.graph:
            self.graph.lib.jack_deactivate(self.graph.client);self.graph.close();self.graph=None
