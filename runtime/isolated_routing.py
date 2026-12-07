"""Project JACK desktop endpoints onto the private audio graph."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket

import device_settings
from jack_isolated import CAPTURE, PLAYBACK
from output_level import level_db


def read_desktop_graph():
    try:
        path = Path(os.environ['FX_KIT_ISOLATED_JACK']) / 'desktop-ports.json'
        return json.loads(path.read_text())
    except (OSError, KeyError, ValueError):
        return {}


def desktop_matrix_request(operation, pairs=None, value=None):
    path = Path(os.environ['FX_KIT_ISOLATED_JACK']) / 'routing.sock'
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as connection:
        connection.settimeout(1)
        connection.connect(str(path))
        connection.sendall(json.dumps([operation, pairs, value]).encode())
        result = json.loads(connection.recv(4096))
    if 'error' in result:
        raise ValueError(result['error'])


@contextmanager
def routing_settings():
    if device_settings.isolated_jack():
        with device_settings.using(device_settings.desktop_routing_path()):
            yield
    else:
        yield


def project_ports(internal, desktop):
    bridge = set(CAPTURE + PLAYBACK)
    ports = {**desktop.get('ports', {}), **internal}
    ports = {name: dict(data, connections=[target for target in data['connections'] if target not in bridge])
             for name, data in ports.items() if name not in bridge}

    def connect(source, target):
        if source in ports and target in ports:
            if target not in ports[source]['connections']:
                ports[source]['connections'].append(target)
            if source not in ports[target]['connections']:
                ports[target]['connections'].append(source)

    for name, sources in zip(CAPTURE, desktop.get('inputs', ())):
        for source in sources:
            for target in internal.get(name, {}).get('connections', ()):
                connect(source, target)
    for output in desktop.get('outputs', ()):
        for name, targets in zip(PLAYBACK, output['connections']):
            for source in internal.get(name, {}).get('connections', ()):
                for target in targets:
                    connect(source, target)
    return ports


def desktop_levels(state, desktop):
    if not state:
        return state
    mix = next((item['peaks'] for item in state.get('outputs', ()) if item['ports'] == PLAYBACK), [])
    return dict(state, outputs=[
        dict(ports=output['ports'], peaks=[max(-121., peak + level_db(output['ports'])) for peak in mix])
        for output in desktop.get('outputs', ()) if any(output['connections'])
    ])
