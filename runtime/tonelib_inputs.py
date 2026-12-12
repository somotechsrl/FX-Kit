"""Shared JACK capture discovery, exclusive source selection and kit return policy."""
import re
import device_settings
from desktop_audio import bridge_label
from app_resources import routing_clients,PC_CAPTURE_CLIENT,PC_PLAYBACK_CLIENT,DEVICE_CAPTURE_CLIENT,is_device_capture_client

ARDOUR_TRACK='FX-Kit'
ARDOUR_NAME=r'ardour(-?[0-9][a-zA-Z0-9.~+-]*)?'
PIPEWIRE_INPUTS=('PipeWire:playback_FL','PipeWire:playback_FR')
PIPEWIRE_OUTPUTS=('PipeWire:capture_FL','PipeWire:capture_FR')


def graph():
    from jack_graph import JackGraph
    if hasattr(graph,'client') and not graph.client.alive:
        graph.client.close();del graph.client
    if not hasattr(graph,'client'):graph.client=JackGraph('FXKit_InputDiscovery')
    return graph.client.read()


def ardour_active(ports):return any(re.fullmatch(ARDOUR_NAME,name.partition(':')[0],re.I) for name in ports)


def pipewire_pair_available(ports,pair,output):
    return all(name in ports and bool(ports[name].get('output'))==output and ports[name].get('audio',True)
               for name in pair)


def capture_sources(ports):
    excluded=set(routing_clients())|{PC_PLAYBACK_CLIENT}
    if pipewire_pair_available(ports,PIPEWIRE_INPUTS,True):excluded.add(PC_CAPTURE_CLIENT)
    result=[]
    for name,data in sorted(ports.items()):
        client,_,label=name.partition(':')
        if data.get('dummy'):continue
        if not data.get('output') or not data.get('audio',True) or client in excluded or re.fullmatch(ARDOUR_NAME,client,re.I):continue
        if name in PIPEWIRE_INPUTS:
            result.append(name)
            continue
        if any(word in label.lower() for word in ('playback','monitor','midi','common_out')):continue
        if data.get('physical',False) or client==PC_CAPTURE_CLIENT or is_device_capture_client(client):result.append(name)
    return result


def input_pairs(prefs):
    saved=prefs.get('input_groups',[])
    pairs=[tuple(pair) for pair in saved if isinstance(pair,list) and len(pair)==2
           and all(isinstance(port,str) for port in pair) and pair[0]!=pair[1]] if isinstance(saved,list) else []
    selected=prefs.get('direct_input') or []
    if len(selected)==2 and len(set(selected))==2 and not any(set(selected).intersection(pair) for pair in pairs):
        pairs.append(tuple(selected))
    return pairs


def input_pair_candidate(port,sources):
    match=re.fullmatch(r'(.+?)([12])',port)
    if not match or match[1][-1].isdigit():return ()
    pair=(match[1]+'1',match[1]+'2')
    return pair if all(name in sources for name in pair) else ()


def available_inputs(ports,selected=()):
    sources=capture_sources(ports)
    pipewire_available=all(port in sources for port in PIPEWIRE_INPUTS)
    sources=[port for port in sources if port not in PIPEWIRE_INPUTS]
    prefs=device_settings.load()
    if selected:prefs['direct_input']=selected
    pairs=[pair for pair in input_pairs(prefs) if all(port in sources for port in pair)]
    labels={PC_CAPTURE_CLIENT:bridge_label()}
    from hardware import audio_input_inventory
    native_clients={item.get('client') for item in audio_input_inventory()}
    for client in {port.partition(':')[0] for port in sources}:
        if is_device_capture_client(client) or client in native_clients:labels[client]=device_settings.capture_label(client)
    def label(port):
        client,_,name=port.partition(':')
        if client==PC_CAPTURE_CLIENT:return labels[client]+' · '+port.rsplit('_',1)[-1]
        title=labels.get(client,client)+' · '+name
        return re.sub(r' · capture_([0-9]+)$',r' · \1',title)
    members={port for pair in pairs for port in pair}
    result=[(label(port),[port]) for port in sources if port not in members]
    for pair in pairs:result.insert(0,(' + '.join(label(port) for port in pair),list(pair)))
    if pipewire_available:result.append(('PipeWire',list(PIPEWIRE_INPUTS)))
    return result


