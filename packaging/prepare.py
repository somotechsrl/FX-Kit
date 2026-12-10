#!/usr/bin/python3
"""Prepare the single runtime from the canonical FX-Kit application sources.

Only the selected application and the common runtime enter the build context.
No package or image is downloaded on the target computer during installation.
"""
import json,os,shutil,subprocess
from build_rust import build as build_rust
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];STAGE=ROOT/'.cache-build/context'
APPS=json.loads((ROOT/'apps.json').read_text())
# The container and host launchers come from the same locked Rust workspace.
build_rust()
binaries=STAGE/'bin';binaries.mkdir(parents=True,exist_ok=True)
for name in ('fx-kit-engine','fx-kit-rust'):
    shutil.copy2(ROOT/'target/release'/name,binaries/name)

STAGE.mkdir(parents=True,exist_ok=True)
for name in ('runtime','apps'):
    if (STAGE/name).exists():shutil.rmtree(STAGE/name)
common=STAGE/'runtime'
common.mkdir()
for name in ('web','locales','pocket'):
    shutil.copytree(ROOT/'runtime'/name,common/name)
for name in ('fx-kit.png','zoom_parameters.json','loopback-bind.c','jack_client_name.c','jack_isolated_bridge.c','ToneLib-Zoom'):
    shutil.copy2(ROOT/'runtime'/name,common/name)
subprocess.run(['cc','-shared','-fPIC','-O2',str(common/'loopback-bind.c'),'-ldl','-o',str(common/'loopback-bind.so')],check=True)
vendor_source=ROOT/'.cache-build/vendor'
for name in ('legacy','native','guitar-lab'):
    if (STAGE/name).exists():shutil.rmtree(STAGE/name)
native=STAGE/'native';native.mkdir()
shutil.copy2(vendor_source/'ToneLib-GFX',native/'ToneLib-GFX')
shutil.copytree(vendor_source/'sonicmaster',native/'sonicmaster',symlinks=True)
shutil.copytree(ROOT/'apps/tonelib-kit/config/Gadwin',native/'gfx-profile/Gadwin',ignore=shutil.ignore_patterns('*.reginfo','*_temp*'))
shutil.copy2(ROOT/'apps/tonelib-kit/config/gfx-profile-updates.json',native/'gfx-profile/updates.json')
legacy=STAGE/'legacy';legacy.mkdir()
shutil.copytree(vendor_source/'tlzoom-legacy/usr/lib',legacy/'usr/lib',symlinks=True)
shutil.copy2(vendor_source/'tlzoom-legacy/usr/share/tlzoom-kit/kit/vendor/ToneLib-Zoom',legacy/'ToneLib-Zoom')
for app in APPS:
    source=ROOT/'apps'/app;dest=STAGE/'apps'/app
    (dest/'config').mkdir(parents=True)
    shutil.copy2(source/'config/kit.json',dest/'config/kit.json')
    shutil.copytree(source/'data',dest/'data',symlinks=True)
    if (source/'VERSION').exists():shutil.copy2(source/'VERSION',dest/'VERSION')
shutil.copy2(ROOT/'apps.json',STAGE/'apps.json')
shutil.copy2(ROOT/'packaging/Dockerfile',STAGE/'Dockerfile')
shutil.copy2(ROOT/'packaging/sooperlooper-sync-bounds.patch',STAGE/'sooperlooper-sync-bounds.patch')
shutil.copy2(ROOT/'packaging/audio-plugin-libraries.txt',STAGE/'audio-plugin-libraries.txt')
print(STAGE)
