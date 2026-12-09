#!/usr/bin/python3
"""Build the verified NAM LV2 + desktop UI from pinned upstream sources.

Does not install files or modify the user's plugin directories. Build dependencies:
cmake, make, C/C++ toolchain, git, libcairo2-dev, libx11-dev and lv2-dev.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess

ROOT=Path(__file__).resolve().parents[1]
NAM_REPO='https://github.com/mikeoliphant/neural-amp-modeler-lv2.git'
NAM_COMMIT='3d0e1c26a4cfb7085b185811dd564f7ec7ec4991'
UI_REPO='https://github.com/brummer10/neural-amp-modeler-ui.git'
UI_COMMIT='ee23316ceb47256273414dda1a5b640f35d41d4e'


def run(*args,**kwargs):
    subprocess.run(list(map(str,args)),check=True,**kwargs)


def checkout(path,url,revision):
    if not path.exists():
        run('git','clone','--no-checkout',url,path)
        run('git','-C',path,'checkout','--detach',revision)
    actual=subprocess.check_output(['git','-C',str(path),'rev-parse','HEAD'],text=True).strip()
    if actual!=revision:raise RuntimeError('Unexpected source revision: '+str(path))
    if subprocess.check_output(['git','-C',str(path),'diff','--name-only','HEAD']):
        raise RuntimeError('Modified source checkout: '+str(path))
    run('git','-C',path,'submodule','update','--init','--recursive','--jobs','4')


def build(work,output):
    source=work/'source';ui=work/'ui';build_dir=source/'build-local'
    work.mkdir(parents=True,exist_ok=True)
    checkout(source,NAM_REPO,NAM_COMMIT);checkout(ui,UI_REPO,UI_COMMIT)
    # Use the platform toolchain and shared C++ runtime. The upstream prebuilt
    # 0.2.3 binary crashed in Carla restoring model state; this build passes.
    run('cmake','-S',source,'-B',build_dir,'-DCMAKE_BUILD_TYPE=RelWithDebInfo',
        '-DUSE_NATIVE_ARCH=OFF','-DBUILD_INTERNAL_STATIC_WAVENET=OFF')
    run('cmake','--build',build_dir,'-j4')
    run('make','-C',ui,'-j4')
    output.mkdir(parents=True,exist_ok=True)
    shutil.copytree(build_dir/'neural_amp_modeler.lv2',output,dirs_exist_ok=True)
    shutil.copytree(ui/'bin/Neural_Amp_Modeler_ui.lv2',output,dirs_exist_ok=True)
    shutil.copy2(source/'LICENCE.md',output/'COPYING')
    shutil.copy2(ui/'libxputty/LICENSE',output/'COPYING-UI')
    (output/'build-info.json').write_text(json.dumps(dict(version='0.2.3',source=NAM_REPO,
        commit=NAM_COMMIT,ui_source=UI_REPO,ui_commit=UI_COMMIT),indent=2)+'\n')
    print(output)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work',type=Path,default=ROOT/'.cache-build/nam-install')
    parser.add_argument('--output',type=Path,default=ROOT/'.cache-build/nam/neural_amp_modeler.lv2')
    args=parser.parse_args();build(args.work.resolve(),args.output.resolve())
