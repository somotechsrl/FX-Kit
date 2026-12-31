#!/usr/bin/python3
"""Run JACK audio checks in a private IPC namespace, away from live desktop audio."""
import argparse,os,shlex,subprocess
from pathlib import Path
from versioning import package_version,runtime_image

ROOT=Path(__file__).resolve().parents[1]
ENGINE=shlex.split(os.environ.get('FX_KIT_BUILD_ENGINE','sudo -n docker'))
image=runtime_image()
parser=argparse.ArgumentParser()
mode=parser.add_mutually_exclusive_group()
mode.add_argument('--plettro',type=Path,help='Test Chocolate double taps against the provided Plettro LV2 bundle.')
mode.add_argument('--rust-desktop',action='store_true',help='Test Rust-owned vendor editors in a private desktop X server.')
mode.add_argument('--rust-carla-editor',action='store_true',help='Test Carla editor reopening and project import with private JACK and X11.')
mode.add_argument('--rust-isolated',action='store_true',help='Run the Rust engine and public bridge against two private JACK servers.')
mode.add_argument('--rust-sync',action='store_true',help='Measure loop alignment on private JACK without switching vendor editors.')
mode.add_argument('--rust-pan',action='store_true',help='Measure Rust loop panning and resume fade on private JACK.')
mode.add_argument('--rust-engine',action='store_true',help='Test the Rust-owned engine against private JACK and disposable data.')
mode.add_argument('--carla-chain',action='store_true',help='Edit a Carla chain on private JACK and measure the interruptions.')
parser.add_argument('--gfx',type=Path,metavar='VST3_BUNDLE',help='With --carla-chain, also play the installed ToneLib GFX in the chain.')
parser.add_argument('--jack-lost',action='store_true',help='Only end JACK under the engine and start it again.')
parser.add_argument('--packaged',action='store_true',help='Test the engine executable installed inside the image.')
parser.add_argument('--image',help='Use a prepared validation image, including a target ARM ABI image.')
args=parser.parse_args()
image=args.image or image
binary='/opt/fx-kit/bin/fx-kit-engine' if args.packaged else '/work/target/debug/fx-kit-engine'
container=[*ENGINE,'run','--rm','--network','none','--ipc','private','--env','FX_KIT_RUNTIME_VERSION='+package_version(),
           '--mount',f'type=bind,src={ROOT},dst=/work','--workdir','/work']
if args.plettro:
    bundle=args.plettro.resolve()
    if not (bundle/'manifest.ttl').is_file():
        parser.error('Expected an LV2 bundle')
    container += ['--mount',f'type=bind,src={bundle},dst=/usr/lib/lv2/Plettro.lv2,readonly','--env','FX_KIT_QA_PLETTRO=1']
if args.jack_lost:
    subprocess.run([*container,'--init','--shm-size','256m','--user','0','--device','/dev/snd/seq','--env','FX_KIT_QA_RUST_BINARY='+binary,'--env','FX_KIT_RESOURCE_ROOT=/opt/fx-kit',
                    '--entrypoint','/usr/bin/python3',image,'-u','tests/jack_lost_smoke.py'],check=True,timeout=240)
elif not args.carla_chain:
    desktop = args.rust_desktop or args.rust_carla_editor or bool(args.plettro)
    subprocess.run([*container, '--init', '--shm-size', '256m', '--user', '0', '--device', '/dev/snd/seq', '--env', 'FX_KIT_QA_RUST_BINARY='+binary, '--env', 'PYTHONPATH=/work/tests', '--env', 'FX_KIT_QA_PRIVATE_IPC=1', '--env', 'FX_KIT_QA_RUST_ISOLATED='+str(int(args.rust_isolated)), '--env','FX_KIT_QA_SYNC_ONLY='+str(int(args.rust_sync)),
                    '--env', 'FX_KIT_QA_RUST_DESKTOP='+str(int(desktop)), '--env', 'FX_KIT_QA_PAN_ONLY='+str(int(args.rust_pan)),
                    '--env', 'FX_KIT_QA_CARLA_EDITOR='+str(int(args.rust_carla_editor)),
                    '--entrypoint', '/usr/bin/xvfb-run' if desktop else '/usr/bin/python3', image,
                    *(['-a','python3'] if desktop else []), 'tests/rust_engine_smoke.py'],
                   check=True, timeout=300)
else:
    mounts=[]
    if args.gfx:
        bundle=args.gfx.resolve()
        if not bundle.is_dir():
            parser.error('--gfx requires the ToneLib GFX VST3 bundle directory.')
        mounts=['--mount',f'type=bind,src={bundle},dst=/usr/local/lib/vst3/ToneLib-GFX.vst3,readonly']
    subprocess.run([*container,'--init','--shm-size','256m','--user','0',
                    '--env','FX_KIT_QA_RUST_BINARY='+binary,
                    *mounts,
                    '--entrypoint','/usr/bin/xvfb-run',image,
                    '-a','-s','-screen 0 1280x1024x24 -nolisten tcp','bash','-c','openbox --sm-disable >/tmp/openbox.log 2>&1 & '
                    'while ! xprop -root _NET_SUPPORTING_WM_CHECK | grep -q "window id"; do sleep .1; done; '
                    'exec python3 -u tests/carla_chain_smoke.py'],check=True,timeout=180)
