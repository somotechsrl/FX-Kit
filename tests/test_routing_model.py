import unittest
from routing_model import routing_layout,visible_ports,focused_ports

class RoutingLayoutTests(unittest.TestCase):
    def test_real_edges_direction_types_and_disconnected_ports(self):
        ports={
            'source:out':dict(audio=True,output=True,connections=['fx:in']),
            'fx:in':dict(audio=True,output=False,connections=['source:out']),
            'fx:out':dict(audio=True,output=True,connections=['sink:in','vanished:in']),
            'sink:in':dict(audio=True,output=False,connections=['fx:out']),
            'midi:out':dict(audio=False,output=True,connections=[])}
        model=routing_layout(ports)
        self.assertEqual(model['edges'],[('fx:out','sink:in'),('source:out','fx:in')])
        self.assertEqual(set(model['anchors']),set(ports))
        nodes={row['name']:row for row in model['nodes']}
        self.assertLess(nodes['source']['x'],nodes['fx']['x']);self.assertLess(nodes['fx']['x'],nodes['sink']['x'])
        self.assertFalse(nodes['midi']['ports'][0]['audio'])
        self.assertEqual(routing_layout(dict(reversed(list(ports.items())))),model)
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
        self.assertEqual({node['name'] for node in routing_layout(ports)['nodes']},{'daw / Guitar','daw / Return','midi'})

    def test_focus_keeps_neighbours_without_unrelated_links(self):
        ports={'a:out':dict(audio=True,output=True,connections=['b:in']),
               'b:in':dict(audio=True,output=False,connections=['a:out']),
               'c:out':dict(audio=True,output=True,connections=[])}
        self.assertEqual(set(focused_ports(ports,'a')),{'a:out','b:in'})
        self.assertEqual(focused_ports(ports,''),ports)
