#!/usr/bin/python3
"""Start the independent guitar kit; connect to the DAW only if present."""
import fcntl,json,os,shutil,subprocess,sys,time
from pathlib import Path
from profile import install_profile,fresh_qjackctl
PYTHON=os.environ.get('TSMA_PYTHON','/usr/bin/python3')
ROOT=Path(__file__).resolve().parents[1];HOME=Path.home();CONFIG=json.loads((ROOT/'config/kit.json').read_text())
RUNTIME=Path(os.environ.get('XDG_RUNTIME_DIR','/tmp'))/f'jack-hooks-{os.getuid()}'

def run(*args,check=True,timeout=8):
 return subprocess.run(args,check=check,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=timeout)
def process(name):return run('pgrep','-x',name,check=False).returncode==0
def unit(name,args):
 if run('systemctl','--user','is-active','--quiet',name+'.service',check=False).returncode==0:return
 keys=['DISPLAY','WAYLAND_DISPLAY','XAUTHORITY','XDG_RUNTIME_DIR','DBUS_SESSION_BUS_ADDRESS']
 if os.environ.get('TSMA_BUNDLE_ROOT'):
  keys+=['PATH','LD_LIBRARY_PATH','PYTHONHOME','PYTHONPATH','GI_TYPELIB_PATH','GIO_MODULE_DIR','GTK_PATH','GTK_EXE_PREFIX','XDG_DATA_DIRS','GSETTINGS_SCHEMA_DIR','JACK_DRIVER_DIR','SSL_CERT_FILE','TSMA_BUNDLE_ROOT','TSMA_PYTHON','GDK_PIXBUF_MODULEDIR','GDK_PIXBUF_MODULE_FILE','GST_PLUGIN_SYSTEM_PATH_1_0','GST_PLUGIN_SCANNER','GST_REGISTRY','WEBKIT_EXEC_PATH','WEBKIT_INJECTED_BUNDLE_PATH','ALSA_CONFIG_DIR','ALSA_CONFIG_PATH']
 display=[f'--setenv={key}={os.environ[key]}' for key in keys if key in os.environ]
 run('systemd-run','--user','--collect','--unit='+name,'--working-directory='+str(ROOT),*display,*args)
def wait_for(predicate,seconds,message):
 deadline=time.monotonic()+seconds
 while time.monotonic()<deadline:
  if predicate():return
  time.sleep(.2)
 raise RuntimeError(message)
def jack_ready():return run('jack_control','status',check=False).returncode==0

def on_display(name,display):
 for pid in run('pgrep','-x',name,check=False).stdout.split():
  try:
   if ('DISPLAY='+display).encode() in Path(f'/proc/{pid}/environ').read_bytes().split(b'\0'):return True
  except OSError:pass
 return False

