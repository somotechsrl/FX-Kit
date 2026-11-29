"""Real Carla exits must release synchronous JACK without stalling its peers."""
import argparse,ctypes as C,json,os,signal,shutil,subprocess,sys,tempfile,time
import xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
parser=argparse.ArgumentParser();parser.add_argument('--editor',type=Path,default=ROOT/'runtime/carla_editor.py');parser.add_argument('--cycles',type=int,default=4)
parser.add_argument('--all-engines',action='store_true')
args=parser.parse_args()
from native_process import close_process
from jack_graph import JackGraph
with tempfile.TemporaryDirectory(prefix='carla-shutdown-') as directory:
 root=Path(directory);os.environ.update(JACK_DEFAULT_SERVER='carla-switch-'+str(os.getpid()))
 log=(root/'jack.log').open('w+');server=subprocess.Popen(['jackd','--no-realtime','--sync','-n',os.environ['JACK_DEFAULT_SERVER'],'-d','dummy','-r','48000','-p','512','-w','10667'],stdout=log,stderr=log)
 graph=None;editor=None;wm=None;native=[];gaps=[];xruns=[];previous=[None]
 try:
  time.sleep(1)
  graph=JackGraph('LoopContinuityProbe');lib=graph.lib
  process_type=C.CFUNCTYPE(C.c_int,C.c_uint,C.c_void_p)
  @process_type
  def process(frames,_):
   now=time.monotonic()
   if previous[0] is not None:gaps.append(now-previous[0])
   previous[0]=now;return 0
  xrun_type=C.CFUNCTYPE(C.c_int,C.c_void_p)
  @xrun_type
  def xrun(_):xruns.append(time.monotonic());return 0
  lib.jack_set_process_callback.argtypes=[C.c_void_p,process_type,C.c_void_p]
  lib.jack_set_xrun_callback.argtypes=[C.c_void_p,xrun_type,C.c_void_p]
  lib.jack_activate.argtypes=[C.c_void_p]
  assert lib.jack_set_process_callback(graph.client,process,None)==0
  assert lib.jack_set_xrun_callback(graph.client,xrun,None)==0
  lib.jack_port_register.argtypes=[C.c_void_p,C.c_char_p,C.c_char_p,C.c_ulong,C.c_ulong]
  lib.jack_port_register.restype=C.c_void_p
  assert lib.jack_port_register(graph.client,b'loop_input',b'32 bit float mono audio',1,0)
  assert lib.jack_activate(graph.client)==0
  for cycle in range(args.cycles):
   home=root/str(cycle);home.mkdir()
   env=dict(os.environ,HOME=str(home),XDG_CONFIG_HOME=str(home/'.config'),CARLA_CLIENT_NAME='FXKit_Carla',PYTHONPATH=str(ROOT/'runtime'))
   with (home/'editor.log').open('w+') as trace:
    editor=subprocess.Popen([sys.executable,str(args.editor.resolve())],env=env,stdout=trace,stderr=trace)
    deadline=time.monotonic()+12
    while not all(f'FXKit_Carla:audio-out{i}' in graph.read() for i in (1,2)):
     if editor.poll() is not None:raise AssertionError((editor.returncode,(home/'editor.log').read_text()))
     if time.monotonic()>deadline:raise AssertionError(('Carla startup timeout',(home/'editor.log').read_text()))
     time.sleep(.03)
    assert lib.jack_connect(graph.client,b'FXKit_Carla:audio-out1',b'LoopContinuityProbe:loop_input')==0
    time.sleep(.35)
    before=len(gaps);xruns_before=len(xruns)
    editor.send_signal(signal.SIGTERM);editor.wait(timeout=6)
    time.sleep(.7)
    assert editor.returncode==0,(editor.returncode,(home/'editor.log').read_text())
    gap=max(gaps[before:],default=0)
    print(f'Carla shutdown {cycle+1}: maximum peer gap {gap*1000:.2f} ms; xruns {len(xruns)-xruns_before}',flush=True)
    assert gap<.080,('JACK peer stalled during Carla exit',gap)
    assert not any(name.startswith('FXKit_Carla:') for name in graph.read())
    editor=None
  if args.all_engines:
   wm=subprocess.Popen(['openbox','--sm-disable'],stdout=log,stderr=log)
   time.sleep(.3)
   outlets={};native=[]
   for kind in ('gfx','guitarix'):
    home=root/kind;home.mkdir();(home/'.config').mkdir()
    env=dict(os.environ,HOME=str(home),XDG_CONFIG_HOME=str(home/'.config'))
    if kind=='gfx':
     shutil.copytree('/opt/fx-kit/native/gfx-profile/Gadwin',home/'.config/Gadwin')
     cfg=home/'.config/Gadwin/ToneLib GFX/_app.cfg';tree=ET.parse(cfg)
     setup=tree.find("VALUE[@name='audio.device.state']/DEVICESETUP")
     setup.set('deviceType','JACK');setup.set('audioInputDeviceName','system');setup.set('audioOutputDeviceName','system')
     tree.write(cfg,encoding='utf-8',xml_declaration=True)
     command=['ToneLib-GFX'];outlet='JUCEJack:out_1'
    else:
     command=['guitarix','-N','-J','-D','-n','DeviceSwitchGuitarix','-p','19873'];outlet='DeviceSwitchGuitarix:out_0'
    trace=(home/'editor.log').open('w+')
    engine=subprocess.Popen(command,env=env,stdout=trace,stderr=trace)
    native.append((engine,trace));outlets[kind]=outlet
    deadline=time.monotonic()+15
    while outlet not in graph.read():
     if engine.poll() is not None:raise AssertionError((command,engine.returncode,(home/'editor.log').read_text()))
     if time.monotonic()>deadline:raise AssertionError((command,'audio not ready',(home/'editor.log').read_text()))
     time.sleep(.05)
   previous_out=None
   for kind in ('gfx','guitarix')*4:
    outlet=outlets[kind];before=len(gaps);xruns_before=len(xruns)
    if previous_out:assert lib.jack_disconnect(graph.client,previous_out.encode(),b'LoopContinuityProbe:loop_input')==0
    assert lib.jack_connect(graph.client,outlet.encode(),b'LoopContinuityProbe:loop_input')==0
    time.sleep(.3)
    gap=max(gaps[before:],default=0)
    assert all(engine.poll() is None for engine,_ in native)
    assert gap<.080,(kind,'JACK peer stalled',gap)
    print(f'Live switch to {kind}: maximum peer gap {gap*1000:.2f} ms; xruns {len(xruns)-xruns_before}; engines retained',flush=True)
    previous_out=outlet
  log.flush();log.seek(0);text=log.read()
  assert 'ProcessWriteSlaves error' not in text,text[-5000:]
  assert 'Broken pipe' not in text,text[-5000:]
  print('Device switching: continuous JACK peers; Carla shutdown releases its client cleanly',flush=True)
 except Exception:
  for tracefile in root.glob('*/editor.log'):print(tracefile.parent.name,tracefile.read_text()[-4500:])
  log.flush();log.seek(0);print(log.read()[-6000:]);raise
 finally:
  if editor is not None and editor.poll() is None:editor.kill();editor.wait()
  if graph is not None:
   lib.jack_deactivate.argtypes=[C.c_void_p];lib.jack_deactivate(graph.client);graph.close()
  # End the private performance before retiring third-party engines.
  for engine,trace in native:
   close_process(engine,timeout=5);trace.close()
  if wm is not None:wm.terminate();wm.wait(timeout=5)
  server.terminate()
  try:server.wait(timeout=5)
  except subprocess.TimeoutExpired:server.kill();server.wait()
  log.close()
