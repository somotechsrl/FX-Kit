"""Run FX-Kit's controller and loopback HTTP API on a GLib loop without GTK."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
import signal
import subprocess
import time

from gi.repository import GLib

from app_resources import application_root
from drum_engine import DrumEngine
from drums_config import RUNTIME, STATUS
from editor_process import EditorProcesses
from effect_engine import EffectEngine
from performance_routing import performance_layout
from post_fx import DRUMS, Rack
from post_fx_engine import RackEngine
from routing_selection import RoutingSelection
from scene_engine import SceneEngine
from web_controller import EngineController
from web_server import start


class EngineStatus:
    def __init__(self):
        self.text = ''
        self.notice_until = 0
        self.output_issue = None
        self.clock = {}
        self.activity = 'stopped'

    def set_text(self, text):
        if time.monotonic() >= self.notice_until:
            self.text = text

    def notify(self, text, seconds=4):
        self.notice_until = time.monotonic() + seconds
        self.text = text

    def update_transport(self, clock, activity):
        from output_level import read_state
        self.clock, self.activity = clock, activity
        issue = read_state().get('error')
        if issue and issue != self.output_issue:
            self.notify('Uscite · ' + issue)
        self.output_issue = issue


class PreEffects(EffectEngine):
    def __init__(self, config, runtime, status, editors):
        super().__init__(config, runtime, None, status)
        self.editors = editors
        self.next_editor_retry = 0
        self.native_requested = False
        self.select_native()

    def select_native(self):
        self.native_requested = False
        self.editors.select(self.device_id, self.profiles.get(self.device_id, {}))
        self.next_editor_retry = 0

    def save_device(self, device, profile):
        super().save_device(device, profile)
        self.select_native()

    def poll(self, selected):
        editor=self.editors.current
        self.native_suspended = self.native_requested or bool(editor and editor.alive and editor.profile.get('exclusive_midi_clients'))
        super().poll(selected)
        if self.native_requested and self.future is None and not getattr(self,'suspended',False):
            self.native_requested = False
            self.backend.close()
            try:self.editors.open()
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:self.status.notify(str(exc))
        self.editors.poll()
        editor = self.editors.current
        now = time.monotonic()
        if editor and editor.profile.get('native_engine') and not editor.alive and now >= self.next_editor_retry:
            self.next_editor_retry = now + 5
            try:
                editor.open(automatic=True)
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                self.status.notify(str(exc))

    def enqueue(self,action):
        editor=self.editors.current
        if self.native_requested or editor and editor.alive and editor.profile.get('exclusive_midi_clients'):
            raise ValueError('Chiudi l’editor desktop per riprendere i controlli diretti')
        super().enqueue(action)

    def open_native(self):
        if self.profiles.get(self.device_id,{}).get('exclusive_midi_clients'):
            self.pending.clear()
            self.native_requested = True
        else:self.editors.open()


class AudioEngine:
    def __init__(self, root, config, resources):
        from app_resources import routing_clients, routing_modules
        from drums_config import AUDIO_CLIENT
        self.config = config
        self.status = EngineStatus()
        self.drums = DrumEngine(self.status)
        resources.callback(self.drums.close)
        self.drums.refresh_sync()
        log = resources.enter_context((root / 'log/engine-api.log').open('a'))
        editors = EditorProcesses(root, RUNTIME, log)
        resources.callback(editors.close)
        self.effects = PreEffects(config, RUNTIME, self.status, editors)
        resources.callback(self.effects.close, wait=True)
        self.scenes = SceneEngine(root, config, RUNTIME, self.drums, self.effects)
        resources.callback(self.scenes.close)
        self.selection = RoutingSelection(config, RUNTIME)
        resources.callback(self.selection.close)
        self.post_fx = {}
        racks = (*range(1, config['instances'] + 1), DRUMS) if config.get('looper_post_fx') else ()
        for number in racks:
            owner = RackEngine(root, RUNTIME, log, self.status, config, Rack(number))
            resources.callback(owner.close)
            self.post_fx[number] = owner
        self.modules = routing_modules()
        self.internal = routing_clients()
        self.sources = (AUDIO_CLIENT,)
        self.racks = {}
        for client, module in self.modules.items():
            number = DRUMS if client == AUDIO_CLIENT else module.get('loop_number')
            if number in self.post_fx:
                self.racks[client] = self.post_fx[number]
        self.device_status = {}

    def looper_command(self, number, action):
        self.drums.send_engine(f'select:{number}')
        self.drums.send_engine(action)

    def routing_layout(self, ports):
        layout, modules = performance_layout(ports, self.config, self.internal, self.modules, self.sources, self.racks,
                                               compact=True)
        for node in layout['nodes']:
            module = modules.get(node.get('client'), {})
            owner = self.racks.get(module.get('align_with'))
            if owner is not None:
                node['post_fx'] = dict(target=owner.rack.number, enabled=owner.enabled, source=module['align_with'])
        eligible = set(self.sources) - {client for client, module in self.modules.items() if 'loop_number' in module}
        bypass = [dict(client=node['client'], label=node['label']) for node in layout['nodes']
                  if node.get('client') in eligible]
        return layout, bypass

    def tick(self):
        from hardware import ASOUND_ROOT
        try:
            telemetry = json.loads(STATUS.read_text())
        except (OSError, ValueError):
            telemetry = {}
        try:
            midi = (ASOUND_ROOT / 'seq/clients').read_text()
        except OSError:
            midi = ''
        try:
            device = json.loads((RUNTIME / 'tlzoom-device.json').read_text())
        except (OSError, ValueError):
            device = {}
        message = device.get('message')
        if message and message != self.device_status.get('message'):
            self.status.notify(message)
        self.device_status = dict(device, chocolate_connected='"SINCO"' in midi or '"Chocolate"' in midi,
                                  editor_connected=bool(self.effects.state.get('connected')))
        context = telemetry.get('selected', 1)
        self.selection.context_active = context == 'routing'
        try:
            self.selection.poll()
        except (OSError, ValueError) as exc:
            self.status.notify('Routings · ' + str(exc))
        self.drums.update_progress(telemetry.get('loops', ()))
        self.effects.poll(context)
        for rack in self.post_fx.values():
            rack.poll()
        return GLib.SOURCE_CONTINUE


class EngineSession:
    """Keep the loopback API alive while the audio engine starts or stops."""
    def __init__(self, root, config, start_units, stop_units, shutdown):
        self.root, self.config = root, config
        self.start_units, self.stop_units = start_units, stop_units
        self.shutdown = shutdown
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='FX-Kit lifecycle')
        self.phase, self.error = 'stopped', None
        self.future = self.resources = self.controller = None

    def request_start(self):
        if self.phase != 'stopped':
            return
        self.phase, self.error = 'starting', None
        self.future = self.executor.submit(self.start_units)

    def request_stop(self):
        if self.phase != 'running':
            return
        if self.controller.host.scenes.busy:
            raise RuntimeError('Attendi il completamento dell’operazione sui salvataggi')
        self.phase = 'stopping'
        GLib.idle_add(self.stop_audio)

    def stop_audio(self):
        try:
            self.close_audio()
        except Exception as exc:
            self.error = str(exc)
        self.future = self.executor.submit(self.stop_units)
        return GLib.SOURCE_REMOVE

    def close_audio(self):
        resources, self.resources = self.resources, None
        self.controller = None
        if resources is not None:
            resources.close()

    def tick(self):
        if self.future is None or not self.future.done():
            return GLib.SOURCE_CONTINUE
        future, self.future = self.future, None
        if self.phase == 'stopping':
            self.phase = 'stopped'
            try:
                future.result()
            except Exception as exc:
                self.error = str(exc)
            return GLib.SOURCE_CONTINUE
        try:
            future.result()
            with ExitStack() as resources:
                engine = AudioEngine(self.root, self.config, resources)
                controller = EngineController(engine, self.config, RUNTIME, STATUS)
                resources.callback(controller.close)
                timer = GLib.timeout_add(100, engine.tick)
                resources.callback(GLib.source_remove, timer)
                tuner_timer = GLib.timeout_add_seconds(1, self.poll_tuner)
                resources.callback(GLib.source_remove, tuner_timer)
                self.resources = resources.pop_all()
            self.controller = controller
            self.phase = 'running'
        except Exception as exc:
            self.error = str(exc)
            self.phase = 'stopping'
            self.stop_audio()
        return GLib.SOURCE_CONTINUE

    def poll_tuner(self):
        self.controller.poll_tuner()
        return GLib.SOURCE_CONTINUE

    def snapshot(self, value=None):
        state = self.controller.snapshot(value) if self.phase == 'running' else {}
        return dict(state, engine={'phase': self.phase, 'error': self.error})

    def require_running(self):
        if self.phase != 'running':
            raise RuntimeError('Il motore audio non è attivo')
        return self.controller

    def catalog(self, value=None):
        return self.require_running().catalog(value)

    def routing(self, value=None):
        return self.require_running().routing(value)

    def scene_export(self, value):
        return self.require_running().scene_export(value)

    def scene_import(self, value):
        return self.require_running().scene_import(value)

    def command(self, value):
        kind = value.get('kind')
        if kind == 'engine-start':
            self.request_start()
        elif kind == 'engine-stop':
            self.request_stop()
        elif kind == 'shutdown':
            self.shutdown()
        else:
            return self.require_running().command(value)
        return {'ok': True}

    def close(self):
        self.executor.shutdown(wait=True, cancel_futures=True)
        try:
            self.close_audio()
        finally:
            self.stop_units()


def main(start_units, stop_units):
    root = application_root()
    config = json.loads((root / 'config/kit.json').read_text())
    RUNTIME.mkdir(mode=0o700, parents=True, exist_ok=True)
    manifest = Path(os.environ['FX_KIT_WEB_MANIFEST'])
    loop = GLib.MainLoop()

    def stop():
        loop.quit()
        return GLib.SOURCE_REMOVE

    with ExitStack() as resources:
        session = EngineSession(root, config, start_units, stop_units, lambda: GLib.timeout_add(200, stop))
        resources.callback(session.close)
        # Foreground requests must share priority with refresh timers: slow I/O
        # must not starve commands queued by the HTTP thread.
        server = start(session, lambda callback: GLib.idle_add(callback, priority=GLib.PRIORITY_DEFAULT),
                       manifest, int(os.environ.get('FX_KIT_WEB_PORT', '17890')),
                       os.environ.get('FX_KIT_WEB_HOST', '127.0.0.1'))
        resources.callback(manifest.unlink, missing_ok=True)
        resources.callback(server.server_close)
        resources.callback(server.shutdown)
        timer = GLib.timeout_add(100, session.tick)
        resources.callback(GLib.source_remove, timer)
        for sig in (signal.SIGTERM, signal.SIGINT):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, stop)
        session.request_start()
        loop.run()
