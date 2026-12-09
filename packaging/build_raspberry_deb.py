#!/usr/bin/python3
"""Cross-build the native Raspberry Pi OS ARM64 package in a Debian builder."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
PI = ROOT / 'packaging/raspberry'
VERSION = (ROOT / 'VERSION').read_text().strip() + '~pi2'
NAME = 'fx-kit-raspberry'
DIST = ROOT / 'dist'
ENGINE = shlex.split(os.environ.get('FX_KIT_BUILD_ENGINE', 'sudo -n docker'))


def stage(package):
    base = package / 'opt/fx-kit'
    ignore = shutil.ignore_patterns('__pycache__', '*.pyc', '*.so', 'vendor', 'state', 'log')
    shutil.copytree(ROOT / 'runtime', base / 'runtime', ignore=ignore)
    shutil.copytree(ROOT / 'apps/tlzoom-kit', base / 'apps/tlzoom-kit', symlinks=True, ignore=ignore)
    shutil.copy2(ROOT / 'apps.json', base / 'apps.json')
    config_path = base / 'apps/tlzoom-kit/config/kit.json'
    config = json.loads(config_path.read_text())
    config.update(instances=4, looper_columns=4, loop_seconds=120,
                  desktop_editors=False, looper_post_fx=False, ardour_return_only=False)
    devices = config['effect_control']['devices']
    config['effect_control']['devices'] = {name: devices[name] for name in ('zoom', 'pocket', 'guitarix')}
    config['effect_control'].update(default_device='guitarix',available_only=True)
    config_path.write_text(json.dumps(config, indent=2) + '\n')
    (base / 'apps/tlzoom-kit/vendor').mkdir()
    for name in ('systemctl', 'systemd-run'):
        (base / 'runtime' / name).chmod(0o755)
    launcher = package / 'usr/bin/fx-kit-pi'
    launcher.parent.mkdir(parents=True)
    shutil.copy2(PI / launcher.name, launcher)
    launcher.chmod(0o755)
    units = package / 'usr/lib/systemd/user'
    units.mkdir(parents=True)
    shutil.copy2(PI / f'{NAME}.service', units)
    limits=package/'usr/lib/systemd/system/user@.service.d'
    limits.mkdir(parents=True)
    (limits/'50-fx-kit-audio.conf').write_text('[Service]\nLimitRTPRIO=95\nLimitMEMLOCK=infinity\n')
    modules = package / 'usr/lib/modules-load.d'
    modules.mkdir(parents=True)
    (modules / f'{NAME}.conf').write_text('snd-seq\n')
    docs = package / 'usr/share/doc' / NAME
    docs.mkdir(parents=True)
    shutil.copy2(PI / 'README.md', docs)
    control = package / 'DEBIAN'
    control.mkdir()
    shutil.copy2(PI/'postinst',control/'postinst')
    (control/'postinst').chmod(0o755)
    dependencies = (
        'alsa-utils, jackd2, jack-example-tools, zita-ajbridge, guitarix, python3, python3-gi, python3-numpy, '
        'gir1.2-gstreamer-1.0, gstreamer1.0-plugins-base, gstreamer1.0-plugins-good, '
        'gstreamer1.0-libav, libjack-jackd2-0, libasound2t64, liblo7, libsigc++-2.0-0v5, '
        'libsndfile1, libsamplerate0, librubberband2, libxml2, libstdc++6, '
        'libgcc-s1, procps, util-linux'
    )
    (control / 'control').write_text(
        f'Package: {NAME}\nVersion: {VERSION}\nArchitecture: arm64\n'
        'Maintainer: Somotech <noreply@github.com>\nSection: sound\nPriority: optional\n'
        f'Depends: {dependencies}\n'
        'Description: FX-Kit headless audio engine for Raspberry Pi OS\n'
        ' USB capture, HDMI playback and the browser interface over SSH.\n'
    )


def main():
    DIST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='fx-kit-pi-') as work:
        context = Path(work)
        stage(context / 'package')
        shutil.copy2(PI / 'Dockerfile', context)
        subprocess.run([*ENGINE, 'build', '--network', 'host', '--output',
                        f'type=local,dest={DIST}', str(context)], check=True)
    package = DIST / f'{NAME}_{VERSION}_arm64.deb'
    with package.open('rb') as stream:
        checksum = hashlib.file_digest(stream, 'sha256').hexdigest()
    package.with_suffix('.deb.sha256').write_text(f'{checksum}  {package.name}\n')
    print(package)


if __name__ == '__main__':
    main()
