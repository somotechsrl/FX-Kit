"""USB discovery and manual sources must survive hotplug and exclude feedback."""
import sys,unittest,tempfile,os,json
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
from device_settings import capture_device,load,save

class DeviceSettings(unittest.TestCase):
    def test_capture_identifies_stable_id_and_capture_clock(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);card=root/'card9';card.mkdir()
            (card/'id').write_text('Master');(card/'stream0').write_text('Sonicake Pocket Master USB\nPlayback:\n Rates: 48000\nCapture:\n Channels: 2\n Rates: 44100\n')
            profile={'audio_names':['Pocket Master']}
            self.assertEqual(capture_device(profile,root),dict(device='hw:CARD=Master,DEV=0',rate=44100,channels=2))
            (card/'stream0').unlink();self.assertIsNone(capture_device(profile,root))
    def test_choice_updates_preserve_the_other_selection(self):
        with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,XDG_CONFIG_HOME=directory):
            save(device='pocket');save(audio_source='jack:USB:capture_1')
            self.assertEqual(load(),dict(device='pocket',audio_source='jack:USB:capture_1'))
