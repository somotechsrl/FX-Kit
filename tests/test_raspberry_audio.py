import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime'))
from raspberry_server import audio_devices, choose


class RaspberryAudioTests(unittest.TestCase):
    def test_native_duplex_reuses_capture_and_preserves_channel_selection(self):
        from unittest.mock import patch
        import device_settings,raspberry_server as pi
        with tempfile.TemporaryDirectory() as work,device_settings.using(Path(work)/'device.json'):
            device_settings.save(capture_device='hw:CARD=A,DEV=0',direct_input=['FXKit_Device_in:capture_1'])
            item=dict(device='hw:CARD=A,DEV=0',label='Interface A',rate=48000,channels=2)
            native=dict(item,client='system',ports=['system:capture_1','system:capture_2'])
            with patch.object(pi,'launch') as launch:
                bridges=pi.CaptureBridges(work,lambda:[item],native=native)
                bridges.sync();launch.assert_not_called()
                self.assertEqual(device_settings.load()['direct_input'],['system:capture_1'])
                self.assertEqual(device_settings.load()['capture_ports'],native['ports'])
                bridges.close()

    def test_capture_rate_uses_the_device_capabilities(self):
        from hardware import capture_stream_format
        stream='Playback:\n Channels: 2\n Rates: 48000\nCapture:\n Channels: 2\n Rates: 44100\n'
        self.assertEqual(capture_stream_format(stream,48000,1),dict(rate=44100,channels=1))

    def test_confirmed_device_names_are_preferences_not_vendor_guesses(self):
        import device_settings
        from unittest.mock import patch
        address='hw:CARD=CODEC,DEV=0'
        with tempfile.TemporaryDirectory() as work,device_settings.using(Path(work)/'device.json'):
            device_settings.save(audio_device_names={address:'Behringer U-Phoria UM2'})
            self.assertEqual(device_settings.audio_device_label(address),'Behringer U-Phoria UM2')
            with patch.object(device_settings,'alsa_device_label',return_value='Another card'):
                self.assertEqual(device_settings.audio_device_label('hw:CARD=Other,DEV=0'),'Another card')

    def test_hotplug_keeps_existing_capture_and_never_switches_a_stale_selection(self):
        from unittest.mock import patch
        import device_settings,raspberry_server as pi
        class Process:
            def __init__(self):self.stopped=False
            def poll(self):return 0 if self.stopped else None
            def terminate(self):self.stopped=True
            def wait(self,timeout=None):return 0
        with tempfile.TemporaryDirectory() as work,device_settings.using(Path(work)/'device.json'):
            clock=[0];items=[dict(device='hw:CARD=A,DEV=0',label='Interface A',rate=48000,channels=1)]
            created=[]
            def launch(scope,args):
                process=Process();created.append((process,args));scope.callback(pi.terminate,process);return process
            with patch.object(pi,'launch',side_effect=launch),patch.object(pi,'wait_ports',side_effect=lambda p,prefix,n:[prefix+'capture_1']),patch.object(pi.time,'monotonic',side_effect=lambda:clock[0]):
                bridges=pi.CaptureBridges(work,lambda:list(items));bridges.sync()
                self.assertEqual(device_settings.load()['direct_input'],['FXKit_Device_in:capture_1'])
                first=created[0][0]
                items.append(dict(device='hw:CARD=B,DEV=0',label='Interface B',rate=44100,channels=1))
                bridges.sync();self.assertEqual(len(created),2);self.assertFalse(first.stopped)
                selected=device_settings.load()['direct_input']
                items.pop(0);clock[0]=10;bridges.sync();self.assertTrue(first.stopped)
                self.assertEqual(device_settings.load()['direct_input'],selected)
                self.assertEqual(len(bridges.bridges),1)
                items.append(dict(device='hw:CARD=A,DEV=0',label='Interface A',rate=48000,channels=1))
                clock[0]=20;bridges.sync()
                self.assertEqual(created[-1][1][-1],'FXKit_Device_in')
                bridges.close();self.assertTrue(all(p.stopped for p,_ in created))

    def test_multiple_inputs_start_without_picking_an_arbitrary_source(self):
        from unittest.mock import patch
        import device_settings,raspberry_server as pi
        from contextlib import ExitStack
        with tempfile.TemporaryDirectory() as work,device_settings.using(Path(work)/'device.json'):
            items=[dict(device=f'hw:CARD={key},DEV=0',label=key,rate=48000,channels=1) for key in ('A','B')]
            from unittest.mock import Mock
            with patch.object(pi,'launch',side_effect=lambda *args:Mock(poll=lambda:None)),patch.object(pi,'wait_ports',side_effect=lambda p,prefix,n:[prefix+'capture_1']):
                bridges=pi.CaptureBridges(work,lambda:items);bridges.sync()
                self.assertEqual(len(bridges.bridges),2)
                self.assertNotIn('direct_input',device_settings.load())
                bridges.close()

    def test_external_effects_appear_on_connection_without_removing_support(self):
        from hardware import available_effect_devices
        from unittest.mock import patch
        profiles={
            'guitarix':{'native_editor':{'command':['guitarix']}},
            'zoom':{'external_device':True,'midi_names':['ZOOM G Series']},
            'pocket':{'external_device':True,'midi_names':['Pocket Master']},
        }
        with patch('hardware.shutil.which',return_value='/usr/bin/guitarix'):
            self.assertEqual(available_effect_devices(profiles,''),['guitarix'])
            for name,key in [('ZOOM G Series','zoom'),('Pocket Master','pocket')]:
                text=f'Client 20 : "{name}" [Kernel]\n  Port 0 : "{name}" (RWe)\n'
                self.assertEqual(available_effect_devices(profiles,text),['guitarix',key])
        self.assertEqual(set(profiles),{'guitarix','zoom','pocket'})

    def test_selects_usb_capture_and_hdmi_playback_by_stable_card_id(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            asound, sound = root / 'asound', root / 'sound'
            asound.mkdir()
            sound.mkdir()
            (asound / 'pcm').write_text(
                '00-00: Analog : Analog : playback 1\n'
                '01-00: HDMI : HDMI : playback 1\n'
                '03-02: USB Audio : USB Audio : playback 1 : capture 1\n'
            )
            usb = root / 'usb'
            usb.mkdir()
            for number, name, bus in ((0, 'Headphones', 'platform'),
                                      (1, 'vc4hdmi', 'platform'),
                                      (3, 'Interface', 'usb')):
                card = f'card{number}'
                (asound / card).mkdir()
                (asound / card / 'id').write_text(name + '\n')
                (sound / card).mkdir()
                target = root / f'device-{number}'
                target.mkdir()
                (target / 'subsystem').symlink_to(root / bus)
                (sound / card / 'device').symlink_to(target)
            self.assertEqual(audio_devices(asound, sound),
                             (['hw:CARD=Interface,DEV=2'], ['hw:CARD=vc4hdmi,DEV=0']))
            self.assertEqual(audio_devices(asound, sound, output_kind='usb'),
                             (['hw:CARD=Interface,DEV=2'], ['hw:CARD=Interface,DEV=2']))
            self.assertEqual(audio_devices(asound, sound, output_kind='all')[1],
                             ['hw:CARD=Headphones,DEV=0', 'hw:CARD=vc4hdmi,DEV=0', 'hw:CARD=Interface,DEV=2'])

    def test_multiple_candidates_require_an_explicit_device(self):
        with self.assertRaisesRegex(ValueError, '--input'):
            choose(None, ['hw:1', 'hw:2'], '--input', 'USB')
        self.assertEqual(choose('hw:2', ['hw:1', 'hw:2'], '--input', 'USB'), 'hw:2')

    def test_routing_labels_follow_audio_hardware_instead_of_effect_selection(self):
        import os
        from unittest.mock import patch
        import hardware, device_settings
        from tonelib_inputs import available_inputs, available_outputs
        from routing_labels import external_matrix
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            (root/'cards').write_text(
                ' 0 [Headphones     ]: bcm2835_headpho - bcm2835 Headphones\n'
                ' 1 [CODEC          ]: USB-Audio - USB Audio CODEC\n')
            env={'FX_KIT_AUDIO_INPUT':'hw:CARD=CODEC,DEV=0',
                 'FX_KIT_AUDIO_OUTPUT':'hw:CARD=Headphones,DEV=0'}
            ports={'FXKit_Device_in:capture_1':dict(audio=True,output=True,physical=True,connections=[]),
                   'system:playback_1':dict(audio=True,output=False,physical=True,connections=[]),
                   'system:playback_2':dict(audio=True,output=False,physical=True,connections=[])}
            with patch.object(hardware,'ASOUND_ROOT',root),patch.dict(os.environ,env),\
                    patch.object(device_settings,'load',return_value={'device':'zoom'}):
                self.assertEqual(available_inputs(ports)[0][0],'USB Audio CODEC · 1')
                self.assertEqual(available_outputs(ports)[0][0],'bcm2835 Headphones')
                self.assertEqual(external_matrix(ports)['system:playback_1']['label']['client'],'bcm2835 Headphones')
                self.assertEqual(hardware.alsa_device_label('hw:1,0'),'USB Audio CODEC')
