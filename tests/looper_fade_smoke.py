"""Capture fade endings on a private JACK dummy server, without hardware ports."""
import array
import ctypes as C
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import wave

BASE=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(BASE/'runtime'),str(BASE/'apps/sonicmaster-kit/bin')]
from osc import encode,decode


def main():
 with tempfile.TemporaryDirectory(prefix='fx-kit-fade-') as directory:
  root=Path(directory);(root/'config').mkdir();(root/'log').mkdir();(root/'state').mkdir()
  server='fade_probe_'+str(os.getpid())
  reserve=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
  reserve.bind(('127.0.0.1',0));port=reserve.getsockname()[1];reserve.close()
  (root/'config/kit.json').write_text(json.dumps(dict(osc_port=port,jack_client='FadeProbe',channels=1,loop_seconds=10)))
  os.environ.update(FX_KIT_ROOT=str(root),FX_KIT_APP='sonicmaster-kit',XDG_RUNTIME_DIR=str(root),XDG_CONFIG_HOME=str(root),JACK_DEFAULT_SERVER=server)
  import looper_service
  looper_service.RUNTIME.mkdir()
  looper_service.DRUM_SETTINGS.parent.mkdir(exist_ok=True)
  looper_service.DRUM_SETTINGS.write_text('{"stop_fade_seconds":0.3,"quantized":false}')
  jack=C.CDLL('libjack.so.0');callback=C.CFUNCTYPE(C.c_int,C.c_uint,C.c_void_p)
  for name,args,result in (
   ('jack_client_open',[C.c_char_p,C.c_uint,C.c_void_p],C.c_void_p),
   ('jack_port_register',[C.c_void_p,C.c_char_p,C.c_char_p,C.c_ulong,C.c_ulong],C.c_void_p),
   ('jack_port_get_buffer',[C.c_void_p,C.c_uint],C.c_void_p),
   ('jack_port_name',[C.c_void_p],C.c_char_p),
   ('jack_set_process_callback',[C.c_void_p,callback,C.c_void_p],C.c_int),
   ('jack_activate',[C.c_void_p],C.c_int),
   ('jack_connect',[C.c_void_p,C.c_char_p,C.c_char_p],C.c_int),
   ('jack_client_close',[C.c_void_p],C.c_int)):
   fn=getattr(jack,name);fn.argtypes=args;fn.restype=result
  client=None;engine=None;kit=None
  with (root/'jack.log').open('w') as log:
   backend=subprocess.Popen(['jackd','-r','-n',server,'-d','dummy','-r','48000','-p','256'],stdout=log,stderr=log)
   try:
    deadline=time.monotonic()+5
    while time.monotonic()<deadline:
     client=jack.jack_client_open(b'FadeCapture',5,None,C.c_char_p(server.encode()))
     if client:break
     time.sleep(.1)
    assert client,'Private JACK did not start'
    capture=jack.jack_port_register(client,b'in',b'32 bit float mono audio',1,0)
    chunks=[]
    @callback
    def process(frames,_):
     chunks.append((time.monotonic(),C.string_at(jack.jack_port_get_buffer(capture,frames),frames*4)))
     return 0
    jack.jack_set_process_callback(client,process,None);jack.jack_activate(client)
    engine=subprocess.Popen(['sooperlooper','-S',server,'-j','FadeProbe','-p',str(port),'-l','1','-c','1','-t','10','-D','no'],stdout=log,stderr=log)
    kit=looper_service.Kit()
    def pump(seconds):
     deadline=time.monotonic()+seconds
     while time.monotonic()<deadline:
      kit.receive();kit.poll_stop_fade();time.sleep(.002)
    def wait_state(state):
     deadline=time.monotonic()+3
     while time.monotonic()<deadline:
      kit.send('/sl/0/get','state',kit.url,'/update');pump(.02)
      if kit.state==state:return
     raise AssertionError(('engine state',state,kit.state))
    wait_state(0);kit.setup();pump(.15)
    assert jack.jack_connect(client,b'FadeProbe:common_out_1',jack.jack_port_name(capture))==0
    audio=root/'tone.wav'
    signal=array.array('h',(round(16000*math.sin(2*math.pi*440*i/48000)) for i in range(48000)))
    with wave.open(str(audio),'wb') as stream:
     stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(48000);stream.writeframes(signal.tobytes())
    for mode in ('free','quantized','midi-clock-stopped'):
     quantized=mode!='free'
     for action in ('stop','clear'):
      kit.send('/sl/0/load_loop',str(audio),kit.url,'/error');pump(.1)
      kit.send('/set','sync_source',-2. if mode=='midi-clock-stopped' else -3.);kit.send('/set','tempo',120.)
      kit.send('/sl/0/set','quantize',float(quantized))
      kit.send('/sl/0/set','mute_quantized',float(quantized))
      kit.hit('trigger');wait_state(4);pump(.15)
      chunks.clear();kit.action(action)
      ending=kit.stop_fade.started+kit.stop_fade.seconds
      pump(1.3)
      # Allow two JACK periods for the last fade buffer to reach the capture.
      tail=[abs(x) for at,raw in chunks if at>ending+.04 for x in array.array('f',raw)]
      peak=max(tail,default=0)
      assert peak<.001,(action,quantized,'audible loop after fade',peak)
      if mode=='midi-clock-stopped':
       kit.send('/set','sync_source',-3.);pump(2.)
      assert kit.fade_completion is None,('missing stop confirmation',mode,action)
      assert kit.state==(0 if action=='clear' else 14),(action,kit.state)
      if action=='stop':
       kit.hit('trigger');wait_state(4);chunks.clear();pump(.1)
       restart_peak=max(abs(x) for _,raw in chunks for x in array.array('f',raw))
       assert restart_peak>.2,('restart volume not restored',restart_peak)
      print(f'PASS: {action}, mode={mode}, silent tail peak={peak:.6f}',flush=True)
   finally:
    if engine:
     engine.terminate();engine.wait(timeout=5)
    if kit:
     kit.selector.close();kit.control.close();kit.udp.close();kit.log.close()
    if client:jack.jack_client_close(client)
    backend.terminate();backend.wait(timeout=5)


if __name__=='__main__':main()
