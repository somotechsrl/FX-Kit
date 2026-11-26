import unittest
from routing_model import routing_layout,visible_ports,focused_ports,boundary_ports

class RoutingLayoutTests(unittest.TestCase):
    def test_stereo_flows_are_merged_at_the_application_boundary(self):
        ports={}
        for channel in (1,2):
            for source,target in ((f'source:out{channel}',f'fx:in{channel}'),(f'fx:out{channel}',f'sink:in{channel}'),(f'source:other{channel}',f'unrelated:in{channel}')):
                ports[source]=dict(audio=True,output=True,connections=[target])
                ports[target]=dict(audio=True,output=False,connections=[source])
        model=routing_layout(ports,{'fx':'Effetti'})
        self.assertEqual(len(model['edges']),2)
        self.assertEqual({n['name'] for n in model['nodes']},{'source','fx','sink'})
        self.assertEqual({n['name']:n['column'] for n in model['nodes']},{'source':0,'fx':1,'sink':2})
        self.assertEqual(routing_layout(dict(reversed(list(ports.items()))),{'fx':'Effetti'}),model)
    def test_external_duplex_is_shown_at_both_boundaries_and_branches_once(self):
        ports={'daw:out':dict(audio=True,output=True,connections=['fx:in']),
               'fx:in':dict(audio=True,output=False,connections=['daw:out']),
               'fx:out':dict(audio=True,output=True,connections=['daw:in','speakers:in']),
               'daw:in':dict(audio=True,output=False,connections=['fx:out']),
               'speakers:in':dict(audio=True,output=False,connections=['fx:out'])}
        model=routing_layout(ports,{'fx':'Effetti'})
        self.assertEqual(sorted(n['column'] for n in model['nodes'] if n['name']=='daw'),[0,2])
        self.assertEqual(len(model['edges']),3)
    def test_all_capture_inputs_are_visible_even_when_unused(self):
        ports={'USB:capture_1':dict(audio=True,output=True,physical=True,connections=['fx:in']),
               'USB:capture_2':dict(audio=True,output=True,physical=True,connections=[]),
               'fx:in':dict(audio=True,output=False,connections=['USB:capture_1']),
               'fx:out':dict(audio=True,output=True,connections=['sink:in']),
               'sink:in':dict(audio=True,output=False,connections=['fx:out'])}
        model=routing_layout(ports,{'fx':'Effetti'},inputs=('USB:capture_1','USB:capture_2'))
        captures=[n for n in model['nodes'] if n['role']=='input']
        self.assertEqual(len(captures),2)
        self.assertEqual({n['column'] for n in captures},{0})
        self.assertEqual(sorted(n['connected'] for n in captures),[False,True])
        self.assertEqual(len(model['edges']),2)

    def test_empty_graph_is_finite_and_has_no_fabricated_edges(self):
        model=routing_layout({});self.assertEqual(model['edges'],[]);self.assertEqual(model['nodes'],[])
        self.assertGreater(model['width'],0)

    def test_configured_source_remains_visible_without_invented_connections(self):
        model=routing_layout({}, {'drums':'Batteria'}, sources=('drums',))
        self.assertEqual(model['edges'],[])
        self.assertEqual(len(model['nodes']),1)
        self.assertEqual(model['nodes'][0]['label'],'Batteria')
        self.assertFalse(model['nodes'][0]['connected'])
        ports={'drums:out':dict(audio=True,output=True,connections=['sink:in']),
               'sink:in':dict(audio=True,output=False,connections=['drums:out'])}
        model=routing_layout(ports,{'drums':'Batteria'},sources=('drums',))
        self.assertEqual(len(model['edges']),1)
        self.assertEqual(len([node for node in model['nodes'] if node['label']=='Batteria']),1)
        self.assertTrue(all(node['connected'] for node in model['nodes']))

    def test_audio_stages_drums_and_centred_columns(self):
        ports={}
        for source,target in [('input:out','fx:in'),('fx:out','loop:in'),
                              ('loop:out','speakers:in'),('drums:out','speakers:in'),
                              ('midi:out','fx:control')]:
            audio=source!='midi:out'
            ports.setdefault(source,dict(audio=audio,output=True,connections=[]))['connections'].append(target)
            ports.setdefault(target,dict(audio=audio,output=False,connections=[]))['connections'].append(source)
        ports['idle:out']=dict(audio=True,output=True,connections=[])
        model=routing_layout(ports,{'fx':'Effetti','loop':'Loop 1','drums':'Batteria','idle':'Inattivo'})
        nodes={item['name']:item for item in model['nodes']}
        self.assertEqual({name:item['column'] for name,item in nodes.items()},
                         {'input':0,'drums':0,'fx':1,'loop':2,'speakers':3})
        for source,target,_ in model['edges']:
            self.assertLess(nodes[source[1]]['x']+nodes[source[1]]['width'],nodes[target[1]]['x'])
        centres=[]
        for column in range(model['columns']):
            stack=[item for item in nodes.values() if item['column']==column]
            centres.append((min(item['y'] for item in stack)+max(item['y']+item['height'] for item in stack))/2)
        self.assertEqual(len(set(centres)),1)
        self.assertEqual(len(model['bypasses']),1)

    def test_feedback_does_not_prevent_forward_ranking(self):
        ports={}
        for source,target in [('input:out','fx:in'),('fx:out','loop:in'),
                              ('loop:out','fx:return'),('loop:out','speakers:in')]:
            ports.setdefault(source,dict(audio=True,output=True,connections=[]))['connections'].append(target)
            ports.setdefault(target,dict(audio=True,output=False,connections=[]))['connections'].append(source)
        model=routing_layout(ports,{'fx':'Effetti','loop':'Loop 1'})
        self.assertEqual(len(model['edges']),4)
        columns={item['name']:item['column'] for item in model['nodes']}
        self.assertEqual(columns,{'input':0,'fx':1,'loop':1,'speakers':2})

    def test_filters_preserve_only_real_edges_and_split_named_modules(self):
        ports={'daw:Guitar/out':dict(audio=True,output=True,connections=['daw:Return/in']),
               'daw:Return/in':dict(audio=True,output=False,connections=['daw:Guitar/out']),
               'midi:free':dict(audio=False,output=True,connections=[])}
        self.assertEqual(len(visible_ports(ports)),2)
        self.assertEqual(visible_ports(ports,'midi'),{})
        self.assertEqual(len(visible_ports(ports,'midi',True)),1)
        self.assertEqual({node['name'] for node in routing_layout(ports,{'daw':'DAW'})['nodes']},{'daw / Guitar','daw / Return'})

    def test_focus_keeps_neighbours_without_unrelated_links(self):
        ports={'a:out':dict(audio=True,output=True,connections=['b:in']),
               'b:in':dict(audio=True,output=False,connections=['a:out']),
               'c:out':dict(audio=True,output=True,connections=[])}
        self.assertEqual(set(focused_ports(ports,'a')),{'a:out','b:in'})
        self.assertEqual(focused_ports(ports,''),ports)
