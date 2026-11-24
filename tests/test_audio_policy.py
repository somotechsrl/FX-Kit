"""Select Pocket USB or Ardour inputs while keeping the kit return separate."""
import importlib.util,json,sys,unittest
import os
from unittest.mock import patch
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'runtime'))
spec=importlib.util.spec_from_file_location('sonic_routing',ROOT/'apps/sonicmaster-kit/bin/routing.py')
routing=importlib.util.module_from_spec(spec);spec.loader.exec_module(routing)
from tonelib_inputs import ARDOUR_TRACK, input_routes

class AudioPolicy(unittest.TestCase):
    def test_all_five_apps_return_to_fx_kit(self):
        for app,client in [('tsmega-kit','TSMA_Looper'),('tonelib-kit','TSMA_Looper'),
                           ('tlzoom-kit','TLZoom_Looper'),
                           ('sonicmaster-kit','SonicMaster_Looper')]:
            with self.subTest(app=app):
                graph={}
                for i in (1,2):
                    graph[f'{client}:common_out_{i}']={'output':True,'connections':[]}
                    graph[f'ardour:FX-Kit/audio_in {i}']={'output':False,'connections':[]}
                if app=='sonicmaster-kit':
                    module=routing
                    args={}
                else:
                    path=ROOT/'apps'/app/('bin/zoom_device.py' if app=='tlzoom-kit' else 'config/Jack/Drivers.d/tsmega-routing.py')
                    if path.is_symlink():path=ROOT/'runtime'/Path(os.readlink(path)).name
                    sys.path.insert(0,str(ROOT/'apps'/app/'bin'))
                    spec=importlib.util.spec_from_file_location(app.replace('-','_'),path)
                    module=importlib.util.module_from_spec(spec)
                    with patch.dict(os.environ,{'FX_KIT_APP':app}):spec.loader.exec_module(module)
                    args={'kit':True}
                    if app=='tlzoom-kit':args.update(input_source='ardour',controls={'solo':None})
                added,_=module.plan(graph,**args)
                self.assertEqual(set(added),{(f'{client}:common_out_{i}',f'ardour:FX-Kit/audio_in {i}') for i in (1,2)})
                self.assertEqual(input_routes(graph),{})  # Return cannot feed itself.
                self.assertEqual(json.loads((ROOT/'apps'/app/'config/kit.json').read_text())['ardour_track'],ARDOUR_TRACK)

    def test_tsmega_usb_feeds_gfx_and_drums_bypass_the_recording_input(self):
        spec=importlib.util.spec_from_file_location('tsmega_usb',ROOT/'runtime/gfx_routing.py')
        module=importlib.util.module_from_spec(spec)
        with patch.dict(os.environ,{'FX_KIT_APP':'tsmega-kit'}):spec.loader.exec_module(module)
        module.APP='tsmega-kit';module.APPS={'tsmega-kit':{'drums_client':'TSMega_Drums'}}
        graph={'TSMEGA_in:capture_1':{'output':True,'connections':[]}}
        for i in (1,2):
            for name,output in [(f'JUCEJack:in_{i}',False),(f'JUCEJack:out_{i}',True),
                                (f'TSMA_Looper:common_in_{i}',False),(f'TSMA_Looper:common_out_{i}',True),
                                (f'TSMega_Drums:out_{i}',True),(f'ardour:FX-Kit/audio_in {i}',False)]:
                graph[name]={'output':output,'connections':[]}
        added,_=module.plan(graph,kit=True)
        for i in (1,2):
            self.assertIn(('TSMEGA_in:capture_1',f'JUCEJack:in_{i}'),added)
            self.assertIn((f'JUCEJack:out_{i}',f'TSMA_Looper:common_in_{i}'),added)
            self.assertIn((f'TSMega_Drums:out_{i}',f'ardour:FX-Kit/audio_in {i}'),added)
            self.assertNotIn((f'TSMega_Drums:out_{i}',f'TSMA_Looper:common_in_{i}'),added)

    def test_ardour_sources_replace_both_usb_directions(self):
        graph={}
        def port(name,output=False,connections=()):graph[name]={'output':output,'connections':list(connections)}
        for number in (1,2):
            port(f'A100_in:capture_{number}',True)
            port(f'ardour:Guitar/audio_in {number}',connections=[f'A100_in:capture_{number}'])
            port(f'PocketMaster_in:capture_{number}',True)
            port(f'PocketMaster_out:playback_{number}')
            port(f'SonicMaster_Looper:common_in_{number}',connections=[f'PocketMaster_in:capture_{number}'])
            port(f'SonicMaster_Looper:common_out_{number}',True,[f'PocketMaster_out:playback_{number}'])
            port(f'ardour:FX-Kit/audio_in {number}')
        previous=routing.load_controls
        try:
            routing.load_controls=lambda:{'solo':'ardour:Guitar'}
            added,removed=routing.plan(graph,ardour=True,input_source='ardour')
        finally:routing.load_controls=previous
        for number in (1,2):
            self.assertIn((f'A100_in:capture_{number}',f'SonicMaster_Looper:common_in_{number}'),added)
            self.assertIn((f'SonicMaster_Looper:common_out_{number}',f'ardour:FX-Kit/audio_in {number}'),added)
            self.assertIn((f'PocketMaster_in:capture_{number}',f'SonicMaster_Looper:common_in_{number}'),removed)
            self.assertIn((f'SonicMaster_Looper:common_out_{number}',f'PocketMaster_out:playback_{number}'),removed)
        self.assertFalse(any('PocketMaster_' in a+b for a,b in added))

    def test_pocket_usb_capture_replaces_ardour_input_and_keeps_ardour_return(self):
        graph={}
        for i in (1,2):
            graph[f'PocketMaster_in:capture_{i}']={'output':True,'connections':[]}
            graph[f'SonicMaster_Looper:common_in_{i}']={'output':False,'connections':[f'Other:capture_{i}']}
            graph[f'SonicMaster_Looper:common_out_{i}']={'output':True,'connections':[]}
            graph[f'ardour:FX-Kit/audio_in {i}']={'output':False,'connections':[]}
            graph[f'PocketMaster_out:playback_{i}']={'output':False,'connections':[]}
        for present in (False,True):
            with self.subTest(usb_connected=present):
                ports={p:d for p,d in graph.items() if present or not p.startswith('PocketMaster_in:')}
                added,removed=routing.plan(ports)
                for i in (1,2):
                    capture=(f'PocketMaster_in:capture_{i}',f'SonicMaster_Looper:common_in_{i}')
                    self.assertEqual(capture in added,present)
                    self.assertIn((f'Other:capture_{i}',f'SonicMaster_Looper:common_in_{i}'),removed)
                    self.assertIn((f'SonicMaster_Looper:common_out_{i}',f'ardour:FX-Kit/audio_in {i}'),added)
                self.assertFalse(any('PocketMaster_out:' in target for _,target in added))

if __name__=='__main__':unittest.main()
