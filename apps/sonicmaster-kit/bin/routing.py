"""Pocket Master USB into SooperLooper, with the kit return sent to Ardour."""
import ctypes as C
import json
import os
from pathlib import Path
import re
import signal
import time
import sys
sys.path.insert(0, "/opt/fx-kit/runtime")
from tonelib_inputs import ARDOUR_TRACK, tonelib_inputs, load_controls

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT/'config/kit.json').read_text())


def plan(graph, track=ARDOUR_TRACK, client='SonicMaster_Looper', ardour=False, input_source='pocket'):
    wanted = []
    owned = []
    def edge(source, target):
        if source in graph and target in graph:
            wanted.append((source, target))
    for i in (1, 2):
        target = f'{client}:common_in_{i}'
        owned.append(target)
        sources = {f'PocketMaster_in:capture_{i}'} if input_source=='pocket' else tonelib_inputs(graph,track,load_controls())[i-1]
        for source in sources:edge(source,target)
    daw = all(f'ardour:{track}/audio_in {i}' in graph for i in (1, 2))
    daw_active = ardour or any(re.fullmatch(r'ardour(-?[0-9][a-zA-Z0-9.~+-]*)?', name.partition(':')[0], re.I) for name in graph)
    for i, channel in ((1, 'FL'), (2, 'FR')):
        source = f'{client}:common_out_{i}'
        edge(source, f'ardour:{track}/audio_in {i}' if daw else f'PipeWire:capture_{"FR" if i == 2 else "FL"}')
        if not daw_active:
            edge(source, f'PipeWire:capture_{channel}')
    # Backing tracks join the monitored mix after the looper, so they are not
    # recorded into loops. Their output cannot feed the Pocket capture ports.
    for name, data in graph.items():
        if name.startswith('SonicMaster_Backing:') and data['output']:
            i = 2 if name.endswith(('_2', '_FR', 'out_2')) else 1
            edge(name, f'ardour:{track}/audio_in {i}' if daw else f'PipeWire:capture_{"FR" if i == 2 else "FL"}')
            if not daw_active:
                edge(name, f'PipeWire:capture_{"FR" if i == 2 else "FL"}')
    disconnect = []
    for name, data in graph.items():
        if name in owned:
            disconnect.extend((source, name) for source in data['connections'] if (source, name) not in wanted)
        if name.startswith((client+':', 'SonicMaster_Backing:')) and data['output']:
            disconnect.extend((name, dest) for dest in data['connections'] if (name, dest) not in wanted)
    connect = [(source, dest) for source, dest in wanted if dest not in graph[source]['connections']]
    return connect, disconnect


from jack_graph import JackGraph


def main():
    graph = JackGraph()
    signal.signal(signal.SIGTERM, lambda *_:setattr(graph, 'alive', False))
    signal.signal(signal.SIGINT, lambda *_:setattr(graph, 'alive', False))
    try:
        while graph.alive:
            connect, disconnect = plan(graph.read(), CONFIG['ardour_track'], CONFIG['jack_client'], input_source=CONFIG.get('audio_source','pocket'))
            for fn, edges in ((graph.lib.jack_disconnect, disconnect), (graph.lib.jack_connect, connect)):
                for source, target in edges:
                    fn(graph.client, source.encode(), target.encode())
            time.sleep(.3)
    finally:
        graph.close()


if __name__ == '__main__':
    main()
