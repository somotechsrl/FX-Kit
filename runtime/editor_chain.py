"""Configured native editor chain, using the shared input and looper engines."""
import errno, json, signal, time
from app_resources import APPS, application_id, application_root
from jack_graph import JackGraph
from multi_loop import instance
from output_level import OUTPUT_CLIENT,bus_ports
from tonelib_inputs import tonelib_inputs,exclusive_ardour_inputs,output_routes
import post_fx
from device_settings import bypassed_sources,monitor_enabled


def processor_ports(editors):
    """Collect ports from explicitly owned processors, never external editors."""
    return ({port for editor in editors for port in editor.get('inputs',[])},
            {port for editor in editors for port in editor.get('outputs',[])})


def plan(graph, config, editor, drums_client,enabled=True,post_enabled=(),owned_editors=()):
    inputs=tonelib_inputs(graph)
    bypassed=bypassed_sources()
    owned_inputs,owned_outputs=processor_ports(owned_editors)
    if enabled:
        owned_inputs.update(editor['inputs']);owned_outputs.update(editor['outputs'])
    wanted=set()
    # Mono editors receive both channels at their sole input; stereo mappings
    # remain channel-preserving. The mapping is part of the application profile.
    for channel,target in enumerate(editor['input_channels'] if enabled else []):
        wanted.update((source,target) for source in inputs[channel])
    if config.get('direct_pre_monitor'):
        owned_inputs.update(bus_ports(graph,OUTPUT_CLIENT,False))
        if enabled and monitor_enabled():
            wanted.update(output_routes(graph,list(zip(editor['outputs'],(1,2)))))
    for number in range(1,config['instances']+1):
        rack=post_fx.Rack(number)
        client=instance(config,number)['config']['jack_client']
        returns=[]
        inputs,outputs=rack.ports(post_enabled)
        owned_inputs.update(inputs);owned_outputs.update(outputs)
        for channel in (1,2):
            target=f'{client}:common_in_{channel}';owned_inputs.add(target)
            if enabled:wanted.add((editor['outputs'][channel-1],target))
            source=f'{client}:common_out_{channel}';owned_outputs.add(source);returns.append((source,channel))
        wanted.update(rack.routes(graph,returns,post_enabled))
    drums=post_fx.drum_sources(graph,drums_client)
    rack=post_fx.Rack(post_fx.DRUMS)
    inputs,outputs=rack.ports(post_enabled)
    owned_inputs.update(inputs);owned_outputs.update(outputs)
    owned_outputs.update(port for port,_ in drums)
    if drums_client not in bypassed:wanted.update(rack.routes(graph,drums,post_enabled))
    wanted={(a,b) for a,b in wanted if a in graph and b in graph}
    existing={(a,b) for b in owned_inputs if b in graph for a in graph[b]['connections']}
    existing|={(a,b) for a in owned_outputs if a in graph for b in graph[a]['connections']}
    return wanted-existing,(existing-wanted)|exclusive_ardour_inputs(graph,config,drums_client)


def apply_processor_routes(client, added, removed, editor):
    """Break competing processor routes before making the new signal path."""
    inputs=set(editor['inputs'])
    outputs=set(editor['outputs'])
    processor_targets={target for source,target in added if source in outputs}
    competing={(source,target) for source,target in removed
               if source in outputs or target in inputs or target in processor_targets}
    # Disconnect paths that could sum or feed back while JACK updates the graph.
    for source,target in sorted(competing):
        result=client.lib.jack_disconnect(client.client,source.encode(),target.encode())
        if result not in (0,errno.ENOENT):
            return
    for source,target in sorted(added):
        result=client.lib.jack_connect(client.client,source.encode(),target.encode())
        if result not in (0,errno.EEXIST):
            return
    for source,target in sorted(removed-competing):
        client.lib.jack_disconnect(client.client,source.encode(),target.encode())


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
