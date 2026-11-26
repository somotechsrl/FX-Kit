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


def routing_layout(ports,internal=None,sources=(),inputs=()):
    internal=internal or {};captures={name:ports[name] for name in inputs if name in ports}
    ports=boundary_ports(visible_ports(ports),internal);ports.update(captures)
    nodes={};flows=set()
    def node(name,output):
        client=name.partition(':')[0];group,_=port_group(name)
        # External duplex clients have separate entry and exit blocks.
        role='input' if name in captures else 'internal' if client in internal else 'input' if output else 'output'
        ident=(role,name if name in captures else group)
        label=name.replace(':',' · ',1) if name in captures else internal.get(client,group)
        nodes.setdefault(ident,dict(id=ident,name=group,label=label,role=role))
        return ident
    for name,data in sorted(ports.items()):
        if data.get('output'):
            for target in data.get('connections',[]):
                if target in ports and not ports[target].get('output'):
                    flows.add((node(name,True),node(target,False),True))
    for client in sources:node(client+':',True)
    for name in captures:node(name,True)
    connected={ident for source,target,_ in flows for ident in (source,target)}
    for ident,item in nodes.items():item['connected']=ident in connected
    # Collapse feedback components before ranking the directed signal graph.
    # This keeps cycles finite and places every forward stage in its own column.
    adjacency={ident:set() for ident in nodes}
    for source,target,_ in flows:adjacency[source].add(target)
    indices={};low={};stack=[];active=set();components=[]
    def visit(ident):
        indices[ident]=low[ident]=len(indices);stack.append(ident);active.add(ident)
        for target in sorted(adjacency[ident]):
            if target not in indices:visit(target);low[ident]=min(low[ident],low[target])
            elif target in active:low[ident]=min(low[ident],indices[target])
        if low[ident]==indices[ident]:
            component=[]
            while True:
                member=stack.pop();active.remove(member);component.append(member)
                if member==ident:break
            components.append(component)
    for ident in sorted(nodes):
        if ident not in indices:visit(ident)
    owners={ident:index for index,component in enumerate(components) for ident in component}
    parents={index:set() for index in range(len(components))}
    for source,target,_ in flows:
        if owners[source]!=owners[target]:parents[owners[target]].add(owners[source])
    ranks={}
    def rank(index):
        if index not in ranks:ranks[index]=max((rank(parent)+1 for parent in parents[index]),default=0)
        return ranks[index]
    last=max(1,max((rank(index) for index in parents),default=0))
    for ident,item in nodes.items():
        item['column']=last if item['role']=='output' else rank(owners[ident])
    columns=[[ident for ident in sorted(nodes) if nodes[ident]['column']==column] for column in range(last+1)]
    # Arrange neighbours together to reduce crossings without changing real edges.
    for _ in range(4):
        positions={ident:index for col in columns for index,ident in enumerate(col)}
        for col in columns:
            def order(ident):
                peers=[positions[b if a==ident else a] for a,b,_ in flows if a==ident or b==ident]
                return (sum(peers)/len(peers) if peers else positions[ident],ident)
            col.sort(key=order)
    width=max(160,min(240,int(max((len(n['label'])*6.5+28 for n in nodes.values()),default=160))))
    rows=max(map(len,columns),default=0)
    skipped=[(source,target) for source,target,_ in sorted(flows)
             if nodes[target]['column']>nodes[source]['column']+1]
    height=max(180,56+rows*72+len(skipped)*24)
    for column,col in enumerate(columns):
        # Centre each stack within the same available vertical space.
        top=38+(height-56-len(col)*72)/2
        for index,ident in enumerate(col):nodes[ident].update(x=18+column*(width+74),y=top+index*72,width=width,height=48)
    return dict(nodes=list(nodes.values()),edges=sorted(flows),width=len(columns)*(width+74)-38,
                height=height,column_width=width,columns=len(columns),
                bypasses={edge:height-12-index*12 for index,edge in enumerate(skipped)})
