"""Supervise only this container's kit processes; never change host units."""
import json, os, signal, subprocess, time
from pathlib import Path
_children={}

def directory():
    root=Path(os.environ['FX_KIT_UNITS']);root.mkdir(parents=True,exist_ok=True)
    return root

def state(name):
    return directory()/(name.removesuffix('.service')+'.json')

def active(name):
    try:
        record=json.loads(state(name).read_text());pid=record['pid']
        fields=Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()
        return fields[0]!='Z' and fields[19]==record['birth']
    except (OSError,ValueError,KeyError):return False

def stop(name):
    if active(name):
        pid=json.loads(state(name).read_text())['pid']
        os.killpg(pid,signal.SIGTERM)
        until=time.monotonic()+4
        while active(name) and time.monotonic()<until:time.sleep(.05)
        if active(name):os.killpg(pid,signal.SIGKILL)
    state(name).unlink(missing_ok=True)
    child=_children.pop(name.removesuffix('.service'),None)
    if child is not None:child.wait(timeout=5)

def start(args):
    env=os.environ.copy();cwd=None;name=None;command=[]
    for index,arg in enumerate(args):
        if arg.startswith('--unit='):name=arg.split('=',1)[1]
        elif arg.startswith('--working-directory='):cwd=arg.split('=',1)[1]
        elif arg.startswith('--setenv='):
            key,_,value=arg[len('--setenv='):].partition('=');env[key]=value
        elif arg.startswith('--'):continue
        else:command=args[index:];break
    if not name or not command:raise ValueError('Missing unit or command')
    if active(name):return 0
    if cwd:
        # App launchers may sanitize their environment. Restore the selected
        # app's modules for shared workers such as the MIDImix bridge.
        env['PYTHONPATH']=os.pathsep.join((str(Path(cwd)/'bin'),str(Path(__file__).resolve().parent)))
    with (directory()/(name+'.log')).open('ab') as log:
        child=subprocess.Popen(command,env=env,cwd=cwd,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
    _children[name.removesuffix('.service')]=child
    birth=Path(f'/proc/{child.pid}/stat').read_text().rsplit(')',1)[1].split()[19]
    state(name).write_text(json.dumps({'pid':child.pid,'birth':birth,'command':command}))
    return 0

def control(args):
    args=[arg for arg in args if not arg.startswith('--')]
    if not args:return 1
    action,*names=args
    if action=='is-active':return 0 if names and all(active(name) for name in names) else 3
    if action=='stop':
        for name in names:stop(name)
        return 0
    if action in ('daemon-reload','reset-failed'):return 0
    raise ValueError('Unsupported container unit operation: '+action)

def stop_all():
    for path in list(directory().glob('*.json')):stop(path.stem)
