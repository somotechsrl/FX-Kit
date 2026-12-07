import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime'))
from raspberry_server import audio_devices, choose


class RaspberryAudioTests(unittest.TestCase):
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

    def test_multiple_candidates_require_an_explicit_device(self):
        with self.assertRaisesRegex(ValueError, '--input'):
            choose(None, ['hw:1', 'hw:2'], '--input', 'USB')
        self.assertEqual(choose('hw:2', ['hw:1', 'hw:2'], '--input', 'USB'), 'hw:2')
