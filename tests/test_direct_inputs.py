"""Standalone source selection and return routing never feed the kit back into itself."""
import json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
from tonelib_inputs import available_inputs,tonelib_inputs,default_outputs
from editor_chain import plan
import device_settings

from audio_fixtures import add_output_stage

class DirectInputs(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.env=patch.dict(os.environ,XDG_CONFIG_HOME=self.temp.name,FX_KIT_APP='tlzoom-kit',FX_KIT_ROOT=str(ROOT/'apps/tlzoom-kit'));self.env.start();self.addCleanup(self.env.stop)
        self.config=json.loads((ROOT/'apps/tlzoom-kit/config/kit.json').read_text())
        self.g={}
        add_output_stage(self.g)
        for name,out in [('system:capture_1',True),('system:capture_2',True),('FXKit_Carla:audio-out1',True),('TLZoom_Looper_2:common_out_1',True),('FXKit_PC_out:input_1',False),('FXKit_PC_out:input_2',False),('system:playback_1',False),('system:playback_2',False)]:self.g[name]=dict(output=out,physical=name.startswith("system:capture"),connections=[])
    def test_selected_pair_is_exclusive_and_stale_source_stays_silent(self):
        self.assertEqual(available_inputs(self.g),[(f'system · {n}',[f'system:capture_{n}']) for n in (1,2)])
        device_settings.save(direct_input=['system:capture_1','system:capture_2'])
        self.assertEqual(tonelib_inputs(self.g),[{'system:capture_1'},{'system:capture_2'}])
        del self.g['system:capture_2']
        self.assertEqual(tonelib_inputs(self.g),[set(),set()])
    def test_no_selection_stays_silent_with_pc_and_usb_available(self):
        self.g['FXKit_PC_in:out_1']=dict(output=True,connections=[])
        self.g['FXKit_Device_in:capture_1']=dict(output=True,connections=[])
        for value in (None,[]):
            device_settings.save(direct_input=value)
            self.assertEqual(tonelib_inputs(self.g),[set(),set()])
        device_settings.settings_path().unlink()
        self.assertEqual(tonelib_inputs(self.g),[set(),set()])

    def test_ardour_appearance_keeps_selected_direct_input(self):
        device_settings.save(direct_input=['system:capture_1','system:capture_2'])
        self.g['ardour:Guitar/audio_in 1']=dict(output=False,connections=['system:capture_1'])
        self.assertEqual(tonelib_inputs(self.g),[{'system:capture_1'},{'system:capture_2'}])

    def test_usb_capture_bridge_is_named_selectable_and_keeps_existing_selection(self):
        from tonelib_inputs import select_endpoint,capture_sources
        ports=[f'FXKit_Device_in:capture_{channel}' for channel in (1,2)]
        for port in ports:self.g[port]=dict(output=True,audio=True,physical=False,connections=[])
        self.g['Unrelated:out_1']=dict(output=True,audio=True,physical=False,connections=[])
        device_settings.save(device='pocket',direct_input=['system:capture_1'])
        available=available_inputs(self.g)
        for channel,port in enumerate(ports,1):self.assertIn((f'Pocket Master · {channel}',[port]),available)
        self.assertNotIn('Unrelated:out_1',capture_sources(self.g))
        self.assertEqual(tonelib_inputs(self.g),[{'system:capture_1'},{'system:capture_1'}])
        select_endpoint(self.g,'input',ports)
        self.assertEqual(tonelib_inputs(self.g),[{ports[0]},{ports[1]}])
        del self.g[ports[1]]
        self.assertEqual(tonelib_inputs(self.g),[set(),set()])

    def test_pc_default_output_is_preferred_and_drums_bypass_carla(self):
        self.assertEqual(default_outputs(self.g),['FXKit_PC_out:input_1','FXKit_PC_out:input_2'])
        profile=self.config['effect_control']['devices']['carla'];device_settings.save(direct_input=['system:capture_1','system:capture_2'])
        for channel in (1,2):
            for name,out in [(f'FXKit_Carla:audio-in{channel}',False),(f'FXKit_Carla:audio-out{channel}',True),(f'TLZoom_Drums:out_{channel}',True),(f'TLZoom_Looper:common_in_{channel}',False),(f'TLZoom_Looper:common_out_{channel}',True)]:self.g[name]=dict(output=out,physical=name.startswith("system:capture"),connections=[])
        added,removed=plan(self.g,self.config,profile['audio_editor'],'TLZoom_Drums')
        self.assertIn(('system:capture_1','FXKit_Carla:audio-in1'),added)
        self.assertIn(('TLZoom_Looper:common_out_1','FXKit_Output:input_1'),added)
        self.assertIn(('TLZoom_Drums:out_1','FXKit_Output:input_1'),added)
        self.assertNotIn(('TLZoom_Drums:out_1','FXKit_Carla:audio-in1'),added)
