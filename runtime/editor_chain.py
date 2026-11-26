"""Configured native editor chain, using the shared input and looper engines."""
import json, os, signal, sys, time
from pathlib import Path
from app_resources import APPS, application_id, application_root
from jack_graph import JackGraph
from multi_loop import instance
from tonelib_inputs import tonelib_inputs, ardour_active, default_outputs,exclusive_ardour_inputs


def plan(graph, config, editor, drums_client,enabled=True):
    inputs=tonelib_inputs(graph)
    wanted=set(); owned_inputs=set(editor['inputs']) if enabled else set(); owned_outputs=set(editor['outputs']) if enabled else set()
    # Mono editors receive both channels at their sole input; stereo mappings
    # remain channel-preserving. The mapping is part of the application profile.
    for channel,target in enumerate(editor['input_channels'] if enabled else []):
        wanted.update((source,target) for source in inputs[channel])
    clients=[instance(config,i)['config']['jack_client'] for i in range(1,config['instances']+1)]
    returns=[]
    for client in clients:
        for channel in (1,2):
            target=f'{client}:common_in_{channel}';owned_inputs.add(target)
            if enabled:wanted.add((editor['outputs'][channel-1],target))
            source=f'{client}:common_out_{channel}';owned_outputs.add(source);returns.append((source,channel))
    for port,data in graph.items():
        if port.startswith(drums_client+':') and data['output']:
            owned_outputs.add(port);returns.append((port,2 if port.endswith(('_2','_FR')) else 1))
    for source,channel in returns:
        targets=[name for name in graph if name.endswith(f':{config["ardour_track"]}/audio_in {channel}')]
        if not ardour_active(graph):
            outputs=default_outputs(graph)
            targets+=outputs[channel-1:channel]
        wanted.update((source,target) for target in targets)
    wanted={(a,b) for a,b in wanted if a in graph and b in graph}
    existing={(a,b) for b in owned_inputs if b in graph for a in graph[b]['connections']}
    existing|={(a,b) for a in owned_outputs if a in graph for b in graph[a]['connections']}
    return wanted-existing,(existing-wanted)|exclusive_ardour_inputs(graph,config,drums_client)


def main():
    info=APPS[application_id()];config=json.loads((application_root()/'config/kit.json').read_text())
    running=[True];graph=None
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:running.__setitem__(0,False))
    try:
        while running[0]:
            try:
                if graph is None:graph=JackGraph(info['name']+'_Routes')
                if not graph.alive:graph.close();graph=None;continue
                added,removed=plan(graph.read(),config,info['audio_editor'],info['drums_client'])
                for fn,edges in ((graph.lib.jack_disconnect,removed),(graph.lib.jack_connect,added)):
                    for a,b in edges:fn(graph.client,a.encode(),b.encode())
            except (OSError,ValueError) as exc:print('Routing:',exc,flush=True)
            time.sleep(.2)
    finally:
        if graph:graph.close()


if __name__=='__main__':main()
