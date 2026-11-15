"""Official Guitar Lab in the shared Wine runtime, isolated user prefix."""
import os, shutil, subprocess
from pathlib import Path

def main():
    prefix=Path.home()/'.local/share/fx-kit/glzoom-kit/wineprefix'
    prefix.parent.mkdir(parents=True,exist_ok=True)
    env=dict(os.environ,WINEPREFIX=str(prefix),WINEDEBUG='-all',WINEDLLOVERRIDES='winemenubuilder.exe=d')
    if not (prefix/'system.reg').exists():
        subprocess.run(['wineboot','-u'],env=env,check=True)
        subprocess.run(['wineserver','-w'],env=env,check=True)
    subprocess.run(['wine','reg','add',r'HKEY_CURRENT_USER\Software\Wine\Drivers','/v','Audio','/d','alsa','/f'],env=env,check=True,stdout=subprocess.DEVNULL)
    target=prefix/'drive_c/Program Files/ZOOM/Guitar Lab'
    if not (target/'Guitar Lab.exe').exists():
        shutil.copytree('/opt/fx-kit/guitar-lab',target,dirs_exist_ok=True)
    raise SystemExit(subprocess.call(['wine',str(target/'Guitar Lab.exe')],env=env))

if __name__=='__main__':main()
