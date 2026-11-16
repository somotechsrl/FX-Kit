"""Shared ToneLib/TSMega bridge startup, reusing an existing session manager."""
import os,sys,time
from pathlib import Path
from tonelib_inputs import graph


def start_bridges(ROOT,CONFIG,run,unit,wait_for,jack_ready):
 HOME=Path.home();PYTHON=sys.executable
 RUNTIME=Path(os.environ.get('XDG_RUNTIME_DIR','/tmp'))/f'jack-hooks-{os.getuid()}'
 # The session manager's PID belongs to the host PID namespace. Its live
 # graph socket is the cross-container readiness check, rather than /proc.
 try:
  ports=graph()
 except (OSError,ValueError,KeyError):ports=None
 if ports is not None:
  rate=run('jack_samplerate').stdout.strip().splitlines()[-1]
  if int(rate)!=CONFIG['sample_rate']:raise RuntimeError(f"Il kit richiede {CONFIG['sample_rate']} Hz; JACK è a {rate} Hz.")
  unit('fx-kit-routing',[PYTHON,str(ROOT/'config/Jack/Drivers.d/tsmega-routing.py')])
  if os.environ.get('FX_KIT_APP')=='tsmega-kit' and not all(f'TSMEGA_in:capture_{i}' in ports for i in (1,2)):
   unit('jack-tsmega',['--setenv=TSMEGA_TONELIB_ENABLED=0',
        '--setenv=JACK_DRIVERS_CONFIG='+str(ROOT/'config/portable-drivers.conf'),str(ROOT/'config/Jack/Drivers.d/TSMEGA')])
  return
 # Reuse a central driver manager if it is alive, otherwise use only this kit.
 jackdir=ROOT/'config/Jack';portable=True
 owner_file=RUNTIME/'drivers.pid'
 def driver_live():
  try:
   pid=int(owner_file.read_text());parts=Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
   return any(Path(os.fsdecode(part)).name=='Drivers' for part in parts if part)
  except (OSError,ValueError):return False
 if driver_live():
  parts=Path(f'/proc/{int(owner_file.read_text())}/cmdline').read_bytes().split(b'\0')
  jackdir=next(Path(os.fsdecode(part)).parent for part in parts if part and Path(os.fsdecode(part)).name=='Drivers')
  portable=jackdir.resolve()==(ROOT/'config/Jack').resolve()
 # Build only when needed; the included binary also works without a build step.
 source=jackdir/'Drivers.d/tsmega-midi.c';binary=source.with_suffix('')
 if not binary.exists() or source.stat().st_mtime>binary.stat().st_mtime:
  run('cc','-Wall','-Wextra','-O2',str(source),'-Wl,-l:libasound.so.2','-o',str(binary),timeout=30)
 if not jack_ready():
  # Never invoke QjackCtl startup hooks: they can launch unrelated applications.
  # Restart only our own stale bridge manager after an external JACK shutdown.
  if portable:
   run('systemctl','--user','stop','tsma-jack-drivers.service',check=False)
  # An already-open QjackCtl observes DBus startup and fires its own hooks.
  # Its local hook consumes this one-shot request instead of opening Ardour.
  (RUNTIME/'tsma-jack-only').write_text(str(int(time.time())+120)+'\n')
  run('jack_control','ds','dummy','dps','rate',str(CONFIG['sample_rate']),'dps','period',str(CONFIG['buffer_size']),'dps','wait',str(round(1e6*CONFIG['buffer_size']/CONFIG['sample_rate'])),'start',timeout=20)
  wait_for(jack_ready,20,'JACK non è partito: consulta log/avvio.log.')
 rate=run('jack_samplerate').stdout.strip().splitlines()[-1]
 if int(rate)!=CONFIG['sample_rate']:raise RuntimeError(f'Il kit richiede {CONFIG["sample_rate"]} Hz; JACK è a {rate} Hz. Regola QjackCtl.')
 driver_env=['--setenv=JACK_DRIVERS_CONFIG='+str(ROOT/'config/portable-drivers.conf')] if portable else []
 if not driver_live():unit('tsma-jack-drivers',driver_env+[str(jackdir/'Drivers')]);wait_for(driver_live,8,'Gestore driver JACK non disponibile.')
 # A former bridge may have exited while the other audio devices stayed alive.
 pidfile=RUNTIME/'tsmega.pid'
 def ts_live():
  try:return (Path('/proc')/pidfile.read_text().strip()/'cmdline').is_file()
  except OSError:return False
 if not ts_live():
  owner=owner_file.read_text().strip()
  unit('jack-tsmega',driver_env+['--setenv=JACK_DRIVERS_OWNER_PID='+owner,str(jackdir/'Drivers.d/TSMEGA')])
