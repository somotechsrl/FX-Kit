"""Real JACK tones verify PLAY exclusivity, pre-mute tuning and cleanup."""
import ctypes as C,json,math,os,select,signal,subprocess,sys,tempfile,time
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
from jack_graph import JackGraph
from tonelib_inputs import update_controls
with tempfile.TemporaryDirectory(prefix='fx-tuner-test-') as directory:
 root=Path(directory);(root/'config').mkdir();(root/'config/kit.json').write_bytes((ROOT/'apps/tlzoom-kit/config/kit.json').read_bytes())
 os.environ.update(FX_KIT_APP='tlzoom-kit',FX_KIT_ROOT=str(root),XDG_CONFIG_HOME=str(root/'settings'),JACK_DEFAULT_SERVER='tuner-'+str(os.getpid()))
 log=(root/'log').open('w');jack=subprocess.Popen(['jackd','--no-realtime','-n',os.environ['JACK_DEFAULT_SERVER'],'-d','dummy','-r','48000','-p','256','-w','5333'],stdout=log,stderr=log)
 source=ardour=worker=None
 try:
  time.sleep(.7);source=JackGraph('TunerSignal');ardour=JackGraph('ardour')
  lib=source.lib;ptr=C.c_void_p;callback_type=C.CFUNCTYPE(C.c_int,C.c_uint,ptr)
  lib.jack_port_register.argtypes=[ptr,C.c_char_p,C.c_char_p,C.c_ulong,C.c_ulong];lib.jack_port_register.restype=ptr
  lib.jack_port_get_buffer.argtypes=[ptr,C.c_uint];lib.jack_port_get_buffer.restype=ptr
  lib.jack_activate.argtypes=[ptr]
  outputs=[lib.jack_port_register(source.client,name,b'32 bit float mono audio',2,0) for name in (b'guitar',b'mic')]
  # The fake Ardour input ports exist solely to describe each hardware source.
  ardour.lib.jack_port_register.argtypes=lib.jack_port_register.argtypes;ardour.lib.jack_port_register.restype=ptr
  for name in (b'Guitar/audio_in 1',b'Mic/audio_in 1'):ardour.lib.jack_port_register(ardour.client,name,b'32 bit float mono audio',1,0)
  ardour.lib.jack_activate.argtypes=[ptr];ardour.lib.jack_activate(ardour.client)
  position=0
  @callback_type
  def produce(frames,_):
   global position
   t=(position+np.arange(frames))/48000
   for port,frequency in zip(outputs,(110.,440.)):
    signal=.1*(np.sin(2*np.pi*frequency*t)+.25*np.sin(4*np.pi*frequency*t))
    audio=signal.astype(np.float32)
    C.memmove(lib.jack_port_get_buffer(port,frames),audio.ctypes.data,frames*4)
   position+=frames;return 0
  lib.jack_set_process_callback.argtypes=[ptr,callback_type,ptr];lib.jack_set_process_callback(source.client,produce,None);lib.jack_activate(source.client)
  for a,b in ((b'TunerSignal:guitar',b'ardour:Guitar/audio_in 1'),(b'TunerSignal:mic',b'ardour:Mic/audio_in 1')):assert lib.jack_connect(source.client,a,b)==0
  update_controls({'solo':'ardour:Guitar','muted_tracks':['Guitar','Mic']})
  worker=subprocess.Popen([sys.executable,str(ROOT/'runtime/tuner_service.py')],stdout=subprocess.PIPE,stderr=log,text=True)
  def wait(check):
   end=time.monotonic()+6;state=None
   while time.monotonic()<end:
    if select.select([worker.stdout],[],[],.2)[0]:
     line=worker.stdout.readline()
     if not line:raise AssertionError(('worker stopped',worker.poll(),(root/'log').read_text()))
     state=json.loads(line)
     if check(state):return state
   raise AssertionError(('timeout',state,(root/'log').read_text()[-1500:]))
  state=wait(lambda s:s.get('pitch') and abs(s['pitch']['frequency']-110)<.3)
  assert (state['pitch']['note'],state['pitch']['octave'])==('A',2)
  ports=source.read();inputs=[(name,data) for name,data in ports.items() if name.startswith('FXKit_Tuner:')]
  assert len(inputs)==2 and all(data['connections']==['TunerSignal:guitar'] for name,data in inputs),inputs
  update_controls({'solo':None});wait(lambda s:not s.get('selected') and s.get('pitch') is None)
  ports=source.read();assert all(not data['connections'] for name,data in ports.items() if name.startswith('FXKit_Tuner:'))
  update_controls({'solo':'ardour:Mic'});state=wait(lambda s:s.get('pitch') and abs(s['pitch']['frequency']-440)<.5)
  assert state['pitch']['octave']==4
  worker.terminate();worker.wait(timeout=3);worker=None
  assert not any(name.startswith('FXKit_Tuner:') for name in source.read())
  print('Tuner audio: 110/440 Hz, muted Ardour inputs, one PLAY source, no PLAY means silence, switching and JACK cleanup OK')
 finally:
  if worker and worker.poll() is None:worker.terminate();worker.wait(timeout=3)
  if source:source.close()
  if ardour:ardour.close()
  jack.terminate();jack.wait(timeout=4)
