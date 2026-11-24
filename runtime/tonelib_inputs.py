"""Shared Ardour input discovery and app-local exclusive solo routing policy."""
import json
import fcntl
import os
from pathlib import Path
import re
import socket
import tempfile

ARDOUR_TRACK = 'FX-Kit'
ARDOUR_NAME = r'ardour(-?[0-9][a-zA-Z0-9.~+-]*)?'


def settings_path():
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/((os.environ.get('FX_KIT_APP') or 'tlzoom-kit')+'/audio-inputs.json')


def graph():
    from app_resources import APPS, application_id
    if APPS[application_id()].get('graph_backend')=='native' or os.environ.get('FX_KIT_APP') in ('sonicmaster-kit','triple-looper-kit'):
        from jack_graph import JackGraph
        if hasattr(graph,'client') and not graph.client.alive:
            graph.client.close();del graph.client
        if not hasattr(graph,'client'):graph.client=JackGraph('FXKit_InputDiscovery')
        return graph.client.read()
    state = Path(os.environ.get('XDG_RUNTIME_DIR', '/tmp'))/f'jack-hooks-{os.getuid()}'
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
        stream.settimeout(.2)
        stream.connect(str(state/('tlzoom-monitor-graph.sock' if os.environ.get('FX_KIT_APP')=='tlzoom-kit' else 'monitor-graph.sock')))
        stream.sendall(b'graph\n')
        data = b''
        while not data.endswith(b'\n'):
            part = stream.recv(65536)
            if not part:
                raise OSError('Graph service closed')
            data += part
        return json.loads(data)['ports']


def ardour_active(g):
    return any(re.fullmatch(ARDOUR_NAME, port.partition(':')[0], re.I) for port in g)


def input_routes(g, track=ARDOUR_TRACK):
    routes = {}
    for port, data in g.items():
        client, _, name = port.partition(':')
        match = re.fullmatch(r'(.+)/audio_in ([1-9][0-9]*)', name)
        if not re.fullmatch(ARDOUR_NAME, client, re.I) or not match or match[1] == track:
            continue
        if not data.get('output', False):
            routes.setdefault(client+':'+match[1], {})[int(match[2])] = data['connections']
    return routes


def load_controls(path=None):
    try:
        data = (path or settings_path()).read_text()
    except FileNotFoundError:
        return {'solo': None}
    value = json.loads(data)
    if not isinstance(value, dict) or 'solo' not in value or (value['solo'] is not None and not isinstance(value['solo'], str)):
        raise ValueError('Controlli ingressi ToneLib non validi')
    muted=value.get('muted_tracks',[])
    if not isinstance(muted,list) or any(not isinstance(name,str) for name in muted):
        raise ValueError('Stato Mute non valido')
    return {'solo': value['solo'], 'muted_tracks': muted}


def save_controls(controls, path=None):
    path = path or settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(controls, stream)
            stream.write('\n')
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def update_controls(changes, path=None):
    """Merge concurrent mixer/source updates without losing either control."""
    path=path or settings_path()
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        controls=load_controls(path)
        controls.update(changes)
        save_controls(controls,path)
    return controls


def tonelib_inputs(g, track=ARDOUR_TRACK, controls=None):
    """Mirror enabled input sources, excluding the kit's own audio outputs."""
    from app_resources import APPS, application_id, application_root
    info=APPS[application_id()]
    excluded=set(info.get('editor_clients',[])) | {info['drums_client']}
    try:
        config=json.loads((application_root()/'config/kit.json').read_text())
        from multi_loop import instance
        excluded.update(instance(config,i)['config']['jack_client'] for i in range(1,config.get('instances',1)+1))
    except (OSError,ValueError,KeyError):pass
    channels = [set(), set()]
    routes = input_routes(g, track)
    if controls is None:
        try:
            controls = load_controls()
        except (OSError, ValueError):
            return channels
    for route, inputs in routes.items():
        if route != controls['solo'] or route.partition(':')[2] in controls.get('muted_tracks',[]):
            continue
        for number, sources in inputs.items():
            targets = (0, 1) if len(inputs) == 1 else ((number-1) % 2,)
            for source in sources:
                if source not in g or not g[source].get('output', False):
                    continue
                client, _, name = source.partition(':')
                if client in excluded or client in ('JUCEJack', 'TLZoom_Looper', 'TLZoom_Drums'):
                    continue
                if re.fullmatch(ARDOUR_NAME, client, re.I) and name.startswith(track+'/'):
                    continue
                for target in targets:
                    channels[target].add(source)
    return channels
