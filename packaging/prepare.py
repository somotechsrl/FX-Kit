#!/usr/bin/python3
"""Prepare the single runtime from the canonical FX-Kit application sources.

Proprietary binaries are local build inputs, never files in the source repo.
No package or image is downloaded on the target computer during installation.
"""
import json,os,shutil,subprocess,time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];STAGE=ROOT/'.cache-build/context'
APPS=json.loads((ROOT/'apps.json').read_text());VENDOR=ROOT/'.cache-build/vendor'
STAGE.mkdir(parents=True,exist_ok=True)
for name in ('runtime','apps'):
    if (STAGE/name).exists():shutil.rmtree(STAGE/name)
common=STAGE/'runtime'
shutil.copytree(ROOT/'runtime',common,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
# Match the Ubuntu 24.04 Mesa libraries of the common runtime. These small
# GLVND providers are not present in the original Wine image.
for source,name in [
    ('/usr/lib/x86_64-linux-gnu/libEGL.so.1','libEGL.so.1'),
    ('/usr/share/doc/libegl1/copyright','libEGL-copyright'),
    ('/usr/lib/x86_64-linux-gnu/libEGL_mesa.so.0','libEGL_mesa.so.0'),
    ('/usr/share/glvnd/egl_vendor.d/50_mesa.json','50_mesa.json'),
    ('/usr/share/doc/libegl-mesa0/copyright','libEGL-mesa-copyright')]:
    shutil.copy2(source,common/name)
legacy=STAGE/'legacy'
if not legacy.exists():
    shutil.copytree(ROOT.parent/'TlZoom-kit/dist/TlZoom-kit.AppDir',legacy,symlinks=True)
lock=legacy/'usr/share/tlzoom-kit/kit/vendor/slgui-lock.so'
for app in APPS:
    source=ROOT/'apps'/app;dest=STAGE/'apps'/app
    shutil.copytree(source,dest,symlinks=True,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    vendor=dest/'vendor';vendor.mkdir(exist_ok=True)
    shutil.copy2(lock,vendor/'slgui-lock.so')
    if app in ('tsmega-kit','tonelib-kit'):
        shutil.copy2(VENDOR/'ToneLib-GFX',vendor/'ToneLib-GFX')
    if app=='sonicmaster-kit':
        shutil.copytree(VENDOR/'sonicmaster',vendor/'sonicmaster',dirs_exist_ok=True)
    binary=dest/'config/Jack/Drivers.d/tsmega-midi';cfile=binary.with_suffix('.c')
    if cfile.exists():
        subprocess.run(['cc','-O2',str(cfile),'-Wl,-l:libasound.so.2','-o',str(binary)],check=True)
        # The launcher recompiles only if the C source is newer.
        os.utime(binary,(cfile.stat().st_mtime+1,cfile.stat().st_mtime+1))
shutil.copytree(VENDOR/'guitar-lab',STAGE/'guitar-lab',dirs_exist_ok=True)
shutil.copy2(ROOT/'apps.json',STAGE/'apps.json')
shutil.copy2(ROOT/'packaging/Dockerfile',STAGE/'Dockerfile')
print(STAGE)