def main():
 required=['jack_control','sooperlooper','slgui','systemd-run','jack_lsp','jack_samplerate','zita-a2j','zita-j2a','Xephyr','openbox','xauth','xprop','wmctrl']
 missing=[x for x in required if not shutil.which(x)]
 if missing:raise RuntimeError('Esegui prima install-tonelib. Programmi mancanti: '+', '.join(missing))
 ports=run('jack_lsp',check=False).stdout
 if any(name in ports for name in ('SonicMaster_Looper:common_out_1','TSMA_Looper:common_out_1')):
  raise RuntimeError('Chiudi l’altro kit prima di avviare TlZoom-kit: condividono i controller fisici.')
 # Prepare optional Ardour integration only while the DAW is closed.
 from midimix_setup import prepare
 prepare(Path(os.environ.get('XDG_CONFIG_HOME') or HOME/'.config')/'ardour8')
 # Initial configurations are a recovery copy, never overwrite live presets.
 install_profile(ROOT,HOME)
 fresh_qjackctl(HOME)
 # JACK and workstation bridges are shared; this kit owns only Zoom bridges.
 if not jack_ready():
  run('jack_control','ds','dummy','dps','rate',str(CONFIG['sample_rate']),'dps','period',str(CONFIG['buffer_size']),'start',timeout=20)
  wait_for(jack_ready,20,'JACK non è partito.')
 rate=run('jack_samplerate').stdout.strip().splitlines()[-1]
 if int(rate)!=CONFIG['sample_rate']:raise RuntimeError(f'Il kit richiede {CONFIG["sample_rate"]} Hz; JACK è a {rate} Hz.')
 unit('tlzoom-graph',[PYTHON,str(ROOT/'config/Jack/Drivers.d/Monitor'),'--graph-server'])
 unit('tlzoom-device',[PYTHON,str(ROOT/'bin/zoom_device.py')])
 unit('tlzoom-pedals',[str(ROOT/'config/Jack/Drivers.d/tsmega-midi')])
 unit('tlzoom-kit',['--property=Restart=on-failure','--property=RestartSec=2',PYTHON,str(ROOT/'bin/service.py')])
 def looper_ready():
  try:return json.loads((RUNTIME/'tlzoom-kit.status.json').read_text()).get('ready',False)
  except (OSError,ValueError):return False
 wait_for(looper_ready,15,'SooperLooper non è pronto: controlla log/engine.log.')
 unit('tlzoom-gui',[PYTHON,str(ROOT/'bin/gui.py')])
 gui={}
 def gui_ready():
  try:
   gui.update(json.loads((RUNTIME/'tlzoom-gui.json').read_text()))
   return gui.get('ready',False) and Path(f'/proc/{gui["pid"]}').exists()
  except (OSError,ValueError,KeyError):return False
 wait_for(gui_ready,15,'Contenitore grafico non pronto: consulta log/gui.log.')
 gui_env=['--setenv=DISPLAY='+gui['display'],'--setenv=XAUTHORITY='+gui['xauthority'],'--setenv=GDK_BACKEND=x11']
 if process('ToneLib-Zoom') and not on_display('ToneLib-Zoom',gui['display']):
  # Move the already-open editor into the kit through a graceful close/reopen.
  for row in run('wmctrl','-lp',check=False).stdout.splitlines():
   fields=row.split()
   if len(fields)>2 and fields[2] in run('pgrep','-x','ToneLib-Zoom',check=False).stdout.split():run('wmctrl','-ic',fields[0],check=False)
  wait_for(lambda:not process('ToneLib-Zoom'),8,'Chiudi ToneLib Zoom per aprirlo nel contenitore.')
 if not process('ToneLib-Zoom'):
  tonelib=ROOT/'vendor/ToneLib-Zoom'
  if not tonelib.is_file():tonelib=Path(shutil.which('ToneLib-Zoom') or '/nonexistent')
  if not tonelib.exists():raise RuntimeError('ToneLib Zoom assente: esegui install-tonelib.')
  unit('tlzoom-editor',gui_env+[str(tonelib)])
 wait_for(lambda:process('ToneLib-Zoom'),8,'ToneLib non è partito.')
 # Connect the UI to the dedicated engine; never let it spawn another one.
 looper_env=['--setenv=DISPLAY='+gui['looper_display'],'--setenv=XAUTHORITY='+gui['looper_xauthority'],'--setenv=GDK_BACKEND=x11']
 if process('slgui') and not on_display('slgui',gui['looper_display']):run('systemctl','--user','stop','tlzoom-looper-gui.service',check=False)
 if not on_display('slgui',gui['looper_display']):unit('tlzoom-looper-gui',looper_env+['--setenv=GTK_MODULES='+str(ROOT/'vendor/slgui-lock.so'),shutil.which('slgui'),'-N','-n','-H','127.0.0.1','-P',str(CONFIG['osc_port']),'-X','0:0'])
 print('Kit avviato: Zoom USB → SooperLooper → Zoom USB; traccia TSMA-Kit se presente.')
 run('notify-send','--app-name=TlZoom-kit','--icon='+str(ROOT/'tlzoom-icon.png'),'TlZoom-kit','ToneLib Zoom e SooperLooper pronti. Zoom si collega automaticamente via USB.',check=False)

if __name__=='__main__':
 (ROOT/'log').mkdir(exist_ok=True);RUNTIME.mkdir(mode=0o700,parents=True,exist_ok=True)
 with open(RUNTIME/'tlzoom-launch.lock','w') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:raise SystemExit(0)
  try:main()
  except Exception as exc:
   print(str(exc),file=sys.stderr)
   subprocess.run(['notify-send','-u','critical','TlZoom-kit',str(exc)])
   raise SystemExit(1)
