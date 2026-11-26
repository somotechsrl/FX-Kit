"""Deterministic read-only layout of the actual JACK port graph."""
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


def routing_layout(ports):
    clients={}
    edges=[]
    for name,data in sorted(ports.items()):
        # JACK clients such as a DAW expose named submodules as path-like ports.
        client,label=port_group(name)
        clients.setdefault(client,[]).append(dict(name=name,label=label,**data))
        if data.get('output'):
            edges.extend((name,target) for target in sorted(set(data.get('connections',[]))) if target in ports and not ports[target].get('output'))
    columns=[[],[],[]]
    for client,rows in clients.items():
        outputs=any(row.get('output') for row in rows);inputs=any(not row.get('output') for row in rows)
        columns[1 if outputs and inputs else 0 if outputs else 2].append((client,rows))
    nodes=[];anchors={};height=0
    # Allow full port names; the viewport scrolls instead of hiding identities.
    width=max(220,max((max(len(client),*(len(row['label'])+3 for row in rows))*6.6+24 for client,rows in clients.items()),default=220))
    width=int(width)
    for column,items in enumerate(columns):
        y=42
        for client,rows in items:
            x=16+column*(width+110);h=34+len(rows)*20
            nodes.append(dict(name=client,ports=rows,x=x,y=y,width=width,height=h))
            for index,row in enumerate(rows):anchors[row['name']]=(x+width if row.get('output') else x,y+44+index*20)
            y+=h+22
        height=max(height,y)
    return dict(nodes=nodes,edges=sorted(set(edges)),anchors=anchors,width=3*width+252,height=max(220,height))
