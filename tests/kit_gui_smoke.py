"""Check each kit's frame/pane setup, without editors or device access."""
import json,os,signal,subprocess,time,sys
from pathlib import Path

base=Path('/opt/fx-kit');runtime=Path(os.environ['XDG_RUNTIME_DIR'])
sys.path.insert(0,str(base/'runtime'))
from entry import prepare
os.environ['FX_KIT_UNITS']=str(runtime/'probe-units')
for app,state in [('tsmega-kit','tsma-gui.json'),('tonelib-kit','tsma-gui.json'),('tlzoom-kit','tlzoom-gui.json'),('sonicmaster-kit','sonicmaster-gui.json'),('glzoom-kit','glzoom-gui.json')]:
    os.environ['FX_KIT_APP']=app
    status=runtime/('sonicmaster-kit' if app=='sonicmaster-kit' else 'jack-hooks-'+str(os.getuid()))/state
    status.parent.mkdir(parents=True,exist_ok=True);status.unlink(missing_ok=True)
    with open('/tmp/'+app+'-gui.log','w+') as log:
        root=prepare(app)
        env=dict(os.environ,PYTHONPATH=str(root/'bin')+':/opt/fx-kit/runtime',FX_KIT_ROOT=str(root))
        child=subprocess.Popen(['python3',str(root/'bin/gui.py')],env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        try:
            until=time.monotonic()+30
            while time.monotonic()<until:
                try:
                    if json.loads(status.read_text()).get('ready'):
                        print(app+': GTK frame and nested display ready',flush=True);break
                except (OSError,ValueError):pass
                if child.poll() is not None:
                    log.seek(0);raise RuntimeError(app+'\n'+log.read()[-3000:])
                time.sleep(.2)
            else:
                log.seek(0);raise RuntimeError(app+' readiness timeout\n'+log.read()[-3000:])
        finally:
            if child.poll() is None:
                os.killpg(child.pid,signal.SIGTERM)
                try:child.wait(timeout=12)
                except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);child.wait()
print('Five independent kit interfaces verified without hardware.',flush=True)
