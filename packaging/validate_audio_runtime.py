#!/usr/bin/python3
"""Run JACK audio checks in a private IPC namespace, away from live desktop audio."""
import argparse,json,os,shlex,subprocess,time
from pathlib import Path
from versioning import package_version,runtime_image

ROOT=Path(__file__).resolve().parents[1]
ENGINE=shlex.split(os.environ.get('FX_KIT_BUILD_ENGINE','sudo -n docker'))
image=runtime_image()
parser=argparse.ArgumentParser()
mode=parser.add_mutually_exclusive_group()
mode.add_argument('--rust-desktop',action='store_true',help='Test Rust-owned vendor editors in a private desktop X server.')
mode.add_argument('--rust-carla-editor',action='store_true',help='Test Carla editor reopening and project import with private JACK and X11.')
mode.add_argument('--rust-isolated',action='store_true',help='Run the Rust engine and public bridge against two private JACK servers.')
mode.add_argument('--rust-sync',action='store_true',help='Measure loop alignment on private JACK without switching vendor editors.')
mode.add_argument('--rust-pan',action='store_true',help='Measure Rust loop panning and resume fade on private JACK.')
mode.add_argument('--rust-engine',action='store_true',help='Test the Rust-owned engine against private JACK and disposable data.')
mode.add_argument('--rust-client',action='store_true',help='Test typed Rust commands against disposable loops with private JACK/IPC.')
mode.add_argument('--browser',action='store_true',help='Test the shared Chocolate bar and effect layout in a host browser against private JACK and disposable data.')
mode.add_argument('--gfx-controllers',action='store_true',help='Test assigned GFX controllers after inserting effects and the protected desktop editor.')
mode.add_argument('--web',action='store_true',help='Test loopback HTTP against real isolated loop engines, effects and scenes.')
mode.add_argument('--web-desktop',action='store_true',help='Test ToneLib GFX readback through a nested X11 editor and the local API.')
mode.add_argument('--raspberry',action='store_true',help='Test the headless Raspberry profile with private simulated audio hardware.')
mode.add_argument('--record-in-place',action='store_true',
                    help='Test live quantized recording with a private JACK server and ALSA sequencer.')
mode.add_argument('--gui-paint',action='store_true',help='Verify GUI drawing survives missing X11 frame acknowledgements.')
mode.add_argument('--device-switch',action='store_true',help='Verify real Carla shutdown preserves JACK peer processing.')
mode.add_argument('--isolated-jack',action='store_true',help='Test the private JACK audio bridge.')
mode.add_argument('--carla',action='store_true',help='Verify Carla bypass and project restore with private JACK and X11.')
mode.add_argument('--carla-gfx',type=Path,metavar='VST3_BUNDLE',
                  help='Test the installed ToneLib GFX VST3 with private JACK and X11.')
mode.add_argument('--wait-loop',action='store_true',help='Test queued REC on the next live loop boundary, without restarting audio.')
mode.add_argument('--rec-play',action='store_true',help='Test REC/PLAY restarting recorded loops with and without Sync.')
mode.add_argument('--native-windows',action='store_true',help='Verify standalone native editor window controls and embedded editor regression.')
mode.add_argument('--post-fx',action='store_true',help='Test the Carla Post FX rack with private JACK and X11.')
mode.add_argument('--ratatouille',type=Path,metavar='LV2_BUNDLE',
                  help='Test Ratatouille bypass with a private JACK server.')
mode.add_argument('--nam',type=Path,metavar='LV2_BUNDLE',
                  help='Test NAM loading, model restore and custom UI with private JACK.')
parser.add_argument('--nam-model',type=Path,help='Model file for --nam (copied to disposable storage).')
parser.add_argument('--headless-target',choices=('raspberry','nanopi'),default='raspberry',
                    help='Board profile for --raspberry headless audio validation.')
parser.add_argument('--packaged',action='store_true',help='Test the engine executable installed inside the image.')
parser.add_argument('--image',help='Use a prepared validation image, including a target ARM ABI image.')
args=parser.parse_args()
image=args.image or image
container=[*ENGINE,'run','--rm','--network','host' if args.browser or args.rust_client else 'none','--ipc','private','--env','FX_KIT_RUNTIME_VERSION='+package_version(),
           '--mount',f'type=bind,src={ROOT},dst=/work','--workdir','/work']
