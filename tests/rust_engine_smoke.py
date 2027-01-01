"""Rust-owned runtime integration. Invoked only by the private IPC validator."""
from contextlib import ExitStack
import json
import ctypes as C
import math
import shutil
import socket
from collections import deque
import numpy as np
from urllib.parse import urlsplit
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import urllib.request
import urllib.error


def wait(test, seconds=15, describe=None):
    until = time.monotonic() + seconds
    last = None
    while time.monotonic() < until:
        try:
            last = test()
            if last:
                return last
        except (OSError, ValueError):
            pass
        time.sleep(.025)
    details = ''
    if describe:
        try:
            details = f' · {describe()}'
        except Exception as error:
            details = f' · state unavailable: {error!r}'
    raise AssertionError(f'Runtime condition not reached: {last}{details}')


def close_jack_client(client, seconds=5):
    # A JACK server stalled by a failing run can block jack_client_close forever:
    # do not let the cleanup hide the original error behind a hang.
    closer = threading.Thread(target=client.close, daemon=True)
    closer.start()
    closer.join(seconds)
    if closer.is_alive():
        print('WARNING: JACK probe client did not close; continuing cleanup', flush=True)


def close(process):
    process.terminate()
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def main():
    assert os.environ.get('FX_KIT_QA_PRIVATE_IPC') == '1', 'Use the private IPC validator'
    binary=os.environ.get('FX_KIT_QA_RUST_BINARY','/work/target/debug/fx-kit-engine')
    carla_editor_test = os.environ.get('FX_KIT_QA_CARLA_EDITOR')=='1'
    with tempfile.TemporaryDirectory(prefix='fx-kit-rust-') as tmp, ExitStack() as stack:
        root = Path(tmp)
        def preserve_logs():
            names = ["audio.log","kit/log/looper-rust.log"]
            if carla_editor_test:
                names.extend(f"kit/state/native-rust/carla/{log}" for log in ('engine.log', 'editor.log'))
            for name in names:
                source=root/name
                if source.exists():shutil.copyfile(source,Path("/work/.cache-build")/("sync-"+source.name))
        stack.callback(preserve_logs)
        env = dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=str(root/'config'),
                   XDG_DATA_HOME=str(root/'data'), XDG_RUNTIME_DIR=str(root/'run'))
        log = stack.enter_context((root/'audio.log').open('w+'))
        jack = subprocess.Popen(['jackd', '--no-realtime', '--timeout', '5000', '-d', 'dummy', '-r', '48000', '-p', '256'], env=env,
                                stdout=log, stderr=log)
        stack.callback(close, jack)
        wait(lambda: subprocess.run(['jack_lsp'], env=env, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL).returncode == 0)
        desktop=os.environ.get('FX_KIT_QA_RUST_DESKTOP')=='1'
        if desktop:
            wm=subprocess.Popen(['openbox','--sm-disable'],env=env,stdout=log,stderr=log)
            stack.callback(close,wm)
        if carla_editor_test:
            editor = root/'carla-control'
            editor.write_text("""#!/usr/bin/python3
import os, runpy, sys
from pathlib import Path
sys.path.insert(0, '/usr/share/carla')
sys.argv[1:1] = ['--with-appname=/usr/bin/carla-control', '--with-libprefix=/usr']
import carla_host_control as control
from PyQt5.QtCore import QTimer
class ObservedWindow(control.HostWindowOSC):
    def __init__(self, *args):
        super().__init__(*args)
        self.observer = QTimer(self)
        self.observer.timeout.connect(self.report)
        self.observer.start(100)
    def report(self):
        Path(os.environ['FX_KIT_QA_CARLA_COUNTS'], str(os.getpid())).write_text(str(self.fPluginCount))
control.HostWindowOSC = ObservedWindow
runpy.run_path('/usr/share/carla/carla-control', run_name='__main__')
""")
            editor.chmod(0o755)
            counts = root/'editor-counts'
            counts.mkdir()
            env.update(PATH=f'{root}:/usr/lib/carla:{env["PATH"]}', FX_KIT_QA_CARLA_COUNTS=str(counts))
            fixtures = Path(__file__).resolve().parent
            lv2_root = root/'lv2'
            latency_bundle = lv2_root/'latency.lv2'
            latency_bundle.mkdir(parents=True)
            shutil.copyfile(fixtures/'carla_latency_fixture.ttl', latency_bundle/'manifest.ttl')
            subprocess.run(['cc','-shared','-fPIC',str(fixtures/'carla_latency_fixture.c'),
                            '-o',str(latency_bundle/'latency.so')],check=True)
            os.environ['LV2_PATH'] = env['LV2_PATH'] = str(lv2_root) + ':/usr/lib/lv2'
        # Real tone input and capture exercise the Rust routing/gain path, not only OSC states.
        from jack_graph import JackGraph
        probe=JackGraph('RustProbe')
        stack.callback(close_jack_client, probe)
        lib=probe.lib
        ptr=C.c_void_p
        callback_type=C.CFUNCTYPE(C.c_int,C.c_uint,ptr)
        lib.jack_port_register.argtypes=[ptr,C.c_char_p,C.c_char_p,C.c_ulong,C.c_ulong]
        lib.jack_port_register.restype=ptr
        lib.jack_port_get_buffer.argtypes=[ptr,C.c_uint]
        lib.jack_port_get_buffer.restype=C.POINTER(C.c_float)
        lib.jack_set_process_callback.argtypes=[ptr,callback_type,ptr]
        lib.jack_activate.argtypes=[ptr]
        tone=lib.jack_port_register(probe.client,b'tone',b'32 bit float mono audio',2|4,0)
        capture=lib.jack_port_register(probe.client,b'capture',b'32 bit float mono audio',1|4,0)
        peaks=[]
        matrix_peaks=[]
        lib.jack_port_unregister.argtypes=[ptr,ptr]
        def matrix_port():return lib.jack_port_register(probe.client,b'matrix/in',b'32 bit float mono audio',1,0)
        matrix_capture=[matrix_port()]
        phase_ports=[lib.jack_port_register(probe.client,name,b'32 bit float mono audio',1|4,0) for name in (b'phase/capture_1',b'phase/capture_2')]
        phase_samples=[deque(maxlen=96000),deque(maxlen=96000)]
        phase=[0]
        signal=np.asarray(np.random.default_rng(42).uniform(-.1,.1,48000),dtype=np.float32)
        tuning_signal=np.asarray(.1*np.sin(np.arange(48000)*2*np.pi*440/48000),dtype=np.float32)
        probe_signal=[signal]
        resume_samples=deque(maxlen=96000)
        capture_resume=[False]
        @callback_type
        def process(frames,_):
            generated=lib.jack_port_get_buffer(tone,frames)
            received=lib.jack_port_get_buffer(capture,frames)
            peaks.append(max(abs(received[i]) for i in range(frames)))
            if capture_resume[0]:
                resume_samples.extend(received[i] for i in range(frames))
            matrix_target=matrix_capture[0]
            if matrix_target:
                matrix_received=lib.jack_port_get_buffer(matrix_target,frames)
                matrix_peaks.append(max(abs(matrix_received[i]) for i in range(frames)))
            at=phase[0]%len(signal)
            first=min(frames,len(signal)-at)
            source=probe_signal[0]
            C.memmove(generated,source.ctypes.data+at*4,first*4)
            if first<frames:C.memmove(C.addressof(generated.contents)+first*4,source.ctypes.data,(frames-first)*4)
            for port,samples in zip(phase_ports,phase_samples):
                values=lib.jack_port_get_buffer(port,frames)
                samples.extend(values[i] for i in range(frames))
            phase[0]+=frames
            return 0
        probe.callback=process
        assert lib.jack_set_process_callback(probe.client,process,None)==0
        assert lib.jack_activate(probe.client)==0
        # Only private resource/configuration copies enter the Rust fixture. No hardware MIDI adapter is selected.
        resources=root/'resources'
        (resources/'apps/tlzoom-kit/config').mkdir(parents=True)
        (resources/'apps/tlzoom-kit/data').mkdir()
        (resources/'apps/tlzoom-kit/data/drums').symlink_to('/work/apps/tlzoom-kit/data/drums')
        (resources/'apps.json').symlink_to('/work/apps.json')
        (resources/'runtime').mkdir()
        (resources/'runtime/web').symlink_to('/work/runtime/web')
        (resources/'runtime/locales').symlink_to('/work/runtime/locales')
        subprocess.run(['cc','-shared','-fPIC','/work/runtime/jack_client_name.c','-ldl','-o',str(resources/'runtime/jack-client-name.so')],check=True)
        config=json.loads(Path('/work/apps/tlzoom-kit/config/kit.json').read_text())
        config['effect_control']['default_device']='carla'
        config['desktop_audio']=False
        config['usb_audio']=False
        config['pedal_input']=True
        config['pedal_midi_names']=['FXKit Test Pedal']
        config['pedal_allow_virtual']=True
        from alsa_midi import Sequencer
        pedal=Sequencer('FXKit Test Pedal')
        stack.callback(pedal.close)
        (resources/'apps/tlzoom-kit/config/kit.json').write_text(json.dumps(config))
        subprocess.run(['cc','-shared','-fPIC','/work/runtime/loopback-bind.c','-ldl','-o',str(resources/'runtime/loopback-bind.so')],check=True)
        # Seed an actual native Carla plugin using its vendor API; this Python code is test fixture only.
        import sys
        sys.path.insert(0,'/usr/share/carla')
        from carla_backend import CarlaHostDLL, ENGINE_OPTION_PROCESS_MODE, ENGINE_PROCESS_MODE_CONTINUOUS_RACK, PLUGIN_INTERNAL, PLUGIN_LV2, BINARY_NATIVE
        seed=CarlaHostDLL('/usr/lib/carla/libcarla_standalone2.so',False)
        seed.set_engine_option(ENGINE_OPTION_PROCESS_MODE,ENGINE_PROCESS_MODE_CONTINUOUS_RACK,'')
        assert seed.engine_init('JACK','RustCarlaSeed'),seed.get_last_error()
        exercise = os.environ.get('FX_KIT_QA_PLETTRO') == '1'
        kind, name, label = ((PLUGIN_LV2,'Plettro','urn:fabsguitarspace:plettro') if exercise
                             else (PLUGIN_INTERNAL,'Test Gain','audiogain_s'))
        assert seed.add_plugin(BINARY_NATIVE,kind,None,name,label,0,None,0),seed.get_last_error()
        seed.set_drywet(0,.37)
        project=root/'kit/state/native-rust/carla/session.carxp'
        project.parent.mkdir(parents=True)
        assert seed.save_project(str(project))
        original_project = project.read_bytes()
        if carla_editor_test:
            assert seed.add_plugin(BINARY_NATIVE, PLUGIN_LV2, None, 'FX-Kit Test Tuner',
                                   'http://guitarix.sourceforge.net/plugins/gxtuner#tuner',
                                   0, None, 0), seed.get_last_error()
            ui_project = root/'plugin-gui.carxp'
            assert seed.save_project(str(ui_project))
            assert seed.remove_all_plugins()
            assert seed.add_plugin(BINARY_NATIVE, PLUGIN_LV2, None, 'Latency Test',
                                   'urn:fx-kit:latency-test', 0, None, 0), seed.get_last_error()
            seed.set_drywet(0,.37)
            latency_project = root/'latency.carxp'
            assert seed.save_project(str(latency_project))
        seed.set_engine_about_to_close()
        assert seed.engine_close()
        isolated=os.environ.get('FX_KIT_QA_RUST_ISOLATED')=='1'
        if isolated:
            subprocess.run(['cc','-O2','/work/runtime/jack_isolated_bridge.c','-ljack','-lm','-o',str(resources/'runtime/jack-isolated-bridge')],check=True)
            bridge_dir=root/'bridge'
            public=subprocess.Popen([binary,'--resources',str(resources),'--root',str(root/'kit'),'--runtime',str(root/'run-public'),'--bridge-public',str(bridge_dir)],env=env,stdout=log,stderr=log)
            stack.callback(close,public)
            wait(lambda: (bridge_dir/'ready').is_file(),seconds=20)
            env=dict(env,FX_KIT_ISOLATED_JACK=str(bridge_dir),JACK_DEFAULT_SERVER='fx-kit-test-private')
        engine = subprocess.Popen([binary, '--resources', str(resources), '--root', str(root/'kit'),
                                   '--runtime', str(root/'run'), '--port', '0'], env=env, stdout=log, stderr=log)
        stack.callback(close, engine)
        # A SooperLooper lost before it is ready (e.g. refused by JACK during a
        # startup xrun) must be restarted by the engine with its session.
        lost_looper = None
        deadline = time.monotonic()+20
        while lost_looper is None and time.monotonic() < deadline:
            found = subprocess.run(['pgrep', '-f', 'sooperlooper -j [^ ]*_3 '],
                                   capture_output=True, text=True).stdout.split()
            if found:
                lost_looper = int(found[0])
                os.kill(lost_looper, 9)
            else:
                time.sleep(.005)
        assert lost_looper is not None, 'Loop 3 SooperLooper never started'
        manifest = root/'run/web.json'
        def wait_manifest():
            if engine.poll() is not None:
                log.flush()
                details=(root/'audio.log').read_text()[-6000:]
                if isolated and (bridge_dir/'jack.log').is_file():details+='\n'+(bridge_dir/'jack.log').read_text()[-3000:]
                raise AssertionError(details)
            return manifest.exists()
        wait(wait_manifest)
        session = json.loads(manifest.read_text())

        def request(path, payload=None, auth=True):
            headers = {'Authorization': 'Bearer '+session['token']} if auth else {}
            data = None
            if payload is not None:
                data = json.dumps(payload).encode()
                headers['Content-Type'] = 'application/json'
            with urllib.request.urlopen(urllib.request.Request(session['origin']+path, data, headers), timeout=30) as reply:
                return json.load(reply)

        def state():
            if engine.poll() is not None:
                log.flush()
                raise AssertionError((root/'audio.log').read_text()[-8000:])
            value = request('/api/state')
            assert value['engine']['phase'] != 'error', (value['engine'], (root/'kit/log/looper-rust.log').read_text()[-5000:])
            return value

        def transport():
            current = state()
            return dict(drums={k: current['drums'].get(k) for k in ('activity', 'settings')},
                        loops=[(l['state'], l['transport_busy']) for l in current['loops']],
                        status=current.get('status'))

        def command(kind, **kwargs):
            try:
                assert request('/api/command', dict(kind=kind, **kwargs))['ok']
            except urllib.error.HTTPError as error:
                # The reason of a refusal, readable again by the caller.
                print('REFUSED', kind, error.code, error.read().decode(errors='replace'), flush=True)
                raise

        def check_new_master():
            command('drum-settings', settings=dict(quantized=False, stop_fade_seconds=0))
            for number in range(1, len(state()['loops']) + 1):
                command('loop', loop=number, action='clear')
            wait(lambda: all(item['state']==0 and not item['transport_busy'] for item in state()['loops']))
            for number in range(1, len(state()['loops']) + 1):
                command('loop', loop=number, action='record_play')
                wait(lambda: state()['loops'][number-1]['state']==2)
                time.sleep(.15)
                command('loop', loop=number, action='record_play')
                wait(lambda: state()['loops'][number-1]['state']==4)
            command('loop', loop=1, action='pause')
            wait(lambda: state()['loops'][0]['state']==14 and not state()['loops'][0]['transport_busy'])
            name='Master prima di Nuovo'
            command('scene', action='save', name=name)
            before=state()
            lengths=[item['loop_seconds'] for item in before['loops']]
            assert all(length>0 for length in lengths)
            try:
                command('scene', action='new')
            except urllib.error.HTTPError as error:
                assert error.code==409
            else:
                raise AssertionError('Master New accepted without confirmation')
            assert [item['loop_seconds'] for item in state()['loops']]==lengths
            command('scene', action='new', confirmed=True)
            after=state()
            assert all(item['state']==0 and item['loop_seconds']==0 and not item['transport_busy'] for item in after['loops'])
            assert after['scenes']==before['scenes']
            assert after['drums']['settings']==before['drums']['settings']
            command('scene', action='load', name=name)
            assert [item['loop_seconds'] for item in state()['loops']]==lengths
            assert not list((root/'kit/state/performances/.recovery').glob('pre-load-*'))
            print('PASS: Master New requires confirmation, clears all active tracks and preserves saved loops', flush=True)
            command('scene', action='delete', name=name, confirmed=True)
            notice = f'Scena eliminata · {name}'
            assert state()['status'] == notice
            wait(lambda: state()['status'] != notice, seconds=6)
            assert all(item['name'] != name for item in state()['scenes'])
            print('PASS: scene deletion is confirmed and the notice expires', flush=True)

        wait(lambda: state()['ready'], seconds=30)
        restarted = subprocess.run(['pgrep', '-f', 'sooperlooper -j [^ ]*_3 '],
                                   capture_output=True, text=True).stdout.split()
        assert restarted and int(restarted[0]) != lost_looper and len(state()['loops']) == 6
        print('PASS: a looper lost before it is ready restarts automatically', flush=True)
        wait(lambda: state()['effects']['state']['connected'],seconds=20)
        assert len(state()['effects']['state']['effects'])==1
        if exercise:
            command('context', context='editor')
            wait(lambda: state()['connections']['chocolate_connected'])
            target=pedal.application_input(engine.pid,'FX-Kit control')
            def tap(duration=.04):
                pedal.send_control(target,82,127,subscribe=False)
                time.sleep(duration)
                pedal.send_control(target,82,0,subscribe=False)
            def effect():
                return state()['effects']['state']['effects'][0]
            def running():
                command('effect',command={'op':'parameters','slot':0,'patch':1})
                wait(lambda: not state()['effects']['busy'])
                params=state()['effects']['state']['parameter_editor']['parameters']
                return next(p['value'] for p in params if p['symbol']=='run')
            def show_editor():
                command('effect',command=dict(op='plugin-editor',slot=0,patch=1,effect_id=effect()['id']))
                wait(lambda: not state()['effects']['busy'])
            def find_window(title):
                listing=subprocess.check_output(['wmctrl','-lp'],env=env,text=True)
                return next((row.split()[0] for row in listing.splitlines() if row.endswith(title)),None)
            def focused(xid):
                active=subprocess.check_output(['xprop','-root','_NET_ACTIVE_WINDOW'],env=env,text=True)
                return active.split()[-1]==hex(int(xid,16))
            show_editor()
            xid=wait(lambda:find_window('Plettro (GUI)'))
            wait(lambda:focused(xid))
            time.sleep(.3)
            other=subprocess.Popen(['xmessage','-title','Cover','FX-Kit'],env=env,stdout=log,stderr=log)
            stack.callback(close,other)
            cover=wait(lambda:find_window('Cover'))
            wait(lambda:focused(cover))
            show_editor()
            wait(lambda:focused(xid))
            subprocess.run(['wmctrl','-ic',xid],env=env,check=True)
            wait(lambda:not find_window('Plettro (GUI)'))
            time.sleep(.3)
            show_editor()
            wait(lambda:find_window('Plettro (GUI)'))
            print('PASS: Plettro opens, returns to foreground and reopens after closing',flush=True)
            assert 'Esercizio' in effect()['switches'], effect()
            assert running()==0
            tap()
            time.sleep(.08)
            tap()
            time.sleep(.45)
            assert effect()['enabled'] and running()==1, state()['effects']
            command('chocolate',context='editor',letter='C',held=False,double=True)
            wait(lambda: not state()['effects']['busy'])
            assert running()==0
            tap()
            wait(lambda: effect()['bypassed'])
            tap(.92)
            wait(lambda: not effect()['active'])
            print('PASS: MIDI double C, virtual double, bypass and active with Plettro',flush=True)
            return
        if carla_editor_test:
            command('context', context=1)
            assert state()['status']=='Contesto Chocolate · Loop 1'
            profiles = {device['id']: device for device in request('/api/catalog')['devices']}
            assert not profiles['carla']['patch_selector'] and 'gfx' not in profiles
            assert profiles['guitarix']['patch_selector']
            command('effect',  command={'op':'patch-select','number':1})
            wait(lambda: state()['effects']['error']=='Selezione patch non disponibile')
            command('context', context='editor')
            revision = state()['effects']['revision']
            command('chocolate', context='editor', letter='A', held=True)
            wait(lambda: (fx:=state()['effects'])['revision']>revision and
                 fx['error']=='Selezione patch non disponibile')
            def editor_window():
                lines = subprocess.check_output(['wmctrl','-lp'], env=env, text=True).splitlines()
                return next((line.split() for line in lines if 'Carla' in line), None)
            for _ in range(3):
                command('native-editor')
                window = wait(editor_window)
                count = counts/window[2]
                wait(lambda: count.read_text()=='1')
                assert len(state()['effects']['state']['effects']) == 1
                subprocess.run(['wmctrl','-ic',window[0]], env=env, check=True)
                wait(lambda: not editor_window())
                executable = Path('/proc')/window[2]/'cmdline'
                wait(lambda: not executable.exists() or not executable.read_bytes())
            print('PASS: Carla registered the editor and sent the rack on three consecutive openings', flush=True)

            def upload(project_bytes):
                headers = {'Authorization': 'Bearer '+session['token'],
                           'Content-Type': 'application/octet-stream'}
                req = urllib.request.Request(session['origin']+'/api/carla/project/pre',
                                             project_bytes, headers)
                with urllib.request.urlopen(req,timeout=40) as response:
                    return json.load(response)
            def export(authorized=True):
                headers = {'Authorization': 'Bearer '+session['token']} if authorized else {}
                req = urllib.request.Request(session['origin']+'/api/carla/project/pre', headers=headers)
                with urllib.request.urlopen(req,timeout=40) as response:
                    assert response.headers['Content-Type']=='application/octet-stream'
                    assert response.headers['Content-Disposition']=='attachment; filename="carla-pre.carxp"'
                    assert response.headers['Cache-Control']=='no-store'
                    return response.read()
            try:
                export(authorized=False)
            except urllib.error.HTTPError as error:
                assert error.code==403, error.read()
            else:
                raise AssertionError('Anonymous Carla project export accepted')
            imported = original_project.replace(b'Test Gain', b'Imported Gain')
            assert upload(imported)['ok']
            wait(lambda: not state()['effects']['busy'] and
                 state()['effects']['state']['effects'][0]['name']=='Imported Gain')
            assert b'Imported Gain' in project.read_bytes()
            for invalid in (b'<CARLA-PROJECT><Plugin>', imported.replace(b'audiogain_s', b'fxkit_missing_plugin')):
                try:
                    upload(invalid)
                except urllib.error.HTTPError as error:
                    reason = error.read().decode()
                    assert error.code == 409, reason
                    assert b'missing' not in invalid or 'Imported Gain' in reason, reason
                else:
                    raise AssertionError('Invalid Carla project accepted')
                wait(lambda: not state()['effects']['busy'])
                assert state()['effects']['state']['effects'][0]['name']=='Imported Gain'
                assert b'Imported Gain' in project.read_bytes()
            pre_export = export()
            assert b'Imported Gain' in pre_export and b'<DryWet>0.37' in pre_export
            wait(lambda: not state()['effects']['busy'])
            assert upload(pre_export)['ok']
            wait(lambda: state()['effects']['state']['effects'][0]['name']=='Imported Gain')
            print('PASS: authenticated Carla project download, with round trip', flush=True)

            def windows():
                lines = subprocess.check_output(['wmctrl','-lp'], env=env, text=True).splitlines()
                return {line.split()[0]: line for line in lines}

            # The tuner under an old URI is found again by its name.
            moved = ui_project.read_bytes().replace(b'plugins/gxtuner#tuner</URI>', b'plugins/old#tuner</URI>')
            moved = moved.replace(b'FX-Kit Test Tuner', b'GxTuner')
            assert moved.count(b'old#tuner') == 1
            assert upload(moved)['ok']
            wait(lambda: [e['name'] for e in state()['effects']['state']['effects']][1:] == ['GxTuner'])
            assert b'plugins/gxtuner#tuner</URI>' in project.read_bytes()
            print('PASS: a plug-in that changed its URI is found again', flush=True)
            assert upload(ui_project.read_bytes())['ok']
            owner = lambda: state()['effects']
            rack = wait(lambda: not (value:=owner())['busy'] and len(value['state']['effects']) == 2 and value)
            simple, custom = rack['state']['effects']
            assert not simple['has_native_ui'] and custom['has_native_ui']
            args = dict(device='carla', patch=1, slot=custom['slot'], effect_id=custom['id'])
            command('effect', command=dict(args, op='parameters'))
            wait(lambda: (editor:=owner()['state'].get('parameter_editor')) and editor['has_native_ui'])
            before = windows()
            command('effect', command=dict(args, op='plugin-editor', effect_id='stale id'))
            wait(lambda: owner()['error']=='Plugin cambiato')
            assert windows().keys() == before.keys()
            command('effect', command=dict(args, op='plugin-editor'))
            opened = wait(lambda: next(iter(windows().keys() - before.keys()), None))
            assert 'Tuner' in windows()[opened], windows()[opened]
            subprocess.run(['wmctrl','-ic',opened], env=env, check=True)
            wait(lambda: opened not in windows())
            print('PASS: native LV2 GUI opens for the requested plugin; stale plugin ID rejected', flush=True)

            assert upload(latency_project.read_bytes())['ok']
            effect = wait(lambda: next((e for e in state()['effects']['state']['effects']
                                       if e['name']=='Latency Test'), None))
            args = dict(device='carla', patch=1, slot=effect['slot'], effect_id=effect['id'])
            command('effect',  command=dict(args, op='parameters'))
            editor = wait(lambda: state()['effects']['state'].get('parameter_editor'))
            delay = next(p['id'] for p in editor['parameters'] if p['symbol']=='delay')
            revision = state()['effects']['revision']
            command('effect',  command=dict(args, op='set-parameters', values={delay:64}))
            wait(lambda: (fx:=state()['effects'])['revision']>revision and not fx['busy'])
            # Keep JACK processing while Carla's idle loop picks up the new latency.
            later = phase[0] + 96000
            wait(lambda: phase[0]>=later)
            fx = state()['effects']
            assert fx['state']['connected'] and not fx['error'], fx
            command('effect',  command=dict(args, op='parameters'))
            editor = wait(lambda: (fx:=state()['effects'])['state']['connected'] and
                          not fx['busy'] and not fx['error'] and fx['state'].get('parameter_editor'))
            assert next(p['value'] for p in editor['parameters'] if p['symbol']=='delay')==64
            print('PASS: bypass mix survives latency changing from zero to 64 samples', flush=True)
            command('shutdown')
            assert engine.wait(timeout=10)==0
            print('PASS: Carla project import, persisted changes, rejected files and rollback', flush=True)
            return
        command('drum-settings', settings=dict(quantized=False, intro=0, stop_fade_seconds=0, bars=1, tempo=120))
        if not isolated:
            probe_signal[0]=np.zeros_like(signal)
            command('tuner', client='qa', enabled=True)
            time.sleep(.4)
            assert state()['tuner'] == {'pitch': None}
            probe_signal[0]=tuning_signal
            command('routing',ports=['RustProbe:tone'],role='input',enabled=True)
            # The first estimate may still include the tone onset: wait for the settled A4.
            seen=[]
            def settled_a4():
                pitch=state()['tuner']['pitch']
                seen.append(pitch)
                return pitch and (pitch['note'],pitch['octave'])==('A',4) and abs(pitch['frequency']-440)<.5
            try:
                wait(settled_a4)
            except AssertionError:
                raise AssertionError(('Tuner never settled on A4', seen[-5:]))
            command('tuner', client='qa', enabled=False)
            wait(lambda: state()['tuner']=={'pitch': None})
            # A constant recorded level makes the playback ramp measurable sample by sample.
            command('monitor', enabled=False)
            probe_signal[0]=np.full_like(signal,.1)
            time.sleep(.1)
            command('loop',loop=4,action='record_play')
            wait(lambda: state()['loops'][3]['state']==2)
            time.sleep(.35)
            command('loop',loop=4,action='record_play')
            wait(lambda: state()['loops'][3]['state']==4)
            command('loop',loop=4,action='pause')
            wait(lambda: state()['loops'][3]['state']==14 and not state()['loops'][3]['transport_busy'])
            capture_resume[0]=True
            time.sleep(.06)
            command('loop',loop=4,action='pause')
            wait(lambda: state()['loops'][3]['state']==4)
            time.sleep(.08)
            capture_resume[0]=False
            audio=np.abs(np.asarray(tuple(resume_samples)))
            plateau=np.median(audio[-2048:])
            assert plateau>.02,plateau
            onset=np.flatnonzero(audio>plateau*.05)[0]
            full=np.flatnonzero(audio>plateau*.95)[0]
            print(f'Loop resume ramp: {full-onset} frames at 48 kHz',flush=True)
            assert 240<=full-onset<=480,(full-onset,plateau)
            stereo = ['RustProbe:phase/capture_1', 'RustProbe:phase/capture_2']
            command('routing', ports=stereo, role='output', enabled=True)
            def stereo_pan_matches(expected):
                if min(map(len, phase_samples)) < 1024:
                    return False
                levels = [max(map(abs, list(samples)[-1024:])) for samples in phase_samples]
                return all(level > .02 if audible else level < .001
                           for level, audible in zip(levels, expected))
            for pan, expected in ((-100, (True, False)), (100, (False, True)), (0, (True, True))):
                command('loop-pan', loop=4, pan=pan)
                wait(lambda: state()['loops'][3]['pan']==pan)
                wait(lambda: stereo_pan_matches(expected), seconds=4)
            command('routing', ports=stereo, role='output', enabled=False)
            print('PASS: loop pan left, right and centre measured on stereo JACK output', flush=True)
            if os.environ.get('FX_KIT_QA_PAN_ONLY')=='1':
                command('shutdown')
                assert engine.wait(timeout=10)==0
                return
            command('loop',loop=4,action='clear')
            wait(lambda: state()['loops'][3]['state']==0 and not state()['loops'][3]['transport_busy'])
            probe_signal[0]=signal
            command('monitor', enabled=True)
        if desktop:
            command('native-editor')
            wait(lambda: not state()['effects']['busy'])
            assert state()['effects']['error'] is None,state()['effects']['error']
            try:
                wait(lambda: 'Carla' in subprocess.run(['wmctrl','-lp'],env=env,capture_output=True,text=True).stdout,seconds=15)
            except AssertionError:
                print((root/'kit/state/native-rust/carla/editor.log').read_text()[-6000:])
                raise
        command('effect',command={'op':'parameters','slot':0,'patch':1})
        wait(lambda: not state()['effects']['busy'] and 'parameter_editor' in state()['effects']['state'])
        definition=state()['effects']['state']['parameter_editor']
        parameter=next(p for p in definition['parameters'] if not p['readonly'] and p['max']>p['min'] and not p.get('options'))
        value=parameter['min']+(parameter['max']-parameter['min'])*.33
        if parameter['step']:
            value=parameter['min']+round((value-parameter['min'])/parameter['step'])*parameter['step']
        command('effect',command={'op':'set-parameters','slot':0,'patch':1,'values':{parameter['id']:value}})
        wait(lambda: not state()['effects']['busy'])
        actual=next(p['value'] for p in state()['effects']['state']['parameter_editor']['parameters'] if p['id']==parameter['id'])
        assert abs(actual-value)<.02
        command('effect',command={'op':'set-parameters','slot':0,'patch':1,'values':{parameter['id']:parameter['value']}})
        wait(lambda: not state()['effects']['busy'])
        command('effect',command={'op':'toggle','slot':0,'patch':1})
        wait(lambda: not state()['effects']['busy'] and not state()['effects']['state']['effects'][0]['enabled'])
        command('effect',command={'op':'toggle','slot':0,'patch':1})
        wait(lambda: not state()['effects']['busy'] and state()['effects']['state']['effects'][0]['enabled'])
        # C on the pedal: bypass, and On/Off when held.
        context = state()['selected']
        command('context', context='editor')
        def shown():
            effects = state()['effects']
            effect = effects['state']['effects'][0]
            return not effects['busy'] and (effect['active'], effect['bypassed'])
        assert shown()==(True, False), state()['effects']
        for held, expected, notice in ((False, (True, True), 'Effetto · Bypass'), (True, (False, True), 'Effetto · On/Off'),
                                       (True, (True, True), 'Effetto · On/Off'), (False, (True, False), 'Effetto · Bypass')):
            command('chocolate', context='editor', letter='C', held=held)
            assert state()['status']==notice, state()['status']
            wait(lambda: shown()==expected)
        command('context', context=context)
        print('PASS: C is bypass and, held, On/Off for a Carla plug-in', flush=True)
        # Phone access: closed until asked, its own token, stage commands only.
        assert request('/api/stage') == {'enabled': False}
        assert request('/api/stage/on', {})['enabled']
        stage_token = (root/'config/fx-kit/stage-token').read_text().strip()
        def stage(path, payload=None, token=stage_token, host='127.0.0.1:17891'):
            headers = {'Authorization': 'Bearer '+token, 'Content-Type': 'application/json', 'Host': host}
            data = None if payload is None else json.dumps(payload).encode()
            try:
                with urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:17891'+path, data, headers), timeout=10) as reply:
                    return reply.status
            except urllib.error.HTTPError as error:
                return error.code
        assert stage_token != session['token']
        served = {path: stage(path) for path in ('/', '/app.js', '/locale.js', '/api/state', '/api/catalog')}
        assert set(served.values()) == {200}, served
        assert stage('/api/state', token=session['token']) == 403
        assert stage('/api/state', host='example.com:17891') == 403
        assert [stage(path) for path in ('/api/routing', '/api/stage', '/api/loop/audio/1')] == [403]*3
        assert stage('/api/stage/off', {}) == 403
        assert stage('/api/command', {'kind': 'context', 'context': 2}) == 200
        assert state()['selected'] == 2
        assert stage('/api/command', {'kind': 'context', 'context': 1}) == 200
        assert stage('/api/command', {'kind': 'shutdown'}) >= 400
        assert stage('/api/command', {'kind': 'engine-stop'}) >= 400
        assert state()['engine']['phase'] == 'running'
        assert request('/api/stage/off', {}) == {'enabled': False}
        try:
            stage('/api/state')
            raise AssertionError('Phone access still open')
        except urllib.error.URLError:
            pass
        print('PHONE_ACCESS_OK', flush=True)
        try:
            request('/api/state', auth=False)
        except urllib.error.HTTPError as error:
            assert error.code == 403
        else:
            raise AssertionError('Anonymous API accepted')
        if os.environ.get('FX_KIT_QA_SYNC_ONLY')!='1':
            command('device',device='carla')
            wait(lambda: state()['effects']['device']=='carla' and state()['effects']['state']['connected'])
            command('device',device='guitarix')
            wait(lambda: state()['effects']['device']=='guitarix' and state()['effects']['state']['connected'],seconds=25)
            if desktop:
                editor_home=root/'kit/state/native-rust/guitarix'
                assert not (editor_home/'.config').exists()
                command('native-editor')
                wait(lambda: '127.0.0.1:19873' in subprocess.run(['wmctrl','-lp'],env=env,capture_output=True,text=True).stdout,seconds=15)
                assert (editor_home/'.config/guitarix').is_dir()
            guitarix=state()['effects']['state']
            # A new rack is empty: only the amplifier, which stays when it is off.
            assert [e['id'] for e in guitarix['effects']]==['ampstack'],[e['id'] for e in guitarix['effects']]
            effect=guitarix['effects'][0]
            command('effect',command={'op':'toggle','slot':effect['slot'],'effect_id':effect['id']})
            wait(lambda: not state()['effects']['busy'] and next(e for e in state()['effects']['state']['effects'] if e['id']==effect['id'])['enabled']!=effect['enabled'])
            command('device',device='carla')
            wait(lambda: state()['effects']['device']=='carla' and state()['effects']['state']['connected'])
        catalog = request('/api/catalog')
        assert catalog['patterns']['waltz-pocket']['genreLabel'] == 'Jazz waltz · 3/4'
        assert catalog['instances'] == 6 and len(catalog['patterns']) == 510
        wait(lambda: state()['connections']['chocolate_connected'])
        target=pedal.application_input(engine.pid,'FX-Kit control')
        def press(cc,seconds=.04):
            pedal.send_control(target,cc,127,subscribe=False)
            time.sleep(seconds)
            pedal.send_control(target,cc,0,subscribe=False)
        command('context',context=3)
        # A long is Clear: harmless on the empty loop.
        press(80,1.)
        time.sleep(.3)
        assert state()['loops'][2]['state']==0
        press(80)
        wait(lambda: state()['loops'][2]['state']==2)
        time.sleep(.2)
        press(80)
        wait(lambda: state()['loops'][2]['state']==4)
        # A partial authenticated HTTP upload must leave state refreshes and physical MIDI responsive.
        address=urlsplit(session['origin'])
        slow=socket.create_connection((address.hostname,address.port),timeout=2)
        slow.sendall(('POST /api/command HTTP/1.1\r\nHost: '+address.netloc+'\r\nAuthorization: Bearer '+session['token']+'\r\nContent-Type: application/json\r\nContent-Length: 100\r\n\r\n{').encode())
        started=time.monotonic()
        press(83)
        wait(lambda: state()['selected']==4,seconds=2)
        assert time.monotonic()-started<2
        slow.close()
        # The interface highlights the switch while it is down, short then long.
        lit=lambda: state()['connections']['pedal_pressed']
        wait(lambda: not lit())
        pedal.send_control(target,83,127,subscribe=False)
        wait(lambda: lit()==[{'letter':'D','held':False}],seconds=.7)
        wait(lambda: lit()==[{'letter':'D','held':True}],seconds=2)
        pedal.send_control(target,83,0,subscribe=False)
        wait(lambda: not lit(),seconds=2)
        wait(lambda: state()['selected']==3)
        command('loop', loop=1, action='record_play')
        wait(lambda: state()['loops'][0]['state'] == 2)
        time.sleep(.35)
        command('loop', loop=1, action='record_play')
        wait(lambda: state()['loops'][0]['state'] == 4)
        command('monitor', enabled=False)
        wait(lambda: any(peak > .03 for peak in peaks[-10:]))
        command('output-volume',ports=['RustProbe:capture'],db=-60)
        peaks.clear()
        wait(lambda: len(peaks)>=10 and max(peaks[-10:])<1e-5)
        command('output-volume',ports=['RustProbe:capture'],db=0)
        peaks.clear()
        wait(lambda: any(peak>.03 for peak in peaks[-10:]))
        command('routing',ports=['RustProbe:capture'],role='output',enabled=False)
        peaks.clear()
        wait(lambda: len(peaks)>=10 and max(peaks[-10:])<1e-5)
        assert not any(e['selected'] for e in request('/api/routing')['endpoints'] if e['role']=='output')
        command('routing',ports=['RustProbe:capture'],role='output',enabled=True)
        peaks.clear()
        wait(lambda: any(peak>.03 for peak in peaks[-10:]))
        length = state()['loops'][0]['loop_seconds']
        assert length > .1
        command('loop-volume', loop=1, db=-12.3456)
        command('loop-pan', loop=1, pan=-50)
        wait(lambda: abs(state()['loops'][0]['volume_db']+12.3456) < .001)
        wait(lambda: abs(state()['loops'][0]['pan']+50) < .001)
        command('loop', loop=1, action='overdub')
        wait(lambda: state()['loops'][0]['state'] == 5)
        time.sleep(.15)
        command('loop', loop=1, action='undo')
        wait(lambda: state()['loops'][0]['state'] == 4)
        command('effect',command={'op':'set-parameters','slot':0,'patch':1,'values':{'not-a-parameter':1}})
        wait(lambda: not state()['effects']['busy'] and state()['effects']['error'])
        wait(lambda: state()['loops'][0]['state']==4)
        command('effect',command={'op':'parameters','slot':0,'patch':1})
        wait(lambda: not state()['effects']['busy'] and state()['effects']['error'] is None)
        command('master', action='stop')
        wait(lambda: all(item['state'] in (0, 14) and not item['transport_busy'] for item in state()['loops']))
        command('scene', action='save', name='Rust audio QA')
        assert state()['scenes'][0]['name'] == 'Rust audio QA'
        headers={'Authorization':'Bearer '+session['token'],'Content-Type':'application/json'}
        with urllib.request.urlopen(urllib.request.Request(session['origin']+'/api/scene/export',json.dumps({'name':'Rust audio QA'}).encode(),headers),timeout=30) as reply:
            archive=reply.read()
        assert archive.startswith(b'PK')
        headers['Content-Type']='application/octet-stream'
        with urllib.request.urlopen(urllib.request.Request(session['origin']+'/api/scene/import',archive,headers),timeout=30) as reply:
            assert json.load(reply)['ok']
        assert len(state()['scenes'])==2
        saved=root/'kit/state/performances'/state()['scenes'][0]['scene']
        shutil.copyfile(saved/'loop-1.slsess',saved/'loop-2.slsess')
        command('loop', loop=1, action='clear')
        wait(lambda: state()['loops'][0]['state'] == 0)
        command('effect',command={'op':'toggle','slot':0,'patch':1})
        wait(lambda: not state()['effects']['busy'] and not state()['effects']['state']['effects'][0]['enabled'])
        command('scene', action='load', name='Rust audio QA')
        wait(lambda: state()['effects']['state']['effects'][0]['enabled'])
        wait(lambda: abs(state()['loops'][0]['loop_seconds']-length) < .03)
        wait(lambda: abs(state()['loops'][0]['pan']+50) < .01)
        wait(lambda: abs(state()['loops'][1]['loop_seconds']-length)<.03)
        legacy = saved/'scene.json'
        original_scene = legacy.read_bytes()
        legacy_scene = json.loads(original_scene)
        legacy_scene['effects'] = {'kind': 'parameters', 'patch': 13, 'effects': []}
        legacy_scene['drums']['intro'] = 1
        legacy.write_text(json.dumps(legacy_scene))
        try:
            command('loop', loop=1, action='clear')
            wait(lambda: state()['loops'][0]['state'] == 0)
            command('effect',  command={'op':'toggle','slot':0,'patch':1})
            wait(lambda: not state()['effects']['busy'] and not state()['effects']['state']['effects'][0]['enabled'])
            command('scene', action='load', name='Rust audio QA')
            restored = state()
            assert abs(restored['loops'][0]['loop_seconds'] - length) < .03
            assert restored['drums']['settings']['intro'] == 1
            assert not restored['effects']['state']['effects'][0]['enabled']
            assert 'Effetti incompatibili' in restored['status']
        finally:
            legacy.write_bytes(original_scene)
        command('scene', action='load', name='Rust audio QA')
        wait(lambda: state()['effects']['state']['effects'][0]['enabled'])
        command('loop',loop=3,action='clear')
        wait(lambda: state()['loops'][2]['state']==0 and not state()['loops'][2]['transport_busy'])
        command('loop-pan',loop=1,pan=-100)
        command('loop-pan',loop=2,pan=100)
        command('loop-volume',loop=1,db=0)
        command('loop-volume',loop=2,db=0)
        wait(lambda: state()['loops'][0]['pan']==-100 and state()['loops'][1]['pan']==100)
        command('bypass',client='TLZoom_Drums',enabled=True)
        command('routing',ports=['RustProbe:phase/capture_1','RustProbe:phase/capture_2'],role='output',enabled=True)
        def loops_reach_the_site():
            """A site on this computer asks for the loops, apart and then in a single file."""
            from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
            import io,wave
            orders,received,told=[],{},{}
            class Site(BaseHTTPRequestHandler):
                def log_message(self,*_):pass
                def do_POST(self):
                    body=self.rfile.read(int(self.headers.get('Content-Length') or 0))
                    action,_,query=self.path.removeprefix('/fx-kit/device/').partition('?')
                    reply={}
                    if action=='pair':reply={'token':'qa'}
                    elif action=='listen':
                        after=json.loads(body)['after']
                        if after:time.sleep(.05)
                        number=max(after,1)
                        fresh=orders[number-1:] if after else []
                        reply={'after':number+len(fresh),'commands':fresh}
                    elif action=='state':told.update(json.loads(body))
                    elif action=='loop':received[query.partition('&lowered=')[0]]=body
                    data=json.dumps(reply).encode()
                    self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
            site=ThreadingHTTPServer(('127.0.0.1',0),Site)
            threading.Thread(target=site.serve_forever,daemon=True).start()
            before=[(l['state'],l['loop_seconds']) for l in state()['loops']]
            command('link',command=dict(op='pair',code='ABCD-EFGH',site=f'http://127.0.0.1:{site.server_port}'))
            wait(lambda: state()['link']['online'] and told.get('loops'))
            drums=state()['drums']['settings']
            assert told['ready'] and told['tempo']==drums['tempo'] and told['drums']['pattern']==drums['pattern'],told
            assert [(l['number'],l['pan'],l['busy']) for l in told['loops']]==[(1,-100,False),(2,100,False)],told
            orders.append(dict(op='send',**{'import':1},loops=[1,2],merged=False))
            wait(lambda: len(received)==2)
            orders.append(dict(op='send',**{'import':2},loops=[1],merged=False))
            orders.append(dict(op='send',**{'import':3},loops=[1,2],merged=True))
            wait(lambda: 'import=3&loop=0' in received)
            def audio(name):
                with wave.open(io.BytesIO(received[name])) as file:
                    assert (file.getframerate(),file.getnchannels(),file.getsampwidth())==(48000,2,2)
                    return np.frombuffer(file.readframes(file.getnframes()),'<i2').reshape(-1,2)/32768
            first,second,merged=(audio(name) for name in ('import=1&loop=1','import=1&loop=2','import=3&loop=0'))
            for sound,(_,seconds) in zip((first,second),before):
                assert abs(len(sound)-seconds*48000)<=2 and sound.std()>.001,(len(sound),seconds)
            # The same volumes, on the two sides as the loops play here.
            for side,sound in enumerate((first,second)):
                level=10**((state()['loops'][side]['volume_db'] or 0)/20)
                wanted=sound.sum(axis=1)*level
                got=merged[:len(wanted),side]
                scale=np.dot(got,wanted)/np.dot(wanted,wanted)
                assert .3<scale<=1.001 and np.abs(got-wanted*scale).max()<2e-3,(side,scale)
            assert [(l['state'],l['loop_seconds']) for l in state()['loops']]==before
            command('link',command=dict(op='unlink'))
            wait(lambda: not state()['link']['linked']);site.shutdown()
            assert not list((root/'kit/state/loop-audio').iterdir())
            print('PASS: loops sent to the DAW apart and merged, still untouched here',flush=True)
        def aligned(expected=True):
            count=round(state()['loops'][0]['loop_seconds']*48000)
            for samples in phase_samples:samples.clear()
            wait(lambda: min(map(len,phase_samples))>=count+512,seconds=8)
            a,b=(np.asarray(list(samples)[-count:]) for samples in phase_samples)
            assert min(np.std(a),np.std(b))>.001,('Silent phase capture',np.std(a),np.std(b))
            correlation=np.fft.irfft(np.fft.rfft(a)*np.conj(np.fft.rfft(b)),n=count)
            lag=int(np.argmax(correlation));lag=min(lag,count-lag)
            print('Master audio phase lag:',lag,'frames',flush=True)
            assert (lag<=256) if expected else (lag>256),(lag,count,expected)
        for cycle in range(3):
            command('drum-settings',settings=dict(intro=cycle))
            command('loop',loop=2,action='record_play')
            wait(lambda: state()['loops'][1]['state']==4)
            time.sleep(.13)
            command('loop',loop=2,action='pause')
            wait(lambda: state()['loops'][1]['state']==14 and not state()['loops'][1]['transport_busy'])
            command('master',action='start')
            if cycle:
                wait(lambda: state()['drums']['activity']=='playing',seconds=35,describe=transport)
                assert all(l['state']==14 for l in state()['loops'][:2])
            wait(lambda: all(l['state']==4 for l in state()['loops'][:2]),seconds=35,describe=transport)
            aligned()
            command('master',action='pause')
            wait(lambda: all(l['state']==14 for l in state()['loops'][:2]))
            command('master',action='pause')
            wait(lambda: all(l['state']==4 for l in state()['loops'][:2]))
            aligned()
            # Loop Pause On/Off resumes from the same point, without waiting for Sync.
            command('loop',loop=2,action='pause_toggle')
            wait(lambda: state()['loops'][1]['state']==14 and not state()['loops'][1]['transport_busy'])
            held=state()['loops'][1]
            command('loop',loop=2,action='pause_toggle')
            wait(lambda: state()['loops'][1]['state']==4,seconds=2)
            moved=(state()['loops'][1]['loop_pos']-held['loop_pos'])%held['loop_seconds']
            assert moved<.5,(held,state()['loops'][1])
            # Play while the Master is paused restarts from the bar, aligned.
            command('master',action='pause')
            wait(lambda: all(l['state']==14 for l in state()['loops'][:2]))
            command('master',action='start')
            wait(lambda: all(l['state']==4 for l in state()['loops'][:2]),seconds=35,describe=transport)
            aligned()
            command('master',action='stop')
            wait(lambda: all(l['state'] in (0,14) and not l['transport_busy'] for l in state()['loops']))
        # Restarting Sync drums must also align peers that were already playing at different phases.
        command('drum-settings',settings=dict(quantized=False,intro=0))
        command('loop',loop=1,action='restart')
        wait(lambda: state()['loops'][0]['state']==4)
        time.sleep(.13)
        command('loop',loop=2,action='restart')
        wait(lambda: state()['loops'][1]['state']==4)
        aligned(False)
        command('drum-settings',settings=dict(quantized=True))
        command('drums',action='start')
        wait(lambda: all(l['state']==4 for l in state()['loops'][:2]) and state()['drums']['activity']=='playing',seconds=35,describe=transport)
        aligned()
        command('master',action='stop')
        wait(lambda: all(l['state'] in (0,14) and not l['transport_busy'] for l in state()['loops']))
        command('bypass',client='TLZoom_Drums',enabled=False)
        loops_reach_the_site()
        command('loop',loop=2,action='clear')
        wait(lambda: state()['loops'][1]['state']==0)
        command('drums', action='start')
        wait(lambda: state()['drums']['activity'] == 'playing', seconds=30)
        first = state()['drums']['clock']['fraction']
        wait(lambda: state()['drums']['clock']['fraction'] != first,seconds=5)
        # Fill on demand from the next bar; a second request waits for the first to end.
        command('drums', action='fill')
        try:
            again=request('/api/command',dict(kind='drums',action='fill'))['ok']
        except urllib.error.HTTPError:
            again=False
        assert not again
        assert state()['drums']['activity']=='playing'
        command('drums', action='stop')
        wait(lambda: state()['drums']['activity'] == 'stopped')
        command('drum-settings', settings=dict(quantized=True,intro=0,bars=1,tempo=240))
        command('loop',loop=2,action='record_play')
        wait(lambda: state()['loops'][1]['record_waiting'])
        wait(lambda: state()['loops'][1]['state']==2,seconds=60)
        command('loop',loop=2,action='record_play')
        wait(lambda: state()['loops'][1]['state']==4)
        # A stopped loop waiting for the next Sync round reports a beat countdown.
        command('loop',loop=2,action='pause')
        wait(lambda: state()['loops'][1]['state']==14 and not state()['loops'][1]['transport_busy'])
        command('loop',loop=2,action='record_play')
        beats=wait(lambda: state()['loops'][1]['wait_beats'])
        assert 1<=beats<=4,beats
        wait(lambda: state()['loops'][1]['state']==4,seconds=30)
        assert state()['loops'][1]['wait_beats'] is None
        print('PASS: PLAY restart waiting for Sync shows the beat countdown',flush=True)
        for intro in (0,1):
            # Record two Sync takes at separate live boundaries, then compare actual audio.
            command('master',action='stop')
            wait(lambda: all(l['state'] in (0,14) and not l['transport_busy'] for l in state()['loops']))
            for number in (1,2):command('loop',loop=number,action='clear')
            wait(lambda: all(l['state']==0 and not l['transport_busy'] for l in state()['loops'][:2]))
            command('drum-settings',settings=dict(quantized=True,intro=intro,bars=1,tempo=240))
            command('bypass',client='TLZoom_Drums',enabled=True)
            for number in (1,2):
                command('loop',loop=number,action='record_play')
                if intro and number==1:
                    # REC waiting for the drum intro counts the beats down as well:
                    # one silent warm-up beat precedes the four count-in clicks.
                    beats=wait(lambda: state()['loops'][0]['wait_beats'],seconds=35)
                    assert 1<=beats<=5,beats
                    print('PASS: REC waiting for the intro shows the beat countdown',flush=True)
                wait(lambda: state()['loops'][number-1]['state']==2,seconds=35)
                time.sleep(2.15)
                command('loop',loop=number,action='record_play')
                wait(lambda: state()['loops'][number-1]['state']==4)
            phase_state=state()['loops'][:2]
            print('Sync recorded lengths:',[l['loop_seconds'] for l in phase_state],flush=True)
            assert abs(phase_state[0]['loop_seconds']-phase_state[1]['loop_seconds'])<.02
            duration=phase_state[0]['loop_seconds']
            difference=abs(phase_state[0]['loop_pos']-phase_state[1]['loop_pos'])%duration
            phase_error=min(difference,duration-difference)
            print('Sync REC phase error:',phase_error,'seconds',flush=True)
            assert duration>1.5 and phase_error<.08,phase_state
            command('bypass',client='TLZoom_Drums',enabled=False)
        command('drum-settings',settings=dict(stop_fade_seconds=.2))
        command('master',action='stop')
        wait(lambda: all(item['state'] in (0,14) and not item['transport_busy'] for item in state()['loops']))
        pair=[['RustProbe:tone','RustProbe:matrix/in']]
        command('jack-connection',pairs=pair,enabled=True)
        wait(lambda: any(p>.09 for p in matrix_peaks[-10:]))
        command('matrix-volume',pairs=pair,db=-20)
        matrix_peaks.clear()
        wait(lambda: len(matrix_peaks)>=10 and .008<max(matrix_peaks[-10:])<.012)
        assert 'RustProbe:matrix/in' in request('/api/routing')['matrix']['RustProbe:tone']['connections']
        if not isolated:
            # A destination gone for longer than the old 20 s limit: not shown
            # meanwhile, connected again at its volume when it comes back.
            gone,matrix_capture[0]=matrix_capture[0],None
            time.sleep(.2)
            assert lib.jack_port_unregister(probe.client,gone)==0
            time.sleep(22)
            shown=request('/api/routing')['matrix']
            assert 'RustProbe:matrix/in' not in shown and 'RustProbe:matrix/in' not in shown['RustProbe:tone']['connections']
            matrix_peaks.clear()
            matrix_capture[0]=matrix_port()
            wait(lambda: len(matrix_peaks)>=10 and .008<max(matrix_peaks[-10:])<.012)
        command('jack-connection',pairs=pair,enabled=False)
        matrix_peaks.clear()
        wait(lambda: len(matrix_peaks)>=10 and max(matrix_peaks[-10:])<1e-5)
        check_new_master()
        heard=lambda low,high: (peaks.clear(),wait(lambda: len(peaks)>=10 and low<=max(peaks[-10:])<high))
        if not isolated:
            # Another source into the Master Out: heard at the output, with the
            # volume of the link and that of the Master Out.
            command('routing',ports=['RustProbe:capture'],role='output',enabled=True)
            command('monitor',enabled=False)
            heard(0,1e-5)
            into=[['RustProbe:tone',f'FXKit_Rust_Output:input_{n}'] for n in (1,2)]
            command('jack-connection',pairs=into,enabled=True)
            heard(.09,.11)
            assert request('/api/routing')['matrix']['FXKit_Rust_Output:input_1']['label']['client']=='Master Out'
            wait(lambda: state()['output_levels']['master']>-21)
            command('matrix-volume',pairs=into,db=-20)
            heard(.008,.012)
            command('master-volume',db=-6)
            heard(.004,.006)
            # Another routing pass leaves the link alone.
            command('output-volume',ports=['RustProbe:capture'],db=6)
            heard(.008,.012)
            command('output-volume',ports=['RustProbe:capture'],db=0)
        command('engine-stop')
        wait(lambda: state()['engine']['phase'] == 'stopped')
        command('engine-start')
        wait(lambda: state()['ready'])
        if not isolated:
            # Link and volumes come back with the engine.
            heard(.004,.006)
            assert request('/api/routing')['master_db']==-6
            command('master-volume',db=0)
            command('jack-connection',pairs=into,enabled=False)
            heard(0,1e-5)
        command('shutdown')
        # This server waits 5 s (--timeout 5000, ten times the default) for each
        # notification to a looper that has just closed: measured up to 26 s in
        # about one shutdown out of four, the same in 5.0.2.
        engine.wait(timeout=40)
        assert engine.returncode == 0
        assert not manifest.exists()
        print('Rust runtime: loopers, audio, transport, scenes/effects, archives, drums/Sync/fades, routing/matrix, Carla/Guitarix, MIDI gestures, lifecycle and authentication passed; isolated='+str(isolated)+'; desktop='+str(desktop))


if __name__ == '__main__':
    main()
