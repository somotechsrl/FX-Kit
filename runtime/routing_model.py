"""Stable audio stages: inventory determines positions, connections only the wires."""
import re

MONITOR_CLIENT='FXKit_Monitor'


def monitor_graph(ports,config):
    """Display the live mixer routes through the Monitor control."""
    from multi_loop import instance
    from output_level import OUTPUT_CLIENT,bus_ports
    primary=instance(config,1)['config']['jack_client']
    display=dict(ports)
    for channel,bus in enumerate(bus_ports(ports,OUTPUT_CLIENT,False),1):
        inlet=f'{primary}:common_in_{channel}'
        sources=set(ports.get(inlet,{}).get('connections',[]))
        for source in sources.intersection(ports[bus]['connections'],ports):
            monitor_in=f'{MONITOR_CLIENT}:in_{channel}'
            monitor_out=f'{MONITOR_CLIENT}:out_{channel}'
            display[monitor_in]=dict(audio=True,output=False,connections=[])
            display[monitor_out]=dict(audio=True,output=True,connections=[bus])
            connections=[monitor_in if dest==bus else dest for dest in display[source]['connections']]
            display[source]=dict(display[source],connections=connections)
    return display

def natural_key(value):
    return tuple((1,int(part)) if part.isdigit() else (0,part.casefold()) for part in re.split(r"(\d+)",str(value)))

def visible_ports(ports,kind='audio',free=False):
    selected={name:data for name,data in ports.items() if kind=='all' or data.get('audio')==(kind=='audio')}
    return {name:dict(data,connections=[target for target in data.get('connections',[]) if target in selected])
            for name,data in selected.items() if free or any(target in selected for target in data.get('connections',[]))}


def port_group(name):
    client,_,label=name.partition(':')
    if '/' in label:
        module,_,label=label.rpartition('/');client+=' / '+module
    return client,label


def focused_ports(ports,focus):
    if not focus:return ports
    names={name for name in ports if port_group(name)[0]==focus}
    neighbours=names|{target for name in names for target in ports[name].get('connections',[]) if target in ports}
    groups={port_group(name)[0] for name in neighbours}
    return {name:dict(data,connections=[target for target in data.get('connections',[]) if port_group(target)[0] in groups])
            for name,data in ports.items() if port_group(name)[0] in groups}


def boundary_ports(ports,internal):
    owned=lambda name:name.partition(':')[0] in internal
    edges={(source,target) for source,data in ports.items() if data.get('output')
           for target in data.get('connections',[]) if target in ports and not ports[target].get('output')
           and (owned(source) or owned(target))}
    names={name for edge in edges for name in edge}|{name for name in ports if owned(name)}
    return {name:dict(ports[name],connections=sorted(target for target in ports[name].get('connections',[])
                if (name,target) in edges or (target,name) in edges)) for name in sorted(names)}


