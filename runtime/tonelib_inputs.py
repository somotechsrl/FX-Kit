"""Shared JACK capture discovery, exclusive source selection and kit return policy."""
import re
import device_settings
from app_resources import routing_clients,PC_CAPTURE_CLIENT,PC_PLAYBACK_CLIENT

ARDOUR_TRACK='FX-Kit'
ARDOUR_NAME=r'ardour(-?[0-9][a-zA-Z0-9.~+-]*)?'


def graph():
    from jack_graph import JackGraph
    if hasattr(graph,'client') and not graph.client.alive:
        graph.client.close();del graph.client
    if not hasattr(graph,'client'):graph.client=JackGraph('FXKit_InputDiscovery')
    return graph.client.read()


def ardour_active(ports):return any(re.fullmatch(ARDOUR_NAME,name.partition(':')[0],re.I) for name in ports)


def capture_sources(ports):
    excluded=set(routing_clients())|{PC_PLAYBACK_CLIENT}
    result=[]
    for name,data in sorted(ports.items()):
        client,_,label=name.partition(':')
        if not data.get('output') or not data.get('audio',True) or client in excluded or re.fullmatch(ARDOUR_NAME,client,re.I):continue
        if any(word in label.lower() for word in ('playback','monitor','midi','common_out')):continue
        if data.get('physical',False) or client==PC_CAPTURE_CLIENT:result.append(name)
    return result


def available_inputs(ports,selected=()):
    sources=capture_sources(ports);paired=tuple(selected) if len(selected)==2 and all(port in sources for port in selected) else ()
    label=lambda port:('PC · '+port.rsplit('_',1)[-1] if port.partition(':')[0]==PC_CAPTURE_CLIENT else re.sub(r' · capture_([0-9]+)$',r' · \1',port.replace(':',' · ',1)))
    result=[(label(port),[port]) for port in sources if port not in paired]
    if paired:result.insert(0,(' + '.join(label(port) for port in paired),list(paired)))
    return result


def selected_direct_input(ports=None):return device_settings.load().get('direct_input') or []


def tonelib_inputs(ports):
    selected=selected_direct_input();available=set(capture_sources(ports))
    if not 1<=len(selected)<=2 or any(port not in available for port in selected):return [set(),set()]
    return [{port} for port in (selected+selected)[:2]]


def default_outputs(ports):
    outputs=sorted(name for name,data in ports.items() if name.startswith(PC_PLAYBACK_CLIENT+':') and not data.get('output') and data.get('audio',True))
    return outputs[:2] if len(outputs)>=2 else [name for name in ('system:playback_1','system:playback_2') if name in ports]


def exclusive_ardour_inputs(ports,config,drums_client):
    """Restrict the kit return track only; other Ardour tracks are user-owned."""
    if not config.get('ardour_return_only',False):return set()
    from multi_loop import instance
    returns={f'{instance(config,n)["config"]["jack_client"]}:common_out_{channel}' for n in range(1,config.get('instances',1)+1) for channel in (1,2)}
    returns.update(name for name,data in ports.items() if name.startswith(drums_client+':') and data.get('output'))
    removed=set()
    for target,data in ports.items():
        client,_,label=target.partition(':');match=re.fullmatch(r'(.+)/audio_in [1-9][0-9]*',label)
        if data.get('output') or not data.get('audio',True) or not match or not re.fullmatch(ARDOUR_NAME,client,re.I):continue
        if match[1]!=config.get('ardour_track',ARDOUR_TRACK):continue
        for source in data.get('connections',[]):
            if source not in ports or not ports[source].get('audio',True):continue
            if source.partition(':')[0]==client:continue
            if source not in returns:removed.add((source,target))
    return removed
