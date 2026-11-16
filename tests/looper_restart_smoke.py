"""Real audio regression: restart emits the loop beginning, respecting MIDI bars.

Run inside the runtime with an existing JACK server. Uses a separate engine,
private clock and test ports; never connects to hardware or the active kit.
"""
import array,ctypes as C,math,socket,subprocess,tempfile,threading,time,wave
from pathlib import Path
from controls import transition
from osc import encode,decode
from alsa_midi import Sequencer
from looper_sync import DrumClock,configuration,processing_lead_ns
from hardware import ASOUND_ROOT

jack=C.CDLL('libjack.so.0')
callback=C.CFUNCTYPE(C.c_int,C.c_uint,C.c_void_p)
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
client=jack.jack_client_open(b'FXKit_Restart_Probe',1,None)
assert client
port=jack.jack_port_register(client,b'in',b'32 bit float mono audio',1,0)
chunks=[]
@callback
def process(frames,_):
 chunks.append((time.monotonic(),C.string_at(jack.jack_port_get_buffer(port,frames),frames*4)))
 return 0
jack.jack_set_process_callback(client,process,None);jack.jack_activate(client)
udp=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);udp.bind(('127.0.0.1',0));udp.settimeout(.4)
url=f'osc.udp://127.0.0.1:{udp.getsockname()[1]}/'
reserve=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);reserve.bind(('127.0.0.1',0));osc_port=reserve.getsockname()[1];reserve.close()
engine=subprocess.Popen(['sooperlooper','-j','FXKit_Restart_Test','-p',str(osc_port),'-l','1','-c','1','-t','20','-D','no'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
clock=None;stop=threading.Event()
def send(path,*args):udp.sendto(encode(path,*args),('127.0.0.1',osc_port))
def get(name):
 send('/sl/0/get',name,url,'/probe')
 while True:
  path,args=decode(udp.recv(65536))
  if path=='/probe' and args[1]==name:return args[2]
def wait_state(state):
 end=time.monotonic()+4
 while time.monotonic()<end:
  try:
   if int(get('state'))==state:return
  except socket.timeout:pass
  time.sleep(.01)
 raise AssertionError(('state',state))
def press():
 for command in transition('pause',int(get('state')),get('loop_len'))[0]:send('/sl/0/hit',command)
def samples():
 out=array.array('f')
 for _,raw in list(chunks):out.frombytes(raw)
 return out
try:
 wait_state(0)
 with tempfile.TemporaryDirectory() as directory:
  audio=Path(directory)/'loop.wav'
  signal=array.array('h',(round(20000*math.sin(2*math.pi*(440 if i<12000 else 880)*i/48000)) for i in range(96000)))
  with wave.open(str(audio),'wb') as stream:
   stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(48000);stream.writeframes(signal.tobytes())
  send('/sl/0/load_loop',str(audio),url,'/error');time.sleep(.2)
  send('/sl/0/set','dry',0.);send('/sl/0/set','wet',1.)
  send('/sl/0/hit','trigger');wait_state(4)
  assert jack.jack_connect(client,b'FXKit_Restart_Test:common_out_1',jack.jack_port_name(port))==0
  time.sleep(.65);press();wait_state(14);time.sleep(.1)
  chunks.clear();press();wait_state(4);time.sleep(.12)
  data=samples();start=next(i for i,x in enumerate(data) if abs(x)>.03)
  data=data[start:start+3840]
  crossings=sum(a<=0<b for a,b in zip(data,data[1:]));frequency=crossings*48000/len(data)
  assert 400<frequency<480,('restart head frequency',frequency)
  # Quantized restart: send the same MIDI clock/config used by Battery.
  send('/sl/0/hit','pause_on');wait_state(14)
  for path,args in configuration(True,120,4,True):send(path,*args)
  import gi
  gi.require_version('Gst','1.0')
  from gi.repository import Gst
  from types import SimpleNamespace
  Gst.init(None)
  pipeline=Gst.parse_launch('audiotestsrc is-live=true wave=silence ! fakesink sync=true')
  pipeline.set_state(Gst.State.PLAYING)
  player=SimpleNamespace(player=pipeline,playing_selection={'bars':1,'intro':0},
      pcm=bytes(88200),_intro_frames=0,_start_offset=0)
  clock=DrumClock(player,4,'FXKit_Restart_Test');clock.start()
  time.sleep(2.6);chunks.clear()
  clock.at_next_bar(lambda:send('/sl/0/hit','trigger'))
  time.sleep(.6)
  assert max(map(abs,samples()),default=0)<.001,'Audio resumed before sync boundary'
  wait_state(4);time.sleep(.12)
  onset=next(at for at,raw in list(chunks) if max(map(abs,array.array('f',raw)),default=0)>.03)
  ok,position=pipeline.query_position(Gst.Format.TIME)
  boundary=time.monotonic()-position/Gst.SECOND+4
  assert abs(onset-boundary)<max(.03,3*processing_lead_ns()/1e9),('restart boundary error',onset-boundary)
  data=samples();start=next(i for i,x in enumerate(data) if abs(x)>.03);data=data[start:start+3840]
  frequency=sum(a<=0<b for a,b in zip(data,data[1:]))*48000/len(data)
  assert 400<frequency<480,('quantized restart head',frequency)
  # Starting Battery must honor every configured intro bar before restart.
  for intro_bars in (1,2):
   clock.stop();pipeline.set_state(Gst.State.NULL)
   for path,args in configuration(False,120,4,False):send(path,*args)
   send('/sl/0/hit','pause_on');wait_state(14);time.sleep(.1)
   for path,args in configuration(True,120,4,True):send(path,*args)
   pipeline=Gst.parse_launch('audiotestsrc is-live=true wave=silence ! fakesink sync=true')
   pipeline.set_state(Gst.State.PLAYING)
   player=SimpleNamespace(player=pipeline,playing_selection={'bars':1,'intro':intro_bars},
       pcm=bytes(88200),_intro_frames=intro_bars*88200,_start_offset=0)
   clock=DrumClock(player,4,'FXKit_Restart_Test')
   chunks.clear();clock.at_next_bar(lambda:send('/sl/0/hit','trigger'));clock.start()
   time.sleep(intro_bars*2-.15)
   assert max(map(abs,samples()),default=0)<.001,('Loop entered during intro',intro_bars)
   wait_state(4);time.sleep(.12)
   onset=next(at for at,raw in list(chunks) if max(map(abs,array.array('f',raw)),default=0)>.03)
   ok,position=pipeline.query_position(Gst.Format.TIME)
   boundary=time.monotonic()-position/Gst.SECOND+intro_bars*2
   assert abs(onset-boundary)<max(.03,3*processing_lead_ns()/1e9),('intro boundary error',intro_bars,onset-boundary)
   data=samples();start=next(i for i,x in enumerate(data) if abs(x)>.03);data=data[start:start+3840]
   frequency=sum(a<=0<b for a,b in zip(data,data[1:]))*48000/len(data)
   assert 400<frequency<480,('intro restart head',intro_bars,frequency)
  print('PASS: clean restart, MIDI sync, and full 1/2-bar intro before loop entry')
finally:
 stop.set()
 if clock:clock.stop();pipeline.set_state(Gst.State.NULL)
 engine.terminate();engine.wait(timeout=5);jack.jack_client_close(client);udp.close()
