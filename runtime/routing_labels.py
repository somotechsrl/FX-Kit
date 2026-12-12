"""Human-readable labels for the audio ports in the JACK matrix."""
import re
import json
from pathlib import Path

from app_resources import routing_modules
from device_settings import playback_label


CLIENT_LABELS = json.loads(Path(__file__).with_name('audio_device_labels.json').read_text())

CHANNEL_PORT = re.compile(
    r'(?:common_|audio[ _-])?(?:input|output|capture|playback|in|out|send|receive)'
    r'(?:_jackaudio(?:sink|src)\d+)?[ _-]?(\d+|FL|FR|L|R|left|right)', re.I)


def is_external_port(name, kit_clients):
    client = name.partition(':')[0]
    return client not in kit_clients and client != 'FX-Kit' and not client.startswith('FXKit_')


def external_matrix(ports):
    kit_clients = routing_modules()
    matrix = {}
    for name, info in ports.items():
        if not info['audio'] or not is_external_port(name, kit_clients):
            continue
        client, _, port = name.partition(':')
        device_name = re.sub(r'_(?:in|out)$', '', client, flags=re.I)
        label = (playback_label() if device_name == 'system' else None) or CLIENT_LABELS.get(device_name, device_name.replace('_', ' '))
        track, _, terminal = port.rpartition('/')
        channel = CHANNEL_PORT.fullmatch(terminal)
        stereo = None
        if channel:
            value = channel[1].lower()
            if value.isdigit():
                detail = ('Canale ', value)
                side = {'1': 0, '2': 1}.get(value)
            else:
                side = 0 if value in ('fl', 'l', 'left') else 1
                detail = ('Sinistra' if side == 0 else 'Destra', '')
            if side is not None:
                stem = terminal[:channel.start(1)].rstrip(' _-')
                stereo = ([client, track, stem, value.isdigit()], side)
        else:
            detail = (terminal.replace('_', ' '), '')
        connections = [peer for peer in info['connections'] if is_external_port(peer, kit_clients)]
        matrix[name] = dict(info, connections=connections,
                            label=dict(client=label, track=track, detail=detail, stereo=stereo))
    return matrix