def routing_layout(ports,internal=None,sources=(),inputs=(),endpoints=(),modules=None,node_heights=None,height_budget=None,attached_gap=0,compact=False):
    from output_level import is_destination_client
    ports={name:data for name,data in ports.items() if not data.get('dummy')}
    modules=dict(modules or {})
    modules.update({client:dict(label='Volume uscite',transparent=True)
                    for client in {name.partition(':')[0] for name in ports} if is_destination_client(client)})
    internal={**(internal or {}),**{client:item["label"] for client,item in modules.items()}}
    captures={name:ports[name] for name in inputs if name in ports}
    original=ports
    ports=boundary_ports(visible_ports(ports,free=True),internal);ports.update(captures)
    choices={name:endpoint for endpoint in endpoints for name in endpoint['ports'] if name in original}
    for name in choices:
        if name not in ports:ports[name]=dict(original[name],connections=[])
    nodes={};flows=set()
    def node(name,output):
        client=name.partition(':')[0];group,_=port_group(name)
        if name in choices:
            endpoint=choices[name];ident=(endpoint['role'],'\n'.join(endpoint['ports']))
            nodes.setdefault(ident,dict(endpoint,id=ident,name=group))
            return ident
        # External duplex clients have separate entry and exit blocks.
        role='input' if name in captures else 'internal' if client in internal else 'input' if output else 'output'
        ident=(role,name if name in captures else modules.get(client,{}).get('group',group))
        label=name.replace(':',' · ',1) if name in captures else internal.get(client,group)
        nodes.setdefault(ident,dict(id=ident,name=group,label=label,role=role,client=client))
        return ident
    for name,data in sorted(ports.items()):
        if data.get('output'):
            for target in data.get('connections',[]):
                if target in ports and not ports[target].get('output'):
                    flows.add((node(name,True),node(target,False),True))
    for name,data in sorted(ports.items()):
        if name.partition(':')[0] in internal:node(name,data.get('output'))
    for client in sources:node(client+':',True)
    for name in captures:node(name,True)
    for name in choices:node(name,original[name].get('output'))
    for ident,item in list(nodes.items()):
        if modules.get(item.get('client'),{}).get('transparent'):
            incoming={a for a,b,_ in flows if b==ident and a!=ident}
            outgoing={b for a,b,_ in flows if a==ident and b!=ident}
            flows={edge for edge in flows if ident not in edge[:2]}
            flows.update((a,b,True) for a in incoming for b in outgoing if a!=b)
            del nodes[ident]
    connected={ident for source,target,_ in flows for ident in (source,target)}
    for ident,item in nodes.items():item['connected']=ident in connected
    # Columns and ordering depend on declared stages and available ports only.
    # No crossing heuristic, connection count or active endpoint changes geometry.
    last=max([1]+[item.get('column',1)+1 for item in modules.values() if not item.get('transparent')]+([2] if internal else []))
    for item in nodes.values():
        metadata=modules.get(item.get('client'),{})
        item['column']=0 if item['role']=='input' else last if item['role']=='output' else metadata.get('column',1)
        item['order']=metadata.get('order',0)
    columns=[[ident for ident in nodes if nodes[ident]['column']==column] for column in range(last+1)]
    for column in columns:
        column.sort(key=lambda ident:(nodes[ident]['order'],natural_key(nodes[ident]['name']),natural_key(ident[1])))
    width,space=(154,42) if compact else (180,96)
    column_step=width+space;node_heights=node_heights or {}
    attached={item['column'] for item in modules.values() if 'align_with' in item}
    column_x={}
    left=20
    for column in range(len(columns)):
        if column in attached:left-=column_step-width-attached_gap
        column_x[column]=left
        left+=column_step
    for node in nodes.values():
        node['height']=modules.get(node.get('client'),{}).get('height',node_heights.get(node['role'],28))
    gap=7 if compact else 10
    gaps={column:gap for column in range(len(columns))}
    # Compress the input inventory within the available column before scrolling.
    # Controls keep their shared minimum height and wires never affect geometry.
    if height_budget is not None and columns[0]:
        from math import floor
        count=len(columns[0]);available=max(144,height_budget-56-last*14)
        natural=sum(nodes[ident]['height']+10 for ident in columns[0])
        if natural>available:
            gap=max(4,min(10,floor((available-sum(nodes[ident]['height'] for ident in columns[0]))/count)))
            gaps[0]=gap
            for ident in columns[0]:
                nodes[ident]['height']=max(28,min(nodes[ident]['height'],floor(available/count)-gap))
    stack_heights=[sum(nodes[ident]['height']+gaps[column] for ident in col) for column,col in enumerate(columns)]
    # Reserve one bypass lane per stage, regardless of current connections.
    content_height=max([144]+stack_heights)
    top_margin=29 if compact else 40
    height=top_margin+16+content_height+last*14
    for column,col in enumerate(columns):
        top=top_margin+(content_height-stack_heights[column])/2
        for ident in col:
            nodes[ident].update(x=column_x[column],y=top,width=width)
            top+=nodes[ident]['height']+gaps[column]
    by_client={node.get('client'):node for node in nodes.values()}
    for node in nodes.values():
        peer=modules.get(node.get('client'),{}).get('align_with')
        if peer in by_client and peer is not None:
            node['y']=by_client[peer]['y']
    headings={0:'ENTRATE',last:'USCITE'}
    for item in modules.values():
        if not item.get('transparent'):headings[item['column']]=item.get('heading','MODULI')
    bypass_y=max((node['y']+node['height'] for node in nodes.values()
                  if node['column'] not in (0,last)),default=40)+18
    return dict(nodes=list(nodes.values()),edges=sorted(flows),width=left-space+20,
                height=height,column_width=width,column_step=column_step,column_x=column_x,columns=len(columns),headings=headings,
                bypasses={(source,target):nodes[source]['y']+nodes[source]['height']/2
                          if nodes[source].get('client')==MONITOR_CLIENT
                          else bypass_y+nodes[source]['column']*10 for source,target,_ in flows
                          if nodes[target]['column']>nodes[source]['column']+1})
