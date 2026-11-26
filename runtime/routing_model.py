"""Logical flows at the application boundary, independent of stereo port count."""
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


def routing_layout(ports,internal=None):
    internal=internal or {};ports=boundary_ports(ports,internal)
    nodes={};flows=set()
    def node(name,output):
        client=name.partition(':')[0];group,_=port_group(name)
        column=1 if client in internal else 0 if output else 2
        ident=(column,group)
        label=internal.get(client,group)
        nodes.setdefault(ident,dict(id=ident,name=group,label=label,column=column))
        return ident
    for name,data in sorted(ports.items()):
        source=node(name,data.get('output',False))
        if data.get('output'):
            for target in data.get('connections',[]):
                if target in ports and not ports[target].get('output'):
                    flows.add((source,node(target,False),bool(data.get('audio'))))
    columns=[[ident for ident in sorted(nodes) if ident[0]==column] for column in range(3)]
    # Arrange neighbours together to reduce crossings without changing real edges.
    for _ in range(4):
        positions={ident:index for col in columns for index,ident in enumerate(col)}
        for col in columns:
            def order(ident):
                peers=[positions[b if a==ident else a] for a,b,_ in flows if a==ident or b==ident]
                return (sum(peers)/len(peers) if peers else positions[ident],ident)
            col.sort(key=order)
    width=max(200,int(max((len(n['label'])*6.5+28 for n in nodes.values()),default=200)))
    height=max(180,54+max(map(len,columns),default=0)*70)
    for column,col in enumerate(columns):
        for index,ident in enumerate(col):nodes[ident].update(x=18+column*(width+110),y=48+index*70,width=width,height=44)
    return dict(nodes=list(nodes.values()),edges=sorted(flows),width=3*width+256,height=height,column_width=width)
