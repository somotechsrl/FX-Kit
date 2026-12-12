"""Guard shared board profiles and ARM ABI selection before cross-building."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'packaging'))
sys.path.insert(0, str(ROOT / 'runtime'))
from build_raspberry_deb import stage, TARGETS
from platform_info import architecture_label


class ArmPackagingTests(unittest.TestCase):
    def test_board_packages_share_audio_profile_and_have_matching_entrypoints(self):
        configs = []
        with tempfile.TemporaryDirectory() as work:
            for target, profile in TARGETS.items():
                package = Path(work) / target
                stage(package, target)
                control = (package / 'DEBIAN/control').read_text()
                self.assertIn(f'Architecture: {profile["arch"]}\n', control)
                self.assertIn(f'Package: {profile["name"]}\n', control)
                launcher = package / 'usr/bin' / profile['launcher']
                self.assertTrue(launcher.stat().st_mode & 0o111)
                self.assertIn('/opt/fx-kit/bin/fx-kit-engine --headless', launcher.read_text())
                service = (package / f'usr/lib/systemd/user/fx-kit-{target}.service').read_text()
                self.assertIn(f'ExecStart=/usr/bin/{profile["launcher"]}\n', service)
                self.assertIn(f'.config/fx-kit/{profile["config"]}\n', service)
                config = json.loads((package / 'opt/fx-kit/apps/tlzoom-kit/config/kit.json').read_text())
                configs.append(config)
                self.assertEqual(config['instances'], 4)
                self.assertFalse(config['desktop_editors'])
                self.assertEqual(set(config['effect_control']['devices']), {'zoom', 'pocket', 'guitarix'})
            self.assertEqual(*configs)

    def test_architecture_labels_distinguish_32_and_64_bit_arm(self):
        for machine, label in [('armv7l', 'ARMHF'), ('aarch64', 'ARM64'), ('x86_64', 'AMD64')]:
            with self.subTest(machine=machine), patch('platform_info.platform.machine', return_value=machine):
                self.assertEqual(architecture_label(), label)


if __name__ == '__main__':
    unittest.main()
