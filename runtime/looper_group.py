"""Shared dual-loop supervisor; preserve the existing editor and primary routes."""
import json,os,signal,socket,subprocess,sys,time
from pathlib import Path
from app_resources import application_root,application_id,APPS
from drums_config import RUNTIME,STATUS,LOOPER_SOCKET
from multi_loop import Selection,instance,LooperPedals,mirrored_routes,send_command
from jack_graph import JackGraph


def main():
    root=application_root();config=json.loads((root/'config/kit.json').read_text())
    app=application_id();running=[True]
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:running.__setitem__(0,False))
    RUNTIME.mkdir(parents=True,exist_ok=True)
    for name in ('state','log'):(root/name).mkdir(exist_ok=True)
    log=(root/'log/looper-group.log').open('a')
    transport=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
    LOOPER_SOCKET.unlink(missing_ok=True);transport.bind(str(LOOPER_SOCKET));LOOPER_SOCKET.chmod(0o600);transport.setblocking(False)
    selection=Selection(config['instances'],config.get('chocolate_contexts',()),config.get('chocolate_bindings'),config.get('chocolate_hold_bindings'),post_fx=config.get('looper_post_fx',False));children=[];graph=None
    def command(text):
        for number,action in selection.dispatch(text):
            try:send_command(transport,config,number,action)
            except OSError:pass
    def command_for(number,action):selection.selected=number;command(action)
    pedals=LooperPedals(selection,command,command_for,APPS[app]['name']+' Chocolate')
    try:
        for number in range(1,config['instances']+1):
            env=dict(os.environ,FX_KIT_LOOPER_INSTANCE=str(number))
            children.append(subprocess.Popen([sys.executable,str(Path(__file__).with_name('looper_service.py'))],env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True))
        while running[0]:
            while True:
                try:command(transport.recv(4096).decode())
                except BlockingIOError:break
                except (ValueError,OSError):break
            try:
                if config.get('pedal_input',True):pedals.poll()
            except OSError as exc:print('Pedali:',exc,file=log,flush=True)
            states=[]
            for number in range(1,config['instances']+1):
                try:
                    state=json.loads((RUNTIME/instance(config,number)['status']).read_text())
                    if time.time()-state.get('updated',0)>3:state['ready']=False
                except (OSError,ValueError):state={'ready':False}
                states.append(state)
            status=dict(states[selection.selected-1 if isinstance(selection.selected,int) and selection.selected>0 else 0],ready=all(s.get('ready') for s in states),selected=selection.selected,loops=states,engine_pid=[s.get('engine_pid') for s in states],updated=time.time())
            tmp=STATUS.with_suffix('.tmp');tmp.write_text(json.dumps(status));tmp.replace(STATUS)
            try:
                if graph is None:graph=JackGraph(APPS[app]['name'].replace(' ','')+'_LoopRoutes')
                if not graph.alive:graph.close();graph=None
                else:
                    connect,disconnect=mirrored_routes(graph.read(),config,mirror_outputs=app!='tlzoom-kit')
                    for fn,edges in ((graph.lib.jack_disconnect,disconnect),(graph.lib.jack_connect,connect)):
                        for source,target in edges:fn(graph.client,source.encode(),target.encode())
            except (OSError,ValueError) as exc:print('Routing:',exc,file=log,flush=True)
            time.sleep(.02)
    finally:
        pedals.close()
        for child in children:
            if child.poll() is None:child.terminate()
        for child in children:
            try:child.wait(timeout=5)
            except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);child.wait()
        if graph:graph.close()
        transport.close();LOOPER_SOCKET.unlink(missing_ok=True);STATUS.unlink(missing_ok=True);log.close()