if args.rust_engine or args.rust_sync or args.rust_pan or args.rust_isolated or args.rust_desktop or args.rust_carla_editor:
    desktop = args.rust_desktop or args.rust_carla_editor
    subprocess.run([*container, '--init', '--shm-size', '256m', '--user', '0', '--device', '/dev/snd/seq', '--env', 'FX_KIT_QA_RUST_BINARY='+('/opt/fx-kit/bin/fx-kit-engine' if args.packaged else '/work/target/debug/fx-kit-engine'), '--env', 'PYTHONPATH=/work/runtime', '--env', 'FX_KIT_QA_PRIVATE_IPC=1', '--env', 'FX_KIT_QA_RUST_ISOLATED='+str(int(args.rust_isolated)), '--env','FX_KIT_QA_SYNC_ONLY='+str(int(args.rust_sync)),
                    '--env', 'FX_KIT_QA_RUST_DESKTOP='+str(int(desktop)), '--env', 'FX_KIT_QA_PAN_ONLY='+str(int(args.rust_pan)),
                    '--env', 'FX_KIT_QA_CARLA_EDITOR='+str(int(args.rust_carla_editor)),
                    '--entrypoint', '/usr/bin/xvfb-run' if desktop else '/usr/bin/python3', image,
                    *(['-a','python3'] if desktop else []), 'tests/rust_engine_smoke.py'],
                   check=True, timeout=150)
