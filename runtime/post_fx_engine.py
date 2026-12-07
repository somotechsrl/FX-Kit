"""Rack profiles and JACK switch-over shared by both launch modes."""
import socket
import subprocess
import time
from pathlib import Path

from editor_process import EditorProcesses
from effect_engine import EffectEngine
from multi_loop import context_socket
from post_fx import DRUMS, drum_sources


class DeferredBackend:
    def __init__(self,factory):
        self.factory=factory;self.engine=None
    def prepare(self):
        if self.engine is None:self.engine=self.factory()
        return self.engine
    def execute(self,action):
        return self.prepare().execute(action)
    def close(self):
        if self.engine is not None:self.engine.close();self.engine=None


class PostFxRouting:
    def engine_profiles(self,profiles):
        result={}
        rack=self.rack
        if 'carla' in profiles:
            result['carla']={**profiles['carla'],**rack.profile(profiles['carla']),
                             'control_socket':self.home/'control.sock'}
        if 'gfx' in profiles:
            profile=profiles['gfx'];device=rack.device+'-gfx';home=self.home/'gfx'
            client=f'FXKit_PostGfx_{rack.number}'
            template=profile['audio_editor']
            spec={key:[client+':'+name.partition(':')[2] for name in value] for key,value in template.items()}
            native=profile['native_editor']
            library=profile.get('jack_name_library',str(Path(__file__).with_name('jack-client-name.so')))
            result['gfx']={**profile,'settings_home':home,'engine_home':home,'parallel_native':True,
                           'audio_editor':spec,'midi_port':f'FXKit Post FX {rack.number}',
                           'session_file':self.home.parent/(device+'.json'),
                           'native_editor':{**native,'title':f'{rack.title} · Post FX · ToneLib GFX',
                                            'window_title':'ToneLib GFX','pane_kind':device,'allow_untitled':True,
                                            'separate_process_group':True,
                                            'env':{**native.get('env',{}),'LD_PRELOAD':library,'FX_KIT_JACK_NAME':client}}}
        if 'guitarix' in profiles:
            profile=profiles['guitarix'];client=f'FXKit_PostGx_{rack.number}';port=19940+(0 if rack.number==DRUMS else rack.number)
            native={**profile['native_editor'],'command':['guitarix','-G','-H','127.0.0.1','-p',str(port)],
                    'title':f'{rack.title} · Post FX · Guitarix','pane_kind':rack.device+'-guitarix',
                    'separate_process_group':True}
            template=profile['audio_editor']
            spec={key:[client+':'+name.partition(':')[2] for name in value] for key,value in template.items()}
            result['guitarix']={**profile,'rpc_port':port,'client_name':client,'settings_root':self.home/'guitarix',
                                'audio_editor':spec,'native_editor':native}
        if 'carla' in result:
            result['carla']['audio_editor']={'inputs':rack.inputs,'input_channels':rack.inputs,'outputs':rack.outputs}
        return result

    def clear_route(self):
        self.rack.state_path(self.root).unlink(missing_ok=True);self.route=None
        if self.graph:self.graph.close();self.graph=None

    def direct_ready(self):
        from drums_config import AUDIO_CLIENT
        from device_settings import bypassed_sources
        from multi_loop import instance
        from output_level import OUTPUT_CLIENT,bus_ports
        drums=self.rack.number==DRUMS
        client=AUDIO_CLIENT if drums else instance(self.config,self.rack.number)['config']['jack_client']
        if drums and client in bypassed_sources():return True
        if not self.graph or not self.graph.alive:return False
        ports=self.graph.read();outputs=bus_ports(ports,OUTPUT_CLIENT,False)
        if drums:
            sources=drum_sources(ports,client)
            return not sources or len(outputs)==2 and all(
                outputs[channel-1] in ports[source]['connections'] for source,channel in sources)
        return len(outputs)==2 and all(
            output in ports.get(f'{client}:common_out_{channel}',{}).get('connections',[])
            for channel,output in enumerate(outputs,1))

    def publish_route(self):
        from jack_graph import JackGraph
        profile=self.profiles[self.device]
        if self.device=='carla' and not (self.home/'jack-ready').is_file():return
        backend=self.panel.backend.engine
        process=self.editor.process if profile.get('native_engine') else getattr(backend,'process',None)
        if not process or process.poll() is not None:return
        if self.graph is None:self.graph=JackGraph(f'FXKit_PostInspect_{self.rack.number}')
        if not self.graph.alive:
            self.clear_route();return
        ports=self.graph.read()
        spec=profile['audio_editor']
        audio=(spec['input_channels'],spec['outputs']) if all(port in ports for port in
               (*spec['inputs'],*spec['outputs'])) else None
        if audio is not None:
            route=(process.pid,*audio)
            if route!=self.route:
                self.rack.publish(self.root,*route);self.route=route