def selected_direct_input(ports=None):
    selected=device_settings.load().get('direct_input') or []
    if ports is not None and selected and all(port.startswith(PC_CAPTURE_CLIENT+':') for port in selected):
        if pipewire_pair_available(ports,PIPEWIRE_INPUTS,True):return list(PIPEWIRE_INPUTS)
    return selected


def tonelib_inputs(ports):
    selected=selected_direct_input(ports);available=set(capture_sources(ports))
    if not 1<=len(selected)<=2 or any(port not in available for port in selected):return [set(),set()]
    return [{port} for port in (selected+selected)[:2]]


def default_outputs(ports):
    outputs=sorted(name for name,data in ports.items() if name.startswith(PC_PLAYBACK_CLIENT+':') and not data.get('output') and data.get('audio',True))
    system=[name for name in ('system:playback_1','system:playback_2') if name in ports and not ports[name].get('dummy')]
    if (len(outputs)>=2 or not system) and pipewire_pair_available(ports,PIPEWIRE_OUTPUTS,False):return list(PIPEWIRE_OUTPUTS)
    return outputs[:2] if len(outputs)>=2 else system


def available_outputs(ports,config=None):
    """Physical and software playback pairs, with a dedicated Ardour return."""
    from app_resources import routing_modules
    from routing_labels import is_external_port

    kit_clients = routing_modules()
    track=(config or {}).get('ardour_track',ARDOUR_TRACK)
    pipewire_available=pipewire_pair_available(ports,PIPEWIRE_OUTPUTS,False)
    groups={}
    for name,data in ports.items():
        client,_,label=name.partition(':')
        ardour = re.fullmatch(ARDOUR_NAME, client, re.I)
        daw = ardour and re.fullmatch(re.escape(track)+r'/audio_in [1-9][0-9]*', label)
        if data.get('output') or not data.get('audio',True) or data.get('dummy'):continue
        if name in PIPEWIRE_OUTPUTS:continue
        if pipewire_available and client==PC_PLAYBACK_CLIENT:continue
        if client != PC_PLAYBACK_CLIENT and not is_external_port(name, kit_clients):continue
        if ardour and not daw:continue
        key=(client,label.rpartition('/')[0])
        groups.setdefault(key,[]).append(name)
    def natural(name):return [int(part) if part.isdigit() else part for part in re.split(r'(\d+)',name)]
    result=[]
    for group,names in sorted(groups.items()):
        title=bridge_label() if group[0]==PC_PLAYBACK_CLIENT else (
            device_settings.playback_label() if group[0]=='system' else None) or group[0]
        names.sort(key=natural)
        suffixes=[re.search(r'([0-9]+)$',name) for name in names]
        if all(match and int(match[1])>0 for match in suffixes):
            pairs={}
            for name,match in zip(names,suffixes):
                pairs.setdefault((int(match[1])-1)//2,[]).append(name)
            result.extend((title,pair) for pair in pairs.values())
        else:
            result.extend((title,names[start:start+2]) for start in range(0,len(names),2))
    if pipewire_available:
        result.append(('PipeWire',list(PIPEWIRE_OUTPUTS)))
    return result


def configured_outputs(ports,config=None):
    prefs=device_settings.load()
    if 'direct_output' in prefs:
        saved=prefs['direct_output']
        if not isinstance(saved,list) or not saved:return []
        groups=[saved] if all(isinstance(port,str) for port in saved) else [
            group for group in saved if isinstance(group,list) and group and all(isinstance(port,str) for port in group)]
        if pipewire_pair_available(ports,PIPEWIRE_OUTPUTS,False):
            return [list(PIPEWIRE_OUTPUTS) if all(port.startswith(PC_PLAYBACK_CLIENT+':') for port in group)
                    else group for group in groups]
        return groups
    track=(config or {}).get('ardour_track',ARDOUR_TRACK)
    daw=[names for _,names in available_outputs(ports,config)
         if re.fullmatch(ARDOUR_NAME, names[0].partition(':')[0], re.I)
         and names[0].endswith(':'+track+'/audio_in 1')]
    default=daw[0] if daw else default_outputs(ports)
    return [default] if default else []


def selected_outputs(ports,config=None):
    """Missing endpoints stay selected in preferences for their next hotplug."""
    configured=configured_outputs(ports,config)
    return [names for _,names in available_outputs(ports,config) if names in configured]


def output_routes(ports,sources,config=None):
    from output_level import bus_ports,OUTPUT_CLIENT
    channels=bus_ports(ports,OUTPUT_CLIENT,False)
    return {(source,channels[channel-1]) for source,channel in sources
            if source in ports and channel<=len(channels)}


def set_input_pair(ports,pair,joined):
    pair=tuple(pair)
    prefs=device_settings.load()
    pairs=input_pairs(prefs)
    selected=prefs.get('direct_input') or []
    if joined:
        if len(pair)!=2 or pair!=input_pair_candidate(pair[0],capture_sources(ports)):
            raise ValueError('Canali 1 e 2 non disponibili')
        if any(set(pair).intersection(group) for group in pairs):
            raise ValueError('Separa prima la coppia esistente')
        pairs.append(pair)
        if len(selected)==1 and selected[0] in pair:selected=list(pair)
    else:
        if pair not in pairs:raise ValueError('Coppia non disponibile')
        pairs.remove(pair)
        if tuple(selected)==pair:selected=[pair[0]]
    device_settings.save(input_groups=[list(group) for group in pairs],direct_input=selected)
    return pair if joined else pair[:1]


def routing_endpoints(ports,config=None):
    selected_input=selected_direct_input(ports)
    available=available_inputs(ports,selected_input)
    mono={names[0] for _,names in available if len(names)==1}
    inputs=[dict(role='input',ports=names,label=label,selected=names==selected_input,
                 input_pair=() if tuple(names)==PIPEWIRE_INPUTS else
                 tuple(names) if len(names)==2 else input_pair_candidate(names[0],mono))
            for label,names in available]
    outputs=selected_outputs(ports,config)
    return inputs+[dict(role='output',ports=names,label=label,selected=names in outputs)
                   for label,names in available_outputs(ports,config)]


def select_endpoint(ports,role,names,config=None,*,active=None):
    """Validate a JACK endpoint and update the selection."""
    names=list(names)
    if role=='input':
        if names and (len(names)>2 or len(set(names))!=len(names) or
                      any(name not in capture_sources(ports) for name in names)):
            raise ValueError('Porta audio non più disponibile')
        pairs=input_pairs(device_settings.load())
        device_settings.save(direct_input=names,input_groups=[list(pair) for pair in pairs])
        return
    if role!='output':raise ValueError('Direzione audio non valida')
    if names and names not in [choice for _,choice in available_outputs(ports,config)]:
        raise ValueError('Porta audio non più disponibile')
    if active is None:
        device_settings.save(direct_output=names)
        return
    outputs=[group for group in configured_outputs(ports,config) if group!=names]
    if active:outputs.append(names)
    device_settings.save(direct_output=outputs)


def exclusive_ardour_inputs(ports,config,drums_client):
    """Restrict the kit return track only; other Ardour tracks are user-owned."""
    if not config.get('ardour_return_only',False):return set()
    from multi_loop import instance
    returns={f'{instance(config,n)["config"]["jack_client"]}:common_out_{channel}' for n in range(1,config.get('instances',1)+1) for channel in (1,2)}
    returns.update(name for name,data in ports.items() if name.startswith(drums_client+':') and data.get('output'))
    from output_level import OUTPUT_CLIENT,is_destination_client
    returns.update(name for name,data in ports.items() if data.get('output') and
                   (name.partition(':')[0]==OUTPUT_CLIENT or is_destination_client(name.partition(':')[0])))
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