elif args.browser or args.rust_client:
    session=ROOT/('.cache-build/rust-client-session.json' if args.rust_client else '.cache-build/chocolate-bar-session.json')
    session.unlink(missing_ok=True)
    name=f'fx-kit-browser-validation-{os.getpid()}'
    with (ROOT/'.cache-build/chocolate-bar-engine.log').open('w') as log:
        process=subprocess.Popen([*container,'--name',name,'--init','--user','0',
            '--device','/dev/snd/seq','--env','FX_KIT_QA_MANIFEST=/work/.cache-build/'+session.name,
            '--entrypoint','/usr/bin/dbus-run-session',image,'--','python3','tests/web_runtime_probe.py'],
            stdout=log,stderr=subprocess.STDOUT)
        try:
            deadline=time.monotonic()+40
            while not session.exists():
                if process.poll() is not None or time.monotonic()>deadline:
                    raise RuntimeError('Browser probe did not start; see .cache-build/chocolate-bar-engine.log')
                time.sleep(.1)
            subprocess.run([*ENGINE,'exec',name,'chown',f'{os.getuid()}:{os.getgid()}',
                            '/work/.cache-build/'+session.name],check=True)
            env=dict(os.environ,FX_KIT_QA_SESSION=str(session),FX_KIT_QA_CONTAINER=name)
            if args.rust_client:
                private=json.loads(session.read_text());private['qa_private_ipc']=True
                session.write_text(json.dumps(private))
                cargo=Path.home()/'.cargo/bin/cargo'
                subprocess.run([str(cargo),'test','--locked','-p','fx-kit-core','--test','private_engine',
                                '--','--ignored','--nocapture'],env=env,check=True,timeout=150)
            else:
                python=os.environ.get('FX_KIT_BROWSER_PYTHON',str(ROOT/'.cache-build/web-qa-venv/bin/python'))
                subprocess.run([python,'-u','tests/chocolate_bar_browser_smoke.py'],env=env,check=True,timeout=150)
        finally:
            subprocess.run([*ENGINE,'stop','--time','5',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            process.wait(timeout=15)
            session.unlink(missing_ok=True)
elif args.raspberry:
    subprocess.run([*container,'--init','--user','0','--device','/dev/snd/seq',
                    '--env','FX_KIT_TEST_HEADLESS_TARGET='+args.headless_target,
                    '--entrypoint','/usr/bin/python3',image,'tests/raspberry_runtime_smoke.py'],
                   check=True,timeout=100)
elif args.web or args.web_desktop or args.gfx_controllers:
    test=['python3','tests/web_audio_smoke.py']
    if args.web_desktop or args.gfx_controllers:
        test=['xvfb-run','-a','-s','-screen 0 1600x1000x24 -nolisten tcp','bash','-c',
              'openbox --sm-disable >/tmp/openbox.log 2>&1 & exec ' + shlex.join(test)]
        container+=['--env','FX_KIT_TEST_DESKTOP=1']
    if args.gfx_controllers:container+=['--env','FX_KIT_TEST_CONTROLLER_ONLY=1']
    subprocess.run([*container,'--init','--user','0','--device','/dev/snd/seq',
                    '--entrypoint','/usr/bin/dbus-run-session',image,'--',*test],check=True,timeout=180)
elif args.nam:
    bundle=args.nam.resolve()
    if not (bundle/'manifest.ttl').is_file() or not args.nam_model or not args.nam_model.is_file():
        parser.error('--nam requires an LV2 bundle and --nam-model file.')
    subprocess.run([*container,'--init','--mount',f'type=bind,src={bundle},dst=/test-lv2/neural_amp_modeler.lv2,readonly',
                    '--mount',f'type=bind,src={args.nam_model.resolve()},dst=/test-model.nam,readonly',
                    '--env','LV2_PATH=/test-lv2','--entrypoint','/usr/bin/xvfb-run',image,
                    '-a','python3','-u','tests/nam_live_smoke.py'],check=True,timeout=60)
elif args.ratatouille:
    bundle=args.ratatouille.resolve()
    if not (bundle/'manifest.ttl').is_file():
        parser.error('Expected a Ratatouille LV2 bundle with manifest.ttl.')
    subprocess.run([*container,'--mount',f'type=bind,src={bundle},dst=/test-lv2/Ratatouille.lv2,readonly',
                    '--env','LV2_PATH=/test-lv2','--entrypoint','/usr/bin/python3',image,
                    'tests/ratatouille_bypass_smoke.py'],check=True,timeout=30)
elif args.native_windows:
    subprocess.run([*container,'--init','--entrypoint','/bin/bash',image,'-c',
                    'Xvfb :87 -screen 0 1600x1000x24 -nolisten tcp >/tmp/xvfb.log 2>&1 & '
                    'export DISPLAY=:87; sleep .5; '
                    'openbox --sm-disable >/tmp/openbox.log 2>&1 & sleep .5; '
                    'python3 tests/native_standalone_gui_smoke.py && '
                    'python3 tests/native_standalone_gui_smoke.py --sonicmaster && '
                    'python3 tests/native_pane_gui_smoke.py'],check=True,timeout=65)
elif args.gui_paint:
    subprocess.run([*container,'--entrypoint','/usr/bin/python3',image,
                    'tests/gui_paint_clock_smoke.py'],check=True,timeout=30)
elif args.isolated_jack:
    subprocess.run([*container,'--init','--shm-size','256m','--entrypoint','/usr/bin/python3',image,
                    'tests/jack_isolated_smoke.py'],check=True,timeout=30)
elif args.carla_gfx:
    bundle=args.carla_gfx.resolve()
    if not bundle.is_dir():
        parser.error('--carla-gfx requires the ToneLib GFX VST3 bundle directory.')
    subprocess.run([*container,'--init','--user','0',
                    '--env','FX_KIT_QA_RUST_BINARY='+('/opt/fx-kit/bin/fx-kit-engine' if args.packaged else '/work/target/debug/fx-kit-engine'),
                    '--mount',f'type=bind,src={bundle},dst=/usr/lib/vst3/ToneLib-GFX.vst3,readonly',
                    '--entrypoint','/usr/bin/xvfb-run',image,
                    '-a','-s','-screen 0 1280x1024x24 -nolisten tcp','bash','-c','openbox --sm-disable >/tmp/openbox.log 2>&1 & '
                    'while ! xprop -root _NET_SUPPORTING_WM_CHECK | grep -q "window id"; do sleep .1; done; '
                    'exec python3 -u tests/carla_gfx_smoke.py'],check=True,timeout=60)
elif args.carla:
    subprocess.run([*container,'--init','--entrypoint','/usr/bin/xvfb-run',image,
                    '-a','python3','tests/carla_live_smoke.py'],check=True,timeout=45)
elif args.device_switch:
    sequencer=Path('/dev/snd/seq')
    subprocess.run([*container,'--init','--device',str(sequencer),'--group-add',str(sequencer.stat().st_gid),'--entrypoint','/bin/bash',image,
                    '-c','Xvfb :87 -screen 0 1600x1000x24 -nolisten tcp >/tmp/xvfb.log 2>&1 & '
                         'trap "kill $!" EXIT; export DISPLAY=:87; sleep .5; '
                         'timeout 115 python3 tests/carla_shutdown_audio_smoke.py --all-engines'],check=True)
elif args.post_fx:
    sequencer=Path('/dev/snd/seq')
    subprocess.run([*container,'--init','--device',str(sequencer),'--group-add',str(sequencer.stat().st_gid),
                    '--entrypoint','/bin/bash',image,
                    '-c','Xvfb :87 -screen 0 1600x1000x24 -nolisten tcp >/tmp/xvfb.log 2>&1 & '
                         'trap "kill $!" EXIT; export DISPLAY=:87; sleep .5; '
                         'timeout 75 python3 tests/routing_audio_smoke.py --post-fx '
                         '--library /opt/fx-kit/runtime/output_gain.so'],check=True)
elif args.record_in_place or args.wait_loop or args.rec_play:
    subprocess.run([*container,'--init','--user','0','--device','/dev/snd/seq',
                    '--mount','type=bind,src=/proc/asound,dst=/alsa,readonly',
                    '--env','FX_KIT_ASOUND_ROOT=/alsa','--entrypoint','/bin/bash',image,
                    '-c','Xvfb :87 -screen 0 1600x1000x24 -nolisten tcp >/tmp/xvfb.log 2>&1 & '
                         'trap "kill $!" EXIT; export DISPLAY=:87; sleep .5; '
                         'timeout 55 python3 tests/quad_looper_sync_smoke.py '+('--rec-play' if args.rec_play else '--wait-loop' if args.wait_loop else '--record-in-place')],check=True)
else:
    for script,extra in (('routing_audio_smoke.py',['--library','/opt/fx-kit/runtime/output_gain.so']),('tuner_audio_smoke.py',[])):
        subprocess.run([*container,'--entrypoint','/usr/bin/python3',image,'tests/'+script,*extra],check=True)
    print('Output gain and tuner validated with isolated JACK/IPC.')