class RackEffects(EffectEngine):
    def __init__(self, owner, config):
        self.owner = owner
        super().__init__(config, owner.runtime, None, owner.status,
                         context=owner.rack.device + '-editor', initial_device=owner.device)
        self.suspended = True

    def make_backend(self, profile):
        return DeferredBackend(lambda: super(RackEffects, self).make_backend(profile))

    def save_device(self, device, profile):
        self.owner.select_device(device)

    def enqueue(self, action):
        self.pending.append(action)


class RackEngine(PostFxRouting):
    def __init__(self, root, runtime, log, status, config, rack):
        self.root, self.runtime, self.status, self.rack = root, runtime, status, rack
        self.home = root / 'state/native' / rack.device
        self.profiles = self.engine_profiles(config['effect_control']['devices'])
        default = 'carla' if 'carla' in self.profiles else next(iter(self.profiles))
        self.config = {**config, 'effect_control': {'default_device': default, 'devices': self.profiles, 'interface': 'panel'}}
        try:
            self.device = (self.home / 'engine').read_text().strip()
        except OSError:
            self.device = default
        if self.device not in self.profiles:
            self.device = default
        self.enabled = False
        self.panel = self.graph = self.route = self.retiring = self.bypass_deadline = None
        self.editors = EditorProcesses(root, runtime, log)
        self.clear_route()
        self.path = runtime / context_socket(config, rack.device)
        self.path.unlink(missing_ok=True)
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.socket.bind(str(self.path))
        self.socket.setblocking(False)
        self.path.chmod(0o600)

    @property
    def editor(self):
        return self.editors.current

    def select_device(self, device):
        self.clear_route()
        self.device = device
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / 'engine').write_text(device + '\n')
        self.select_native()
        self.panel.suspended = True

    def select_native(self):
        name = self.rack.device if self.device == 'carla' else self.rack.device + '-' + self.device
        self.editors.select(name, self.profiles[self.device])

    def set_enabled(self, active):
        if active == self.enabled:
            return
        self.enabled = active
        if active:
            self.bypass_deadline = None
            self.route = None
            if self.panel is None:
                self.panel = RackEffects(self, self.config)
            self.select_native()
        elif self.route is not None:
            self.rack.state_path(self.root).unlink(missing_ok=True)
            self.bypass_deadline = time.monotonic() + 1.5
        else:
            self.stop_engine()

    def stop_engine(self, *, wait=False):
        self.bypass_deadline = None
        self.clear_route()
        if self.panel is not None:
            self.retiring = self.panel.future or self.retiring
            self.panel.close(wait=wait)
            self.panel = None
        self.editors.close()

    def poll(self):
        for _ in range(16):
            try:
                message = self.socket.recv(128)
            except BlockingIOError:
                break
            if message == b'post-fx-toggle':
                self.set_enabled(not self.enabled)
        if self.bypass_deadline is not None:
            if self.direct_ready() or time.monotonic() >= self.bypass_deadline:
                self.stop_engine()
            return
        if not self.enabled or self.retiring is not None and not self.retiring.done():
            return
        self.retiring = None
        try:
            self.editors.poll()
            if self.panel.suspended:
                if self.profiles[self.device].get('native_engine'):
                    if self.device == 'gfx':
                        self.panel.backend.prepare()
                    self.editors.open(automatic=True)
                self.panel.suspended = False
            elif self.profiles[self.device].get('native_engine') and not self.editor.alive:
                self.set_enabled(False)
                return
            self.panel.poll(None)
            if not self.panel.suspended:
                self.publish_route()
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            self.status.notify(str(exc))
            self.set_enabled(False)

    def close(self):
        self.stop_engine(wait=True)
        self.socket.close()
        self.path.unlink(missing_ok=True)
