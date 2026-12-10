"""Destructive writes must never start on a changed or mounted destination."""
import hashlib
import json
from pathlib import Path
import stat
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'packaging'))
from flash_sd import flash


class FlashGuardsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.image = Path(self.temp.name) / 'image'
        self.image.write_bytes(b'prepared image')
        self.digest = hashlib.sha256(self.image.read_bytes()).hexdigest()
        self.device = Path('/dev/disk/by-id/test-sd')
        self.report = Path(self.temp.name) / 'report'

    def call(self, digest=None):
        flash(self.image, self.device, 80, 8000000000, digest or self.digest, 1, self.report)

    def test_bad_image_hash_does_not_open_destination(self):
        with patch('flash_sd.os.open') as opened:
            with self.assertRaisesRegex(ValueError, 'Checksum'):
                self.call('0' * 64)
            opened.assert_not_called()

    def test_mounted_partition_prevents_any_destination_open(self):
        tree = dict(blockdevices=[dict(path='/dev/fake', mountpoints=[None], children=[
            dict(path='/dev/fake1', mountpoints=['/mounted'])])])
        with patch('flash_sd.subprocess.check_output', return_value=json.dumps(tree)), patch('flash_sd.os.open') as opened:
            with self.assertRaisesRegex(ValueError, 'montato'):
                self.call()
            opened.assert_not_called()

    def test_reinserted_sd_is_rejected_before_first_write(self):
        tree = json.dumps(dict(blockdevices=[dict(path='/dev/fake', mountpoints=[None])]))
        with patch('flash_sd.subprocess.check_output', return_value=tree), \
             patch('flash_sd.os.open', return_value=99), patch('flash_sd.os.close'), \
             patch('flash_sd.os.fstat', return_value=SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=0)), \
             patch('flash_sd.Path.read_text', return_value='1'), \
             patch('flash_sd.fcntl.ioctl', side_effect=[struct.pack('Q', 81), struct.pack('Q', 8000000000)]), \
             patch('flash_sd.os.write') as written:
            with self.assertRaisesRegex(ValueError, 'cambiati'):
                self.call()
            written.assert_not_called()
        self.assertFalse(self.report.exists())


if __name__ == '__main__':
    unittest.main()
