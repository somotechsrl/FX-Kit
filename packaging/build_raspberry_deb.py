#!/usr/bin/python3
"""Cross-build shared headless FX-Kit packages for Debian ARM boards."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
from build_rust import build as build_rust
from notices import install as install_notices
from versioning import package_version


ROOT = Path(__file__).resolve().parents[1]
PI = ROOT / 'packaging/raspberry'
VERSION = package_version()
NAME = 'fx-kit-bundle'
DIST = ROOT / 'dist'
ENGINE = shlex.split(os.environ.get('FX_KIT_BUILD_ENGINE', 'sudo -n docker'))
# Board profiles; every board of one architecture ships in the same bundle.
TARGETS = {
    'raspberry': dict(arch='armhf', triplet='arm-linux-gnueabihf', name=NAME,
                     version=VERSION, launcher='fx-kit-pi', config='raspberry.env',
                     title='Raspberry Pi 3 B+', hostname='fx-kit-pi3', output_kind='hdmi',
                     docs=PI / 'README.md'),
    'nanopi': dict(arch='armhf', triplet='arm-linux-gnueabihf', name=NAME,
                  version=VERSION,
                  launcher='fx-kit-nanopi', config='nanopi.env', title='NanoPi H3',
                  hostname='fx-kit-nanopi', output_kind='usb',
                  docs=ROOT / 'packaging/nanopi/README.md'),
}
ARCHITECTURES = sorted({profile['arch'] for profile in TARGETS.values()})


def boards(arch):
    return [target for target, profile in TARGETS.items() if profile['arch'] == arch]


def stage(package, arch='armhf'):
    targets = boards(arch)
    profile = TARGETS[targets[0]]
    name = profile['name']
    base = package / 'opt/fx-kit'
    ignore = shutil.ignore_patterns('__pycache__', '*.pyc', '*.so', 'vendor', 'state', 'log')
    runtime=base/'runtime';runtime.mkdir(parents=True)
    libexec=base/'libexec';libexec.mkdir()
    shutil.copy2(ROOT/'packaging/common/raise-audio-limits',libexec/'raise-audio-limits')
    for resource in ('web','locales','pocket'):
        shutil.copytree(ROOT/'runtime'/resource,runtime/resource,ignore=ignore)
    for resource in ('fx-kit.png','zoom_parameters.json','loopback-bind.c'):
        shutil.copy2(ROOT/'runtime'/resource,runtime/resource)
    app=base/'apps/tlzoom-kit';app.mkdir(parents=True)
    shutil.copytree(ROOT/'apps/tlzoom-kit/data',app/'data',symlinks=True,ignore=ignore)
    (app/'config').mkdir()
    shutil.copy2(ROOT/'apps/tlzoom-kit/config/kit.json',app/'config/kit.json')
    binaries=build_rust(profile['arch'])
    (base/'bin').mkdir()
    for binary in ('fx-kit-engine','fx-kit-rust'):
        shutil.copy2(binaries/binary,base/'bin'/binary)
    shutil.copy2(ROOT / 'apps.json', base / 'apps.json')
    config_path = base / 'apps/tlzoom-kit/config/kit.json'
    config = json.loads(config_path.read_text())
    config.update(instances=4, looper_columns=4, loop_seconds=120,
                  desktop_editors=False, ardour_return_only=False,desktop_audio=False)
    devices = config['effect_control']['devices']
    config['effect_control']['devices'] = {name: devices[name] for name in ('direct', 'zoom', 'pocket', 'guitarix', 'carla')}
    # Headless Carla: the rack comes from a .carxp project loaded in the browser.
    carla = config['effect_control']['devices']['carla']
    carla.pop('native_editor', None)
    carla['empty_text'] = 'Carla · Carica un progetto .carxp con plugin LV2 installati'
    config['effect_control'].update(default_device='guitarix',available_only=True)
    config_path.write_text(json.dumps(config, indent=2) + '\n')
    (base / 'apps/tlzoom-kit/vendor').mkdir()
    units = package / 'usr/lib/systemd/user'
    units.mkdir(parents=True)
    (package / 'usr/bin').mkdir(parents=True)
    docs = package / 'usr/share/doc' / name
    docs.mkdir(parents=True)
    for target in targets:
        board = TARGETS[target]
        launcher = package / 'usr/bin' / board['launcher']
        shutil.copy2(PI / 'fx-kit-pi', launcher)
        launcher.chmod(0o755)
        unit = (PI / 'fx-kit-raspberry.service').read_text()
        unit = unit.replace('Raspberry Pi', board['title']).replace('raspberry.env', board['config'])
        unit = unit.replace('/usr/bin/fx-kit-pi', '/usr/bin/' + board['launcher'])
        (units / f'fx-kit-{target}.service').write_text(unit)
        shutil.copy2(board['docs'], docs / f'README-{target}.md')
    for name in ('fx-kit-pi-wifi', 'fx-kit-pi-root'):
        command = package / 'usr/bin' / name
        shutil.copy2(PI / name, command)
        command.chmod(0o755)
    # Licenza di FX-Kit: GPL-3.0-or-later (testo completo in LICENSE).
    shutil.copy2(ROOT / 'LICENSE', docs / 'copyright')
    install_notices(docs / 'licenses', arch)
    limits=package/'usr/lib/systemd/system/user@.service.d'
    limits.mkdir(parents=True)
    (limits/'50-fx-kit-audio.conf').write_text('[Service]\nLimitRTPRIO=95\nLimitMEMLOCK=infinity\n')
    modules = package / 'usr/lib/modules-load.d'
    modules.mkdir(parents=True)
    (modules / 'fx-kit.conf').write_text('snd-seq\n')
    control = package / 'DEBIAN'
    control.mkdir()
    shutil.copy2(PI/'postinst',control/'postinst')
    (control/'postinst').chmod(0o755)
    dependencies = (
        'libc6 (>= 2.39), alsa-utils, jackd2, jack-example-tools, zita-ajbridge, a2jmidid, guitarix, '
        'libgstreamer1.0-0, gstreamer1.0-plugins-base, gstreamer1.0-plugins-good, '
        'gstreamer1.0-libav, libjack-jackd2-0, libasound2t64, liblo7, libsigc++-2.0-0v5, '
        'libsndfile1, libsamplerate0, librubberband2, libxml2, libstdc++6, '
        'libgcc-s1, libmagic1t64, procps, util-linux'
    )
    # LV2 plug-ins Carla can load on the board; projects name them by URI.
    suggests = 'network-manager, x42-plugins, guitarix-lv2, calf-plugins, dragonfly-reverb-lv2'
    (control / 'control').write_text(
        f'Package: {name}\nVersion: {profile["version"]}\nArchitecture: {profile["arch"]}\n'
        'Maintainer: Somotech <noreply@github.com>\nSection: sound\nPriority: optional\n'
        f'Depends: {dependencies}\n'
        f'Suggests: {suggests}\n'
        'Replaces: fx-kit-raspberry\nConflicts: fx-kit-raspberry\n'
        f'Description: FX-Kit headless audio engine for {" and ".join(TARGETS[t]["title"] for t in targets)}\n'
        ' ALSA audio, four loopers, Guitarix, Carla (LV2) and the browser interface.\n'
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--arch', choices=ARCHITECTURES, default=ARCHITECTURES[0])
    options = parser.parse_args()
    profile = TARGETS[boards(options.arch)[0]]
    DIST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='fx-kit-pi-') as work:
        context = Path(work)
        stage(context / 'package', options.arch)
        shutil.copy2(PI / 'Dockerfile', context)
        for patch in sorted((ROOT/'packaging').glob('sooperlooper-*.patch')):
            shutil.copy2(patch,context)
        shutil.copy2(ROOT/'packaging/carla-lv2-dry-wet.patch',context)
        subprocess.run([*ENGINE, 'build', '--network', 'host',
                        '--build-arg', f'TARGET_ARCH={profile["arch"]}',
                        '--build-arg', f'TARGET_TRIPLET={profile["triplet"]}',
                        '--build-arg', f'PACKAGE_NAME={profile["name"]}', '--output',
                        f'type=local,dest={DIST}', str(context)], check=True)
    package = DIST / f'{profile["name"]}_{profile["version"]}_{profile["arch"]}.deb'
    with package.open('rb') as stream:
        checksum = hashlib.file_digest(stream, 'sha256').hexdigest()
    package.with_suffix('.deb.sha256').write_text(f'{checksum}  {package.name}\n')
    print(package)


if __name__ == '__main__':
    main()
