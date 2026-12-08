"""Effect device backends, state and MIDI command queue."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import socket
import json
import time
import device_settings
from multi_loop import context_socket
from zoom_control import ZoomControl
from pocket_control import PocketControl
from guitarix_control import GuitarixControl
from gfx_control import GfxControl
from carla_control import CarlaControl
from app_resources import editor_interface
from parameter_controls import enqueue_effect

BACKENDS={'zoom-g-series':ZoomControl,'pocket-master':PocketControl,'guitarix':GuitarixControl,'tonelib-gfx':GfxControl,'carla':CarlaControl}


class DirectInput:
    """Explicit absence of an effect processor; the routing engine owns audio."""
    def close(self):pass
    def execute(self,action=None):
        if action:raise ValueError('Nessun processore effetti selezionato')
        return {}


class EffectEngine:
    def __init__(self,config,runtime,command_for,status,*,context='editor',initial_device=None):
        control=config['effect_control']
        self.profiles=control.get('devices',{})
        self.device_file=device_settings.settings_path()
        self.device_id=initial_device or device_settings.load().get('device',control.get('default_device','zoom'))
        if self.profiles and self.device_id not in self.profiles:self.device_id=control.get('default_device',next(iter(self.profiles)))
        self.pending_device=None
        active=self.profiles.get(self.device_id,control)
        self.label=active.get('label','Zoom')
        self.custom=editor_interface(config)=='panel'
        self.command_for=command_for;self.status=status;self.closed=False
        self.backend=self.make_backend(active)
        self.backends={self.device_id:self.backend}
        self.path=runtime/context_socket(config,context)
        self.path.unlink(missing_ok=True)
        self.socket=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
        self.socket.bind(str(self.path));self.path.chmod(0o600);self.socket.setblocking(False)
        self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='FX-Kit effects')
        self.pending=deque();self.future=None;self.next_refresh=0;self.state={};self.revision=0;self.error=None

    def render(self, state):
        self.state = state

    def make_backend(self,profile):
        if profile.get('backend')=='none':return DirectInput()
        return BACKENDS[profile['backend']](profile)

    def choose_device(self,device):
        if device not in self.profiles or device==self.device_id and self.pending_device is None:return
        self.pending_device=device;self.pending.clear();self.error=None
        self.render({})

    def apply_device(self):
        device=self.pending_device;profile=self.profiles[device]
        backend=self.backends.get(device)
        if backend is None:backend=self.backends[device]=self.make_backend(profile)
        if self.backend is not backend and self.profiles.get(self.device_id,{}).get('external_device'):self.backend.close()
        self.backend=backend
        self.device_id=device;self.label=profile.get('label',device);self.pending_device=None
        self.pending.clear()
        self.save_device(device,profile)
        self.next_refresh=0;self.render({})
        self.status.notify(self.label+' · selezionato')

    def save_device(self,device,profile):
        device_settings.save(device=device,audio_source='auto' if profile.get('audio_mode')=='usb' else 'jack')

    def describe(self):
        state=self.state
        if not state:return 'Nessuna selezione disponibile'
        return (f'Patch {state["patch_number"]}/{state["patch_count"]} · {state["patch_name"]}\n'
                f'Effetto {state["effect_number"]}/{state["effect_count"]} · {state["effect_name"]} · '+('On' if state['enabled'] else 'Off'))

    def poll(self,selected):
        if self.closed:return
        while True:
            try:command=self.socket.recv(65536).decode()
            except BlockingIOError:break
            except (ValueError,OSError):break
            if self.pending_device is not None or self.device_id=='none':continue
            if command.startswith('editor:'):
                try:self.enqueue(command.partition(':')[2])
                except ValueError as exc:self.status.notify(str(exc))
            elif command.startswith('{'):
                try:data=json.loads(command)
                except ValueError:continue
                if data.get('action')=='editor-control' and isinstance(data.get('command'),dict):
                    try:self.enqueue(data['command'])
                    except ValueError as exc:self.status.notify(str(exc))
        if self.future and self.future.done():
            future=self.future;self.future=None
            self.revision+=1
            try:
                state=future.result()
                if self.pending_device is None:
                    self.error=None;self.render(state)
                if self.running_action and self.pending_device is None:
                    op=self.running_action.get('op','') if isinstance(self.running_action,dict) else self.running_action
                    text=f'Patch {state["patch_number"]:03d} · {state["patch_name"]}' if op.startswith('patch') else state['effect_name']+' · '+('On' if state['enabled'] else 'Off')
                    self.status.notify(self.label+' · '+('Parametri aggiornati' if op=='set-parameters' else text))
            except Exception as exc:
                if self.pending_device is None:
                    self.error=str(exc)
                    if self.running_action or selected=='editor':self.status.notify(self.error)
                    if not self.running_action:self.render({})
        if self.pending_device is not None and self.future is None:
            self.apply_device()
        if self.device_id=='none' and self.profiles:return
        if not self.future and not getattr(self,'suspended',False) and not getattr(self,'native_suspended',False) and (self.pending or not getattr(self,'suspended',False) and (self.custom or selected=='editor') and time.monotonic()>=self.next_refresh):
            self.running_action=self.pending.popleft() if self.pending else None
            self.future=self.executor.submit(self.execute,self.running_action)
            self.next_refresh=time.monotonic()+1

    def execute(self,action):
        try:return self.backend.execute(action)
        except OSError:
            getattr(self.backend,'reset',self.backend.close)();raise

    def enqueue(self,action):
        if self.pending_device is not None:raise ValueError('Attendi il cambio del dispositivo effetti')
        if isinstance(action,dict) and action.get('device',self.device_id)!=self.device_id:
            raise ValueError('Dispositivo cambiato: riapri i parametri')
        enqueue_effect(self.pending,action)

    def close(self, *, wait=False):
        self.closed=True;self.socket.close();self.path.unlink(missing_ok=True)
        active=self.backend
        for backend in self.backends.values():
            if backend is active and self.future and not self.future.done():
                self.future.add_done_callback(lambda _,backend=backend:backend.close())
            else:backend.close()
        self.backends.clear()
        self.executor.shutdown(wait=wait,cancel_futures=True)
