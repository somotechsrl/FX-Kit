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
from build_raspberry_deb import ARCHITECTURES, boards, stage, TARGETS
from platform_info import architecture_label


class ArmPackagingTests(unittest.TestCase):
    def test_one_armhf_bundle_carries_every_board_entrypoint(self):
        self.assertEqual(ARCHITECTURES, ['armhf'])
        self.assertEqual(set(boards('armhf')), {'raspberry', 'nanopi'})
        with tempfile.TemporaryDirectory() as work:
            package = Path(work) / 'armhf'
            stage(package, 'armhf')
            control = (package / 'DEBIAN/control').read_text()
            self.assertIn('Architecture: armhf\n', control)
            self.assertIn('Package: fx-kit-bundle\n', control)
            for target, profile in TARGETS.items():
                launcher = package / 'usr/bin' / profile['launcher']
                self.assertTrue(launcher.stat().st_mode & 0o111)
                self.assertIn('/opt/fx-kit/bin/fx-kit-engine --headless', launcher.read_text())
                service = (package / f'usr/lib/systemd/user/fx-kit-{target}.service').read_text()
                self.assertIn(f'ExecStart=/usr/bin/{profile["launcher"]}\n', service)
                self.assertIn(f'.config/fx-kit/{profile["config"]}\n', service)
                self.assertTrue((package / f'usr/share/doc/fx-kit-bundle/README-{target}.md').is_file())
            config = json.loads((package / 'opt/fx-kit/apps/tlzoom-kit/config/kit.json').read_text())
            self.assertEqual(config['instances'], 4)
            self.assertFalse(config['desktop_editors'])
            devices = config['effect_control']['devices']
            self.assertEqual(set(devices), {'direct', 'zoom', 'pocket', 'guitarix', 'carla'})
            # Headless Carla: no Carla Control, the rack is loaded from a project.
            self.assertNotIn('native_editor', devices['carla'])
            self.assertIn('.carxp', devices['carla']['empty_text'])
            self.assertIn('libmagic1t64', control)

    def test_architecture_labels_distinguish_32_and_64_bit_arm(self):
        for machine, label in [('armv7l', 'ARMHF'), ('aarch64', 'ARM64'), ('x86_64', 'AMD64')]:
            with self.subTest(machine=machine), patch('platform_info.platform.machine', return_value=machine):
                self.assertEqual(architecture_label(), label)


if __name__ == '__main__':
    unittest.main()
