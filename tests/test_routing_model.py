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
    def test_empty_graph_is_finite_and_has_no_fabricated_edges(self):
        model=routing_layout({});self.assertEqual(model['edges'],[]);self.assertEqual(model['nodes'],[])
        self.assertGreater(model['width'],0)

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
