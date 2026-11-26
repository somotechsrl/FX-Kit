"""Measure real drum/loop onsets on an isolated JACK server, including a late tail."""
import ctypes as C,json,os,socket,subprocess,sys,tempfile,time,wave
from pathlib import Path
import numpy as np
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE/'runtime'))
with tempfile.TemporaryDirectory(prefix='fx-drift-') as directory:
 root=Path(directory);(root/'config').mkdir()
 config=json.loads((BASE/'apps/tlzoom-kit/config/kit.json').read_text());config.update(instances=1,jack_client=f'DriftLoop_{os.getpid()}',osc_port=32000+os.getpid()%10000)
 (root/'config/kit.json').write_text(json.dumps(config))
 os.environ.update(FX_KIT_APP='tlzoom-kit',FX_KIT_ROOT=str(root),XDG_CONFIG_HOME=str(root/'settings'),JACK_DEFAULT_SERVER=f'drift-{os.getpid()}')
 log=(root/'engines.log').open('w');jack=subprocess.Popen(['jackd','--no-realtime','-n',os.environ['JACK_DEFAULT_SERVER'],'-d','dummy','-r','48000','-p','512'],stdout=log,stderr=log)
 engine=recorder=player=clock=None
 udp=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);udp.bind(('127.0.0.1',0));udp.settimeout(.2)
 from osc import encode,decode
 url=f'osc.udp://127.0.0.1:{udp.getsockname()[1]}/'
 def send(path,*args):udp.sendto(encode(path,*args),('127.0.0.1',config['osc_port']))
 def value(key):
  send('/sl/0/get',key,url,'/probe')
  while True:
   path,args=decode(udp.recv(65536))
   if path=='/probe' and args[1]==key:return args[2]
 try:
  time.sleep(.5)
  import gi
  gi.require_version('Gst','1.0')
  from gi.repository import GLib
  from jack_graph import JackGraph
  import synthetic_drums
  from synthetic_drums import SyntheticDrums,RATE,AUDIO_CLIENT
  from looper_sync import DrumClock,configuration
  engine=subprocess.Popen(['sooperlooper','-j',config['jack_client'],'-p',str(config['osc_port']),'-l','1','-c','2','-t','30','-D','no'],stdout=log,stderr=log)
  deadline=time.monotonic()+8
  while True:
   try:value('state');break
   except socket.timeout:assert time.monotonic()<deadline,'engine did not start'
  recorder=JackGraph('DriftRecorder');lib=recorder.lib;ptr=C.c_void_p
  callback_type=C.CFUNCTYPE(C.c_int,C.c_uint,ptr)
  lib.jack_port_register.argtypes=[ptr,C.c_char_p,C.c_char_p,C.c_ulong,C.c_ulong];lib.jack_port_register.restype=ptr
  lib.jack_port_get_buffer.argtypes=[ptr,C.c_uint];lib.jack_port_get_buffer.restype=ptr
  lib.jack_port_name.argtypes=[ptr];lib.jack_port_name.restype=C.c_char_p
  lib.jack_set_process_callback.argtypes=[ptr,callback_type,ptr];lib.jack_activate.argtypes=[ptr];lib.jack_deactivate.argtypes=[ptr]
  ports=[lib.jack_port_register(recorder.client,name,b'32 bit float mono audio',1,0) for name in (b'drums',b'loop')];chunks=[]
  def capture(frames,_):
   chunks.append(np.stack([np.ctypeslib.as_array((C.c_float*frames).from_address(lib.jack_port_get_buffer(port,frames))).copy() for port in ports],axis=1));return 0
  callback=callback_type(capture);lib.jack_set_process_callback(recorder.client,callback,None);lib.jack_activate(recorder.client)
  # The small positive tail matches recordings quantized through MIDI/JACK periods.
  phrase=6.;tail=.0023125
  audio=np.zeros((round(48000*(phrase+tail)),2),dtype='<i2');audio[:240]=16000
  filename=root/'late-tail.wav'
  with wave.open(str(filename),'wb') as stream:stream.setnchannels(2);stream.setsampwidth(2);stream.setframerate(48000);stream.writeframes(audio.tobytes())
  send('/sl/0/load_loop',str(filename),url,'/error');time.sleep(.2);send('/sl/0/set','mute_quantized',0.);send('/sl/0/hit','pause_on')
  for path,args in configuration(True,160,4,True):send(path,*args)
  send('/sl/0/set','use_common_ins',1.);send('/sl/0/set','use_common_outs',1.)
  pcm=np.zeros((round(RATE*phrase),2),dtype='<f4');pcm[:round(RATE*.005)]=.5
  intro=np.zeros((round(RATE*1.5),2),dtype='<f4')
  synthetic_drums.render=lambda selection:(pcm,intro)
  player=SyntheticDrums();player.db=0
  linked=set()
  def route():
   graph=recorder.read()
   for name,data in graph.items():
    channel=0 if name.startswith(AUDIO_CLIENT+':') else 1 if name.startswith(config['jack_client']+':common_out_') else None
    if channel is not None and data['output']:
     edge=(name,lib.jack_port_name(ports[channel]).decode())
     if edge not in linked:lib.jack_connect(recorder.client,edge[0].encode(),edge[1].encode());linked.add(edge)
   return True
  timer=GLib.timeout_add(5,route);context=GLib.MainContext.default()
  def pump(seconds):
   end=time.monotonic()+seconds
   while time.monotonic()<end:
    while context.pending():context.iteration(False)
    time.sleep(.002)
  completed=[];player.play(player.validate(dict(tempo=160,bars=4,intro=1)),lambda error:completed.append(error),realign=True)
  deadline=time.monotonic()+8
  while not completed:pump(.02);assert time.monotonic()<deadline,'audio did not start'
  assert completed==[''],completed
  clock=DrumClock(player,4,config['jack_client'],lambda armed:send('/set','use_midi_start',float(armed)));clock.start()
  print('clock',player.player.get_clock().get_name(),'loop seconds',value('loop_len'),flush=True)
  cycles=int(os.environ.get('FX_KIT_DRIFT_CYCLES','12'))
  for cycle in range(cycles):pump(phrase);assert not clock.error,clock.error;print('cycle',cycle+1,flush=True)
  clock.stop();clock=None;player.stop();pump(.1)
  captured=np.concatenate(chunks)
  def onsets(channel):
   active=np.abs(captured[:,channel])>.2
   starts=np.flatnonzero(np.diff(active.astype(int),prepend=0)==1)
   return starts[np.r_[True,np.diff(starts)>24000]]/48000
  drum=onsets(0);loop=onsets(1)
  # Match only sustained, post-intro drum starts; ignore the loop-load transient.
  errors=np.array([loop[np.argmin(np.abs(loop-at))]-at for at in drum[1:]])
  print('drum onsets',drum.tolist(),'loop onsets',loop.tolist(),flush=True)
  print('phase errors ms',(errors*1000).tolist(),flush=True)
  assert len(errors)>=cycles-3,(len(errors),cycles)
  assert abs(float(np.mean(errors[-3:])-np.mean(errors[:3])))<.006,'accumulating drum/loop drift'
 finally:
  if clock:clock.stop()
  if player:player.stop()
  if recorder:recorder.lib.jack_deactivate(recorder.client);recorder.close()
  if engine:engine.terminate();engine.wait(timeout=5)
  jack.terminate()
  try:jack.wait(timeout=5)
  except subprocess.TimeoutExpired:jack.kill();jack.wait()
  udp.close();log.close()
