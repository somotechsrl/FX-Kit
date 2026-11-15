"""Open bundled editors on Xvfb with no sound or MIDI devices passed through."""
import os,signal,subprocess,time

def windows():
    return subprocess.check_output(['xwininfo','-root','-tree'],text=True)

for name,command,title in [
    ('folder',['python3','/opt/fx-kit/runtime/entry.py','folder'],'FX-Kit'),
    ('ToneLib-GFX',['/opt/fx-kit/apps/tonelib-kit/vendor/ToneLib-GFX'],'ToneLib GFX'),
    ('ToneLib-Zoom',['/opt/fx-kit/runtime/ToneLib-Zoom'],'ToneLib Zoom'),
    ('SonicMaster',['/opt/fx-kit/apps/sonicmaster-kit/vendor/sonicmaster/sonicmaster'],'SonicMaster'),
    ('Guitar Lab',['python3','/opt/fx-kit/runtime/guitar_lab.py'],'ZOOM GuitarLab'),
]:
    with open('/tmp/'+name.replace(' ','-')+'.log','w+') as log:
        child=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        try:
            until=time.monotonic()+55
            while time.monotonic()<until:
                if title in windows():
                    print(name+': window opened',flush=True);break
                if child.poll() is not None:
                    log.seek(0);raise RuntimeError(name+' exited: '+log.read()[-3000:])
                time.sleep(.3)
            else:
                log.seek(0);raise RuntimeError(name+': window missing\n'+windows()+'\n'+log.read()[-3000:])
        finally:
            if child.poll() is None:
                os.killpg(child.pid,signal.SIGTERM)
                try:child.wait(timeout=8)
                except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);child.wait()
print('All five editor/folder GUI probes passed without hardware.',flush=True)
