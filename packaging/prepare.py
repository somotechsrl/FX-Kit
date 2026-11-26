#!/usr/bin/python3
"""Prepare the single runtime from the canonical FX-Kit application sources.

Only the selected application and the common runtime enter the build context.
No package or image is downloaded on the target computer during installation.
"""
import json,os,shutil,subprocess,time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];STAGE=ROOT/'.cache-build/context'
APPS=json.loads((ROOT/'apps.json').read_text())
STAGE.mkdir(parents=True,exist_ok=True)
for name in ('runtime','apps'):
    if (STAGE/name).exists():shutil.rmtree(STAGE/name)
common=STAGE/'runtime'
shutil.copytree(ROOT/'runtime',common,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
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
    shutil.copytree(source,dest,symlinks=True,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    vendor=dest/'vendor';vendor.mkdir(exist_ok=True)
    binary=dest/'config/Jack/Drivers.d/tsmega-midi';cfile=binary.with_suffix('.c')
    if cfile.exists():
        subprocess.run(['cc','-O2',str(cfile),'-Wl,-l:libasound.so.2','-o',str(binary)],check=True)
        # The launcher recompiles only if the C source is newer.
        os.utime(binary,(cfile.stat().st_mtime+1,cfile.stat().st_mtime+1))
shutil.copy2(ROOT/'apps.json',STAGE/'apps.json')
shutil.copy2(ROOT/'packaging/Dockerfile',STAGE/'Dockerfile')
shutil.copy2(ROOT/'packaging/audio-plugin-libraries.txt',STAGE/'audio-plugin-libraries.txt')
print(STAGE)
