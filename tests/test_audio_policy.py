"""JACK metadata and the exclusive FX-Kit return into Ardour."""
import json,sys,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
from tonelib_inputs import capture_sources,default_outputs,exclusive_ardour_inputs,routing_endpoints,select_endpoint,selected_outputs,tonelib_inputs
from multi_loop import instance

class AudioPolicy(unittest.TestCase):
    def test_system_ports_are_selectable_only_when_they_are_not_dummy(self):
        capture='system:capture_1'
        playback='system:playback_1'
        ports={capture:dict(output=True,physical=True),playback:dict(output=False,physical=True)}
        with patch('device_settings.load',return_value={}):
            self.assertEqual([item['ports'] for item in routing_endpoints(ports)],[[capture],[playback]])
            self.assertEqual(default_outputs(ports),[playback])
            for data in ports.values():data['dummy']=True
            self.assertEqual(routing_endpoints(ports),[])
            self.assertEqual(default_outputs(ports),[])

    def test_only_capture_sources_are_selectable(self):
        ports={name:dict(output=out,physical=physical,audio=audio,connections=[]) for name,out,physical,audio in (
            ('USB:capture_1',True,True,True),('USB:capture_2',True,True,True),
            ('USB:playback_1',False,True,True),('PipeWire:playback_FL',True,False,True),
            ('ardour:Track/audio_out 1',True,False,True),('FXKit_Carla:audio-out1',True,False,True),
            ('MIDI:capture_1',True,True,False),('FXKit_PC_in:out_1',True,False,True))}
        self.assertEqual(capture_sources(ports),['FXKit_PC_in:out_1','PipeWire:playback_FL','USB:capture_1','USB:capture_2'])
        with patch('device_settings.load',return_value={'direct_input':['ardour:Track/audio_out 1']}):
            self.assertEqual(tonelib_inputs(ports),[set(),set()])

    def test_pipewire_bridge_is_selectable_in_both_directions(self):
        inputs=['PipeWire:playback_FL','PipeWire:playback_FR']
        outputs=['PipeWire:capture_FL','PipeWire:capture_FR']
        ports={name:dict(output=name in inputs,audio=True,physical=False) for name in inputs+outputs}
        ports['PipeWire:playback_0']=dict(output=True,audio=True,physical=False)
        prefs={}
        with patch('device_settings.load',side_effect=lambda:dict(prefs)),patch('device_settings.save',side_effect=prefs.update):
            endpoints=routing_endpoints(ports)
            self.assertEqual([(item['role'],item['ports']) for item in endpoints],[('input',inputs),('output',outputs)])
            self.assertFalse(endpoints[0]['input_pair'])
            select_endpoint(ports,'input',inputs)
            select_endpoint(ports,'output',outputs,active=True)
            self.assertEqual(tonelib_inputs(ports),[{name} for name in inputs])
            self.assertEqual(selected_outputs(ports),[outputs])
            del ports[inputs[1]],ports[outputs[1]]
            self.assertEqual(routing_endpoints(ports),[])
            self.assertEqual(tonelib_inputs(ports),[set(),set()])

    def test_legacy_pc_routes_fall_back_when_pipewire_bridge_is_incomplete(self):
        inputs=['PipeWire:playback_FL','PipeWire:playback_FR']
        outputs=['PipeWire:capture_FL','PipeWire:capture_FR']
        pc_input='FXKit_PC_in:out_1'
        pc_outputs=['FXKit_PC_out:input_1','FXKit_PC_out:input_2']
        ports={name:dict(output=name in inputs+[pc_input],audio=True)
               for name in inputs+outputs+[pc_input]+pc_outputs}
        prefs={'direct_input':[pc_input],'direct_output':pc_outputs}
        with patch('device_settings.load',side_effect=lambda:dict(prefs)):
            endpoints=routing_endpoints(ports)
            self.assertEqual([item['ports'] for item in endpoints if item['selected']],[inputs,outputs])
            self.assertEqual(len(endpoints),2)
            del ports[inputs[1]],ports[outputs[1]]
            endpoints=routing_endpoints(ports)
            self.assertEqual([item['ports'] for item in endpoints if item['selected']],[[pc_input],pc_outputs])

    def test_ardour_accepts_only_loops_and_drums_on_fx_kit_track(self):
        config=json.loads((ROOT/'apps/tlzoom-kit/config/kit.json').read_text());ports={}
        loop=instance(config,1)['config']['jack_client']+':common_out_1';drums='TLZoom_Drums:out_1'
        for source in ('USB:capture_1',loop,drums,'ardour:Bus/audio_out 1'):
            ports[source]=dict(output=True,audio=True,connections=[])
        ports['ardour:FX-Kit/audio_in 1']=dict(output=False,connections=['USB:capture_1',loop,drums,'ardour:Bus/audio_out 1'])
        ports['ardour:Guitar/audio_in 1']=dict(output=False,connections=['USB:capture_1',loop])
        ports['Other:audio_in 1']=dict(output=False,connections=['USB:capture_1'])
        expected={('USB:capture_1','ardour:FX-Kit/audio_in 1')}
        self.assertEqual(exclusive_ardour_inputs(ports,config,'TLZoom_Drums'),expected)
        config['ardour_return_only']=False
        self.assertEqual(exclusive_ardour_inputs(ports,config,'TLZoom_Drums'),set())

    def test_other_ardour_tracks_keep_usb_connections_with_custom_return_track(self):
        config=json.loads((ROOT/'apps/tlzoom-kit/config/kit.json').read_text())
        config['ardour_track']='Kit return'
        for client in ('ardour','ardour-01','Ardour2'):
            ports={'USB:capture_1':dict(output=True,audio=True,connections=[])}
            for track in ('Guitar','Vocals','FX-Kit','Kit return'):
                for channel in (1,2):
                    ports[f'{client}:{track}/audio_in {channel}']=dict(output=False,audio=True,connections=['USB:capture_1'])
            with self.subTest(client=client):
                self.assertEqual(exclusive_ardour_inputs(ports,config,'TLZoom_Drums'),
                                 {('USB:capture_1',f'{client}:Kit return/audio_in {channel}') for channel in (1,2)})

if __name__=='__main__':unittest.main()
