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


def available_inputs(ports,selected=(),groups=None):
    sources=capture_sources(ports);paired=tuple(selected) if len(selected)==2 and all(port in sources for port in selected) else ()
    # Port grouping is inventory, not a consequence of the active connection.
    if groups is not None:
        if paired and paired not in groups:groups.append(paired)
        pairs=[pair for pair in groups if all(port in sources for port in pair)]
    else:pairs=[paired] if paired else []
    label=lambda port:('PC · '+port.rsplit('_',1)[-1] if port.partition(':')[0]==PC_CAPTURE_CLIENT else re.sub(r' · capture_([0-9]+)$',r' · \1',port.replace(':',' · ',1)))
    members={port for pair in pairs for port in pair}
    result=[(label(port),[port]) for port in sources if port not in members]
    for pair in pairs:result.insert(0,(' + '.join(label(port) for port in pair),list(pair)))
    return result


def selected_direct_input(ports=None):return device_settings.load().get('direct_input') or []


def tonelib_inputs(ports):
    selected=selected_direct_input();available=set(capture_sources(ports))
    if not 1<=len(selected)<=2 or any(port not in available for port in selected):return [set(),set()]
    return [{port} for port in (selected+selected)[:2]]


def default_outputs(ports):
    outputs=sorted(name for name,data in ports.items() if name.startswith(PC_PLAYBACK_CLIENT+':') and not data.get('output') and data.get('audio',True))
    return outputs[:2] if len(outputs)>=2 else [name for name in ('system:playback_1','system:playback_2') if name in ports]


def available_outputs(ports,config=None):
    """Physical/desktop playback pairs and the configured DAW return only."""
    track=(config or {}).get('ardour_track',ARDOUR_TRACK)
    groups={}
    for name,data in ports.items():
        client,_,label=name.partition(':')
        daw=bool(re.fullmatch(ARDOUR_NAME,client,re.I) and re.fullmatch(re.escape(track)+r'/audio_in [1-9][0-9]*',label))
        if data.get('output') or not data.get('audio',True):continue
        if not (data.get('physical') or client==PC_PLAYBACK_CLIENT or daw):continue
        key=(client,label.rpartition('/')[0])
        groups.setdefault(key,[]).append(name)
    def natural(name):return [int(part) if part.isdigit() else part for part in re.split(r'(\d+)',name)]
    result=[]
    for group,names in sorted(groups.items()):
        names.sort(key=natural)
        for start in range(0,len(names),2):
            pair=names[start:start+2]
            result.append((group[0],pair))
    return result


def selected_outputs(ports,config=None):
    """An explicit missing/muted destination stays silent, without fallback."""
    prefs=device_settings.load()
    if 'direct_output' in prefs:
        selected=prefs['direct_output']
        choices=[names for _,names in available_outputs(ports,config)]
        return selected if selected in choices else []
    track=(config or {}).get('ardour_track',ARDOUR_TRACK)
    daw=[names for _,names in available_outputs(ports,config) if names[0].endswith(':'+track+'/audio_in 1')]
    return daw[0] if daw else default_outputs(ports)


def output_routes(ports,sources,config=None):
    from output_level import bus_ports,OUTPUT_CLIENT
    channels=bus_ports(ports,OUTPUT_CLIENT,False)
    return {(source,channels[channel-1]) for source,channel in sources
            if source in ports and channel<=len(channels)}


def routing_endpoints(ports,config=None,input_groups=None):
    selected_input=selected_direct_input();selected_output=selected_outputs(ports,config)
    return [dict(role=role,ports=names,label=label,selected=names==selected)
            for role,choices,selected in (('input',available_inputs(ports,selected_input,input_groups),selected_input),
                                          ('output',available_outputs(ports,config),selected_output))
            for label,names in choices]


def select_endpoint(ports,role,names,config=None):
    """One persisted endpoint per direction; validate against current JACK ports."""
    choices=available_inputs(ports,selected_direct_input()) if role=='input' else available_outputs(ports,config) if role=='output' else None
    if choices is None:raise ValueError('Direzione audio non valida')
    names=list(names)
    valid_input=role=='input' and 1<=len(names)<=2 and len(set(names))==len(names) and all(name in capture_sources(ports) for name in names)
    if names and not valid_input and names not in [choice for _,choice in choices]:raise ValueError('Porta audio non più disponibile')
    device_settings.save(**{('direct_input' if role=='input' else 'direct_output'):names})


def exclusive_ardour_inputs(ports,config,drums_client):
    """Restrict the kit return track only; other Ardour tracks are user-owned."""
    if not config.get('ardour_return_only',False):return set()
    from multi_loop import instance
    returns={f'{instance(config,n)["config"]["jack_client"]}:common_out_{channel}' for n in range(1,config.get('instances',1)+1) for channel in (1,2)}
    returns.update(name for name,data in ports.items() if name.startswith(drums_client+':') and data.get('output'))
    from output_level import bus_ports,OUTPUT_CLIENT
    returns.update(bus_ports(ports,OUTPUT_CLIENT,True))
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
