"""USB discovery and manual sources must survive hotplug and exclude feedback."""
import sys,unittest,tempfile,os,json
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
from device_settings import capture_device,audio_inputs,load,save

class DeviceSettings(unittest.TestCase):
    def test_capture_identifies_stable_id_and_capture_clock(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);card=root/'card9';card.mkdir()
            (card/'id').write_text('Master');(card/'stream0').write_text('Sonicake Pocket Master USB\nPlayback:\n Rates: 48000\nCapture:\n Channels: 2\n Rates: 44100\n')
            profile={'audio_names':['Pocket Master']}
            self.assertEqual(capture_device(profile,root),dict(device='hw:CARD=Master,DEV=0',rate=44100,channels=2))
            (card/'stream0').unlink();self.assertIsNone(capture_device(profile,root))
    def test_manual_sources_pair_channels_and_exclude_returns(self):
        config=json.loads((ROOT/'apps/tlzoom-kit/config/kit.json').read_text())
        names=['USB:capture_1','USB:capture_2','TLZoom_Looper:common_out_1','TLZoom_Looper_4:common_out_1','TLZoom_Drums:out_1','FXKit_Device_in:capture_1','ardour:FX-Kit/audio_out 1']
        graph={name:dict(output=True,connections=[]) for name in names}
        graph['Output:playback_1']=dict(output=False,connections=[])
        self.assertEqual(audio_inputs(graph,config),[dict(id='jack:USB:capture_1',label='USB:capture_1',ports=['USB:capture_1','USB:capture_2'])])
    def test_choice_updates_preserve_the_other_selection(self):
        with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,XDG_CONFIG_HOME=directory):
            save(device='pocket');save(audio_source='jack:USB:capture_1')
            self.assertEqual(load(),dict(device='pocket',audio_source='jack:USB:capture_1'))
