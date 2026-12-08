"""Exclusive endpoints persist and change only the kit's audio connections."""
import json,os,socket,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock, patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
import device_settings
from tonelib_inputs import available_outputs,selected_outputs,select_endpoint,routing_endpoints
from editor_chain import plan
from routing_selection import RoutingSelection


from audio_fixtures import add_output_stage

class EndpointSelection(unittest.TestCase):
    def test_channel_swap_changes_only_the_selected_destination_edges(self):
        from output_level import destination_routes,destination_client,channels_reversed,set_channel_order
        from unittest.mock import patch
        a=['head:playback_1','head:playback_2'];b=['speakers:playback_1','speakers:playback_2']
        prefs={}
        def save(**values):prefs.update(values)
        with patch('device_settings.load',side_effect=lambda:prefs),patch('device_settings.save',side_effect=save):
            set_channel_order(a,True)
            self.assertTrue(channels_reversed(a));self.assertFalse(channels_reversed(b))
            ports={}
            for client in ('FXKit_Output',destination_client(a),destination_client(b)):
                for direction in ('input','output'):
                    for number in (1,2):ports[f'{client}:{direction}_{number}']=dict(audio=True,output=direction=='output',connections=[])
            add,_=destination_routes(ports,[a,b])
            self.assertIn((destination_client(a)+':output_1',a[1]),add)
            self.assertIn((destination_client(b)+':output_1',b[0]),add)
            set_channel_order(a,False)
            self.assertFalse(channels_reversed(a))

    def test_each_output_keeps_its_level_without_changing_selection(self):
        from output_level import level_db,set_level
        from audio_format import MAX_GAIN_DB
        with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,XDG_CONFIG_HOME=directory):
            a=['A:playback_1','A:playback_2'];b=['B:playback_1','B:playback_2']
            device_settings.save(direct_output=a,device='carla')
            set_level(a,-3.25);set_level(b,-18.5)
            self.assertEqual(level_db(a),-3.25);self.assertEqual(level_db(b),-18.5)
            self.assertEqual(device_settings.load()['direct_output'],a)
            self.assertEqual(device_settings.load()['device'],'carla')
            with self.assertRaises(ValueError):set_level(a,float('nan'))
            set_level(a, MAX_GAIN_DB)
            self.assertEqual(level_db(a), MAX_GAIN_DB)
            with self.assertRaises(ValueError):set_level(a, MAX_GAIN_DB+1.)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.env=patch.dict(os.environ,XDG_CONFIG_HOME=self.temp.name,FX_KIT_APP='tlzoom-kit',FX_KIT_ROOT=str(ROOT/'apps/tlzoom-kit'));self.env.start();self.addCleanup(self.env.stop)
        self.config=json.loads((ROOT/'apps/tlzoom-kit/config/kit.json').read_text())
        self.graph={}
        add_output_stage(self.graph)
        for channel in range(1,5):
            for direction,out in (('capture',True),('playback',False)):
                self.graph[f'USB:{direction}_{channel}']=dict(output=out,physical=True,audio=True,connections=[])
        for channel in (1,2):
            for name,out in ((f'FXKit_PC_out:input_{channel}',False),(f'ardour:FX-Kit/audio_in {channel}',False),
                             (f'ardour:Guitar/audio_in {channel}',False),(f'FXKit_Carla:audio-in{channel}',False),
                             (f'FXKit_Carla:audio-out{channel}',True),(f'TLZoom_Looper:common_in_{channel}',False),
                             (f'TLZoom_Looper:common_out_{channel}',True),(f'TLZoom_Drums:out_{channel}',True)):
                self.graph[name]=dict(output=out,audio=True,connections=[])

    def test_only_playback_pairs_and_kit_daw_return_are_selectable(self):
        choices=[ports for _,ports in available_outputs(self.graph,self.config)]
        self.assertIn(['USB:playback_1','USB:playback_2'],choices)
        self.assertIn(['USB:playback_3','USB:playback_4'],choices)
        self.assertIn(['ardour:FX-Kit/audio_in 1','ardour:FX-Kit/audio_in 2'],choices)
        self.assertFalse(any('Guitar' in port or 'Carla' in port for names in choices for port in names))

    def test_directions_are_exclusive_independent_persistent_and_can_be_muted(self):
        select_endpoint(self.graph,'input',['USB:capture_1'])
        select_endpoint(self.graph,'output',['USB:playback_1','USB:playback_2'])
        select_endpoint(self.graph,'input',['USB:capture_3'])
        select_endpoint(self.graph,'output',['USB:playback_3','USB:playback_4'])
        prefs=device_settings.load()
        self.assertEqual(prefs['direct_input'],['USB:capture_3'])
        self.assertEqual(selected_outputs(self.graph),[['USB:playback_3','USB:playback_4']])
        endpoints=routing_endpoints(self.graph)
        for role in ('input','output'):self.assertEqual(sum(e['selected'] for e in endpoints if e['role']==role),1)
        select_endpoint(self.graph,'output',[])
        self.assertEqual(selected_outputs(self.graph),[])
        self.assertEqual(device_settings.load()['direct_input'],['USB:capture_3'])

    def test_output_toggles_preserve_other_outputs_and_live_hotplug(self):
        a=['USB:playback_1','USB:playback_2']
        b=['USB:playback_3','USB:playback_4']
        device_settings.save(direct_output=a,direct_input=['USB:capture_1'])
        select_endpoint(self.graph,'output',b,active=True)
        self.assertEqual(selected_outputs(self.graph),[a,b])
        unplugged=self.graph.pop(a[1])
        self.assertEqual(selected_outputs(self.graph),[b])
        select_endpoint(self.graph,'output',b,active=False)
        self.assertEqual(selected_outputs(self.graph),[])
        self.graph[a[1]]=unplugged
        self.assertEqual(selected_outputs(self.graph),[a])
        self.assertEqual(device_settings.load()['direct_input'],['USB:capture_1'])

    def test_web_output_toggles_are_independent(self):
        from web_controller import EngineController

        a = ['USB:playback_1', 'USB:playback_2']
        b = ['USB:playback_3', 'USB:playback_4']
        device_settings.save(direct_output=a, direct_input=['USB:capture_1'])
        controller = EngineController(Mock(), self.config, self.temp.name,
                                      Path(self.temp.name) / 'status.json')
        with patch.object(controller, 'routing', return_value={'ports': self.graph}):
            controller.command(dict(kind='routing', role='output', ports=b, enabled=True))
            self.assertEqual(selected_outputs(self.graph), [a, b])
            controller.command(dict(kind='routing', role='output', ports=a, enabled=False))
            self.assertEqual(selected_outputs(self.graph), [b])
        self.assertEqual(device_settings.load()['direct_input'], ['USB:capture_1'])

    def test_default_preserves_daw_return_but_explicit_choice_overrides_it(self):
        self.assertEqual(selected_outputs(self.graph),[['ardour:FX-Kit/audio_in 1','ardour:FX-Kit/audio_in 2']])
        select_endpoint(self.graph,'output',['USB:playback_1','USB:playback_2'])
        del self.graph['USB:playback_2']
        self.assertEqual(selected_outputs(self.graph),[])
        with self.assertRaises(ValueError):select_endpoint(self.graph,'output',['FXKit_Carla:audio-in1'])

    def test_changing_output_moves_loops_and_drums_preserving_unrelated_routes(self):
        device_settings.save(direct_input=['USB:capture_1'])
        for channel in (1,2):
            self.graph[f'TLZoom_Looper:common_out_{channel}']['connections']=[f'ardour:FX-Kit/audio_in {channel}']
            self.graph[f'ardour:Guitar/audio_in {channel}']['connections']=[f'USB:capture_{channel}']
        select_endpoint(self.graph,'output',['USB:playback_3','USB:playback_4'])
        profile=self.config['effect_control']['devices']['carla']['audio_editor']
        added,removed=plan(self.graph,self.config,profile,'TLZoom_Drums')
        for channel in (1,2):
            self.assertIn((f'TLZoom_Looper:common_out_{channel}',f'FXKit_Output:input_{channel}'),added)
            self.assertIn((f'TLZoom_Drums:out_{channel}',f'FXKit_Output:input_{channel}'),added)
            self.assertIn((f'TLZoom_Looper:common_out_{channel}',f'ardour:FX-Kit/audio_in {channel}'),removed)
        self.assertFalse(any('Guitar/audio_in' in dest for _,dest in added|removed))

    def test_chocolate_input_navigation_survives_without_a_panel(self):
        selection=RoutingSelection(self.config,Path(self.temp.name)/'run');self.addCleanup(selection.close)
        selection.context_active=True
        sender=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM);self.addCleanup(sender.close)
        with patch('routing_selection.graph',return_value=self.graph):
            sender.sendto(b'routing:input-next',str(selection.path));selection.poll()
            self.assertFalse(device_settings.load().get('direct_input'))
            sender.sendto(b'routing:input-toggle',str(selection.path));selection.poll()
            self.assertEqual(device_settings.load()['direct_input'],['USB:capture_1'])
            selection.context_active=False
            sender.sendto(b'routing:input-toggle',str(selection.path));selection.poll()
            self.assertEqual(device_settings.load()['direct_input'],['USB:capture_1'])


if __name__=='__main__':unittest.main()
