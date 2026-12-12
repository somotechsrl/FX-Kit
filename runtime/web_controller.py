"""Validate HTTP requests and dispatch them to the Linux audio engine."""
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

from scene_archive import archive_filename
from audio_format import MAX_GAIN_DB
from controls import loop_pan_value
from multi_loop import context_name
from context_legend import configured_selection, gesture_bindings


def number(value, low, high, *, integer=False):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError('Valore fuori intervallo')
    if integer and int(value) != value:
        raise ValueError('È richiesto un numero intero')
    return int(value) if integer else value


def boolean(value):
    if type(value) is not bool:
        raise ValueError('È richiesto On oppure Off')
    return value


class EngineController:
    def __init__(self, host, config, runtime, status_path):
        self.host = host
        self.config = config
        self.runtime = Path(runtime)
        self.status_path = Path(status_path)
        self.graph = None
        self.matrix_audio = None
        self.tuner = None
        self.tuner_buffer = b''
        self.pitch = {}
        self.tuner_leases = {}
        self.catalog_value = None

    @property
    def drums(self):
        return self.host.drums

    def scene_export(self, value):
        name=value.get('name')
        if not isinstance(name,str) or len(name)>128:raise ValueError('Nome loop non valido')
        return self.host.scenes.export_archive(name,value['path'])

    def scene_import(self, path):
        self.host.scenes.import_archive(path,cleanup=True)
        return {'ok':True}

    def catalog(self, _=None):
        if self.catalog_value is None:
            from drum_patterns import FILL_INTERVALS
            player = self.drums.player
            profiles = self.host.effects.profiles
            selection = configured_selection(self.config['instances'], self.config)
            chocolate = []
            for context in selection.contexts:
                selection.selected = context
                chocolate.append(dict(context=context, gestures=gesture_bindings(selection)))
            self.catalog_value = dict(
                chocolate=chocolate,
                kits=player.kits, patterns=player.patterns, fills=list(FILL_INTERVALS),
                devices=[dict(id=key, label=profile['label'], native_editor=bool(profile.get('native_editor')),
                              empty_text=profile.get('empty_text','')) for key, profile in profiles.items()],
                contexts=[dict(id=key, label=context_name(key)) for key in ('drums', 0, 'editor', *range(1, self.config['instances']+1), 'routing')],
                instances=self.config['instances'], loop_columns=self.config.get('looper_columns',self.config['instances']),
                desktop_editors=bool(self.config.get('desktop_editors',True)) and os.environ.get('FX_KIT_RASPBERRY') != '1')
        return self.catalog_value

    def snapshot(self, _=None):
        try:
            status = json.loads(self.status_path.read_text())
            if time.time() - status.get('updated', 0) > 3:
                status = {}
        except (OSError, ValueError):
            status = {}
        loops = status.get('loops', [{} for _ in range(self.config['instances'])])
        from loop_progress import record_waiting
        from controls import loop_db
        from output_level import read_state
        from audio_format import peak_db, meter_fraction, db_text
        loops=[dict(loop,record_waiting=record_waiting(loop),pan=loop_pan_value(loop),volume_db=loop_db(loop['wet']) if loop.get('ready') and 'wet' in loop else None,
                    output_db=peak_db(loop.get('out_peak_meter')),
                    output_meter=meter_fraction(peak_db(loop.get('out_peak_meter'))),
                    output_label=db_text(peak_db(loop.get('out_peak_meter')))) for loop in loops]
        panel = self.host.effects
        from hardware import available_effect_devices
        available = (available_effect_devices(panel.profiles)
                     if self.config.get('effect_control',{}).get('available_only') else list(panel.profiles))
        self.poll_tuner()
        post = {}
        for key, owner in self.host.post_fx.items():
            post[str(key)] = dict(enabled=owner.enabled, device=owner.device,
                                  devices=[dict(id=k, label=p['label']) for k,p in owner.profiles.items()],
                                  busy=bool(owner.panel and (owner.panel.future or owner.panel.pending)),
                                  effects=owner.panel.state if owner.panel else {}, error=owner.panel.error if owner.panel else None, revision=owner.panel.revision if owner.panel else 0,
                                  parameter_mode=owner.profiles[owner.device].get('parameter_mode', 'api'))
        from isolated_routing import desktop_levels, read_desktop_graph, routing_settings
        from device_settings import isolated_jack
        connections = self.host.device_status
        levels = read_state()
        matrix_levels = self.matrix_audio.levels() if self.matrix_audio else {}
        if isolated_jack():
            from tonelib_inputs import selected_direct_input
            desktop = read_desktop_graph()
            matrix_levels = desktop.get('matrix_levels', {})
            with routing_settings():
                levels = desktop_levels(levels, desktop)
                selected = selected_direct_input(desktop.get('ports', {}))
            connections = dict(connections, selected_input=selected,
                               audio_ready=bool(connections.get('audio_ready') and any(desktop.get('inputs', ()))))
        return dict(ready=bool(status.get('ready')), selected=status.get('selected', 1), loops=loops,
                    master=self.drums.transport_state(loops), drums=dict(
                        settings=self.drums.scene_settings(), clock=self.drums.status.clock,
                        activity=self.drums.status.activity, output_db=self.drums.player.output_db),
                    effects=dict(device=panel.device_id, pending=panel.pending_device,
                                 available_devices=available,
                                 state=panel.state, revision=panel.revision, busy=bool(panel.future or panel.pending), error=panel.error,
                                 parameter_mode=panel.profiles.get(panel.device_id, {}).get('parameter_mode', 'api')),
                    scenes=[dict(row,export_name=archive_filename(row['name'])) for row in self.host.scenes.store.entries()], scenes_busy=self.host.scenes.busy,
                    status=self.drums.status.text, connections=connections,
                    post_fx=post, tuner=self.pitch, output_levels=levels, matrix_levels=matrix_levels)

    def routing(self, watch_matrix=False):
        from jack_graph import JackGraph
        from matrix_audio import MatrixAudio
        from tonelib_inputs import routing_endpoints
        from device_settings import monitor_enabled, bypassed_sources
        from output_level import level_db, read_state, channels_reversed
        from routing_labels import external_matrix
        if self.graph is not None and not self.graph.alive:
            if self.matrix_audio:
                self.matrix_audio.close()
                self.matrix_audio = None
            self.graph.close()
            self.graph = None
        if self.graph is None:
            self.graph = JackGraph('FXKit_Web_Routings')
        from isolated_routing import (desktop_levels, desktop_matrix_request, project_ports,
                                      read_desktop_graph, routing_settings)
        from device_settings import isolated_jack
        ports = self.graph.read()
        matrix = ports
        volumes = []
        levels = read_state()
        with routing_settings():
            if isolated_jack():
                if watch_matrix:
                    desktop_matrix_request('watch')
                desktop = read_desktop_graph()
                matrix = desktop.get('matrix', {})
                volumes = desktop.get('matrix_volumes', [])
                ports = project_ports(ports, desktop)
                levels = desktop_levels(levels, desktop)
            elif watch_matrix or self.matrix_audio:
                if self.matrix_audio is None:
                    self.matrix_audio = MatrixAudio(self.graph)
                matrix = self.matrix_audio.view(ports)
                volumes = self.matrix_audio.volumes()
                if watch_matrix:
                    self.matrix_audio.watch(matrix)
            endpoints = routing_endpoints(ports, self.config)
            for item in endpoints:
                if item['role'] == 'output':
                    item['db'] = level_db(item['ports'])
                    item['channels_reversed'] = channels_reversed(item['ports'])
            layout, bypass = self.host.routing_layout(ports)
        matrix = external_matrix(matrix)
        # Encode each bypass lane alongside its edge instead of using tuple
        # keys in the API response.
        lanes = layout['bypasses']
        edges = [(*edge, lanes.get(edge[:2])) for edge in layout['edges']]
        layout = {key: layout[key] for key in ('nodes', 'width', 'height', 'headings', 'column_x')}
        layout['edges'] = edges
        return dict(ports=ports, matrix=matrix, matrix_volumes=volumes, endpoints=endpoints, monitor=monitor_enabled(),
                    bypassed=sorted(bypassed_sources()), levels=levels, layout=layout,
                    bypass_sources=bypass)

    def effect_panel(self, value):
        target = value.get('target', 'pre')
        if target == 'pre':
            return self.host.effects
        owner = self.host.post_fx.get(target)
        if owner is None or not owner.enabled:
            raise ValueError('Attiva prima POST FX')
        return owner.panel

    def command(self, value):
        if not isinstance(value, dict):
            raise ValueError('Comando non valido')
        kind = value.get('kind')
        try:
            if kind == 'loop':
                ident = number(value.get('loop'), 1, self.config['instances'], integer=True)
                action = value.get('action')
                if action not in ('record_play', 'overdub', 'pause', 'undo', 'clear'):
                    raise ValueError('Comando loop non valido')
                self.host.looper_command(ident, action)
            elif kind in ('loop-volume', 'loop-pan', 'loop-record-mode'):
                ident = number(value.get('loop'), 1, self.config['instances'], integer=True)
                from controls import LOOP_MIN_DB
                data = (dict(action=kind, pan=number(value.get('pan'), -100, 100)) if kind == 'loop-pan' else
                        dict(action=kind, db=number(value.get('db'), LOOP_MIN_DB, 0)) if kind == 'loop-volume'
                        else dict(action=kind, enabled=boolean(value.get('enabled'))))
                self.host.looper_command(ident, json.dumps(data))
            elif kind in ('master', 'drums'):
                action = value.get('action')
                if action not in ('start', 'pause', 'stop'):
                    raise ValueError('Comando trasporto non valido')
                self.host.looper_command(0 if kind == 'master' else 'drums', kind + ':' + action)
            elif kind == 'chocolate':
                letter = value.get('letter')
                held = boolean(value.get('held'))
                if letter not in ('A', 'B', 'C', 'D'):
                    raise ValueError('Comando Chocolate non valido')
                try:
                    status = json.loads(self.status_path.read_text())
                except (OSError, ValueError):
                    raise ValueError('Motore non disponibile')
                selection = configured_selection(self.config['instances'], self.config)
                selection.selected = status.get('selected', 1)
                if 'context' in value and (type(value['context']) is not type(selection.selected) or value['context'] != selection.selected):
                    raise ValueError('Il contesto Chocolate è cambiato: ripeti il comando')
                binding = next(item for item in gesture_bindings(selection)
                               if item['letter'] == letter and item['held'] == held)
                if not binding['available']:
                    raise ValueError('Comando Chocolate non assegnato')
                self.drums.send_engine(binding['action'])
            elif kind == 'context':
                context = value.get('context')
                if type(context) not in (int, str) or context not in ('drums', 0, 'editor', 'routing', *range(1, self.config['instances']+1)):
                    raise ValueError('Contesto non valido')
                self.drums.send_engine('select:' + str(context))
            elif kind == 'drum-settings':
                self.drum_settings(value.get('settings'))
            elif kind == 'device':
                panel = self.effect_panel(value)
                if value.get('device') not in panel.profiles:
                    raise ValueError('Dispositivo non valido')
                panel.choose_device(value['device'])
            elif kind == 'effect':
                panel = self.effect_panel(value)
                action = value.get('command')
                if not isinstance(action, dict) or action.get('op') not in ('patch-next', 'patch-previous', 'patch-select', 'patch-page', 'effect-next', 'effect-previous', 'toggle', 'parameters', 'set-parameters', 'select-effect'):
                    raise ValueError('Comando effetto non valido')
                panel.enqueue(action)
            elif kind == 'native-editor':
                if os.environ.get('FX_KIT_RASPBERRY') == '1':
                    raise ValueError('Usa i controlli effetti del client Web sul Raspberry Pi')
                target = value.get('target', 'pre')
                if target == 'pre':
                    self.host.effects.open_native()
                else:
                    owner = self.host.post_fx.get(target)
                    if owner is None or not owner.enabled:
                        raise ValueError('Attiva prima POST FX')
                    owner.editors.open()
            elif kind == 'post-fx':
                owner = self.host.post_fx.get(value.get('target'))
                if owner is None:
                    raise ValueError('POST FX non disponibile')
                owner.set_enabled(boolean(value.get('enabled')))
            elif kind == 'scene':
                scenes = self.host.scenes
                scenes.require_idle()
                action = value.get('action')
                name = value.get('name', '')
                if not isinstance(name, str) or len(name) > 128:
                    raise ValueError('Nome loop non valido')
                if action == 'new':
                    scenes.new()
                elif action == 'save':
                    scenes.save(name)
                elif action == 'load':
                    scenes.load(name)
                elif action == 'delete' and value.get('confirmed') is True:
                    scenes.delete_selected(name)
                else:
                    raise ValueError('Comando salvataggio non valido')
            elif kind in ('jack-connection', 'matrix-volume'):
                from app_resources import routing_modules
                from routing_labels import is_external_port
                from jack_graph import audio_connection_pairs
                from device_settings import isolated_jack
                from isolated_routing import desktop_matrix_request
                from matrix_audio import MatrixAudio
                pairs = audio_connection_pairs(value.get('pairs', [[value.get('source'), value.get('target')]]))
                kit_clients = routing_modules()
                if not all(is_external_port(name, kit_clients) for pair in pairs for name in pair):
                    raise ValueError('Scegli due porte JACK esterne')
                operation = 'gain' if kind == 'matrix-volume' else 'connection'
                setting = (number(value.get('db'), -60, MAX_GAIN_DB) if operation == 'gain'
                           else boolean(value.get('enabled')))
                if isolated_jack():
                    desktop_matrix_request(operation, pairs, setting)
                else:
                    if self.graph is None or not self.graph.alive:
                        self.routing()
                    if self.matrix_audio is None:
                        self.matrix_audio = MatrixAudio(self.graph)
                    self.matrix_audio.change(operation, pairs, setting)
            elif kind in ('routing', 'output-volume', 'output-order', 'input-pair'):
                ports = self.routing()['ports']
                names = value.get('ports')
                if not isinstance(names, list) or not 0 <= len(names) <= 2 or not all(isinstance(n, str) for n in names):
                    raise ValueError('Porte audio non valide')
                from isolated_routing import routing_settings
                with routing_settings():
                    if kind == 'routing':
                        from tonelib_inputs import select_endpoint
                        role = value.get('role')
                        active = None
                        if role == 'output' and 'enabled' in value:
                            if not names:
                                raise ValueError('Porta audio non valida')
                            active = boolean(value['enabled'])
                        select_endpoint(ports, role, names, self.config, active=active)
                        if role == 'input':
                            self.host.selection.candidate = tuple(names)
                    elif kind == 'input-pair':
                        from tonelib_inputs import set_input_pair
                        set_input_pair(ports, names, boolean(value.get('joined')))
                    else:
                        from output_level import set_level, MIN_DB
                        from tonelib_inputs import available_outputs
                        if names not in [pair for _, pair in available_outputs(ports, self.config)]:
                            raise ValueError('Uscita audio non disponibile')
                        if kind == 'output-order':
                            from output_level import set_channel_order
                            set_channel_order(names, boolean(value.get('reversed')))
                        else:set_level(names, number(value.get('db'), MIN_DB, MAX_GAIN_DB))
            elif kind == 'monitor':
                import device_settings
                device_settings.save(monitor_enabled=boolean(value.get('enabled')))
            elif kind == 'bypass':
                import device_settings
                choices=self.routing()['bypass_sources']
                if value.get('client') not in [item['client'] for item in choices]:
                    raise ValueError('Modulo audio non valido')
                device_settings.set_source_bypass(value['client'], boolean(value.get('enabled')))
            elif kind == 'tuner':
                client = value.get('client', 'legacy')
                if not isinstance(client, str) or not 1 <= len(client) <= 64:
                    raise ValueError('Client tuner non valido')
                if boolean(value.get('enabled')):
                    self.tuner_leases[client] = time.monotonic() + 10
                    if self.tuner is None:
                        self.tuner = subprocess.Popen([sys.executable, str(Path(__file__).with_name('tuner_service.py'))],
                                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                        os.set_blocking(self.tuner.stdout.fileno(), False)
                else:
                    self.tuner_leases.pop(client, None)
                    self.poll_tuner()
            else:
                raise ValueError('Comando non disponibile')
            if kind not in ('tuner', 'effect', 'scene'):
                self.drums.status.notify('Comando inviato')
            return {'ok': True}
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self.drums.status.notify(str(exc))
            raise

    def drum_settings(self, settings):
        from drum_patterns import FILL_INTERVALS
        from stop_fade import MAX_SECONDS
        if not isinstance(settings, dict) or not settings:
            raise ValueError('Impostazioni batteria non valide')
        player = self.drums.player
        if settings.keys() == {'db'}:
            player.set_db(number(settings['db'], -40, MAX_GAIN_DB))
            return
        limits = {'tempo': (30,240), 'bars': (1,32), 'intro': (0,2)}
        allowed = {*limits, 'pattern', 'kit', 'fills', 'db', 'quantized', 'stop_fade_seconds'}
        if settings.keys() - allowed:
            raise ValueError('Impostazione batteria sconosciuta')
        for key, val in settings.items():
            if key in limits:
                number(val, *limits[key], integer=True)
            elif key in ('pattern', 'kit'):
                choices = player.patterns if key == 'pattern' else player.kits
                if not isinstance(val, str) or val not in choices:
                    raise ValueError('Kit o groove non disponibile')
            elif key == 'fills':
                if type(val) is not int or val not in FILL_INTERVALS:
                    raise ValueError('Intervallo Fill non valido')
            elif key == 'quantized':
                boolean(val)
            else:
                number(val, -40 if key == 'db' else 0, MAX_GAIN_DB if key == 'db' else MAX_SECONDS)
        values = {**self.drums.scene_settings(), **settings}
        if 'pattern' in settings and 'tempo' not in settings:
            values['tempo'] = player.patterns[values['pattern']]['tempo']
        self.drums.restore_scene(values)
        # Apply the live gain through the shared player, including a running fade.
        player.set_db(values['db'])
        self.drums.settings_changed()

    def poll_tuner(self):
        if self.tuner is None:
            return
        now = time.monotonic()
        self.tuner_leases = {
            client: expiry for client, expiry in self.tuner_leases.items() if expiry > now
        }
        if not self.tuner_leases or self.tuner.poll() is not None:
            self.stop_tuner()
            return
        try:
            while True:
                chunk = os.read(self.tuner.stdout.fileno(), 65536)
                if not chunk:
                    break
                self.tuner_buffer += chunk
        except BlockingIOError:
            pass
        lines = self.tuner_buffer.split(b'\n')
        self.tuner_buffer = lines.pop()
        if lines:
            try:
                self.pitch = json.loads(lines[-1])
                issue = self.pitch.get('error')
                if issue:
                    self.drums.status.set_text('Tuner · ' + issue)
            except ValueError:
                pass

    def stop_tuner(self):
        if self.tuner is not None:
            self.tuner.terminate()
            try:
                self.tuner.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.tuner.kill()
                self.tuner.wait()
            self.tuner.stdout.close()
            self.tuner = None
        self.tuner_buffer = b''
        self.pitch = {}

    def close(self):
        self.stop_tuner()
        if self.matrix_audio:
            self.matrix_audio.close()
            self.matrix_audio = None
        if self.graph:
            self.graph.close()
            self.graph = None
