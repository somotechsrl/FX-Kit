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
import time
import urllib.request
import urllib.error


def wait(test, seconds=15):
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
    raise AssertionError(f'Runtime condition not reached: {last}')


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
    with tempfile.TemporaryDirectory(prefix='fx-kit-rust-') as tmp, ExitStack() as stack:
        root = Path(tmp)
        def preserve_logs():
            for name in ("audio.log","kit/log/looper-rust.log"):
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
        # Real tone input and capture exercise the Rust routing/gain path, not only OSC states.
        from jack_graph import JackGraph
        probe=JackGraph('RustProbe')
        stack.callback(probe.close)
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
        matrix_capture=lib.jack_port_register(probe.client,b'matrix/in',b'32 bit float mono audio',1,0)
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
            matrix_received=lib.jack_port_get_buffer(matrix_capture,frames)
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
        (resources/'native/gfx-profile').mkdir(parents=True)
        (resources/'native/gfx-profile/Gadwin').symlink_to('/work/apps/tonelib-kit/config/Gadwin')
        subprocess.run(['cc','-shared','-fPIC','/work/runtime/jack_client_name.c','-ldl','-o',str(resources/'runtime/jack-client-name.so')],check=True)
        config=json.loads(Path('/work/apps/tlzoom-kit/config/kit.json').read_text())
        config['effect_control']['default_device']='carla'
        config['looper_post_fx']=True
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
        from carla_backend import CarlaHostDLL, ENGINE_OPTION_PROCESS_MODE, ENGINE_PROCESS_MODE_CONTINUOUS_RACK, PLUGIN_INTERNAL, BINARY_NATIVE
        seed=CarlaHostDLL('/usr/lib/carla/libcarla_standalone2.so',False)
        seed.set_engine_option(ENGINE_OPTION_PROCESS_MODE,ENGINE_PROCESS_MODE_CONTINUOUS_RACK,'')
        assert seed.engine_init('JACK','RustCarlaSeed'),seed.get_last_error()
        assert seed.add_plugin(BINARY_NATIVE,PLUGIN_INTERNAL,None,'Test Gain','audiogain_s',0,None,0),seed.get_last_error()
        seed.set_drywet(0,.37)
        project=root/'kit/state/native-rust/carla/session.carxp'
        project.parent.mkdir(parents=True)
        assert seed.save_project(str(project))
        rack_project=root/'kit/state/post-fx/1/state/native-rust/carla/session.carxp'
        rack_project.parent.mkdir(parents=True)
        shutil.copyfile(project,rack_project)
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

        def command(kind, **kwargs):
            assert request('/api/command', dict(kind=kind, **kwargs))['ok']

        wait(lambda: state()['ready'])
        wait(lambda: state()['effects']['state']['connected'],seconds=20)
        assert len(state()['effects']['state']['effects'])==1
        command('drum-settings', settings=dict(quantized=False, intro=0, stop_fade_seconds=0, bars=1, tempo=120))
        if not isolated:
            probe_signal[0]=np.zeros_like(signal)
            command('tuner', client='qa', enabled=True)
            time.sleep(.4)
            assert state()['tuner'] == {'pitch': None}
            probe_signal[0]=tuning_signal
            command('routing',ports=['RustProbe:tone'],role='input',enabled=True)
            pitch=wait(lambda: state()['tuner']['pitch'])
            assert (pitch['note'],pitch['octave']) == ('A',4) and abs(pitch['frequency']-440)<.5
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
        command('effect',target='pre',command={'op':'parameters','slot':0,'patch':1})
        wait(lambda: not state()['effects']['busy'] and 'parameter_editor' in state()['effects']['state'])
        definition=state()['effects']['state']['parameter_editor']
        parameter=next(p for p in definition['parameters'] if not p['readonly'] and p['max']>p['min'] and not p.get('options'))
        value=parameter['min']+(parameter['max']-parameter['min'])*.33
        if parameter['step']:
            value=parameter['min']+round((value-parameter['min'])/parameter['step'])*parameter['step']
        command('effect',target='pre',command={'op':'set-parameters','slot':0,'patch':1,'values':{parameter['id']:value}})
        wait(lambda: not state()['effects']['busy'])
        actual=next(p['value'] for p in state()['effects']['state']['parameter_editor']['parameters'] if p['id']==parameter['id'])
        assert abs(actual-value)<.02
        command('effect',target='pre',command={'op':'set-parameters','slot':0,'patch':1,'values':{parameter['id']:parameter['value']}})
        wait(lambda: not state()['effects']['busy'])
        command('effect',target='pre',command={'op':'toggle','slot':0,'patch':1})
        wait(lambda: not state()['effects']['busy'] and not state()['effects']['state']['effects'][0]['enabled'])
        command('effect',target='pre',command={'op':'toggle','slot':0,'patch':1})
        wait(lambda: not state()['effects']['busy'] and state()['effects']['state']['effects'][0]['enabled'])
        try:
            request('/api/state', auth=False)
        except urllib.error.HTTPError as error:
            assert error.code == 403
        else:
            raise AssertionError('Anonymous API accepted')
        if os.environ.get('FX_KIT_QA_SYNC_ONLY')!='1':
            command('device',device='gfx')
            wait(lambda: state()['effects']['device']=='gfx' and state()['effects']['error'],seconds=35)
            assert 'Installa il plug-in VST3 ToneLib-GFX.vst3' in state()['effects']['error']
            assert not state()['effects']['state']['connected']
            command('device',device='carla',target='pre')
            wait(lambda: state()['effects']['device']=='carla' and state()['effects']['state']['connected'])
            command('device',device='guitarix',target='pre')
            wait(lambda: state()['effects']['device']=='guitarix' and state()['effects']['state']['connected'],seconds=25)
            guitarix=state()['effects']['state']
            if guitarix['effects']:
                effect=guitarix['effects'][0]
                command('effect',target='pre',command={'op':'toggle','slot':effect['slot'],'effect_id':effect['id']})
                wait(lambda: not state()['effects']['busy'] and next(e for e in state()['effects']['state']['effects'] if e['id']==effect['id'])['enabled']!=effect['enabled'])
            command('device',device='carla',target='pre')
            wait(lambda: state()['effects']['device']=='carla' and state()['effects']['state']['connected'])
        command('post-fx',target=1,enabled=True)
        wait(lambda: state()['post_fx']['1']['effects'] and state()['post_fx']['1']['effects']['connected'],seconds=20)
        assert len(state()['post_fx']['1']['effects']['effects'])==1
        command('effect',target=1,command={'op':'toggle','slot':0,'patch':1})
        wait(lambda: not state()['post_fx']['1']['busy'] and not state()['post_fx']['1']['effects']['effects'][0]['enabled'])
        assert state()['effects']['state']['effects'][0]['enabled']
        command('post-fx',target=1,enabled=False)
        wait(lambda: not state()['post_fx']['1']['enabled'])
        catalog = request('/api/catalog')
        assert catalog['instances'] == 4 and len(catalog['patterns']) == 510
        wait(lambda: state()['connections']['chocolate_connected'])
        target=pedal.application_input(engine.pid,'FX-Kit control')
        def press(cc,seconds=.04):
            pedal.send_control(target,cc,127,subscribe=False)
            time.sleep(seconds)
            pedal.send_control(target,cc,0,subscribe=False)
        command('context',context=3)
        press(80,1.)
        wait(lambda: not state()['loops'][2]['wait_loop'])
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
        press(83,1.)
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
        command('effect',target='pre',command={'op':'set-parameters','slot':0,'patch':1,'values':{'not-a-parameter':1}})
        wait(lambda: not state()['effects']['busy'] and state()['effects']['error'])
        wait(lambda: state()['loops'][0]['state']==4)
        command('effect',target='pre',command={'op':'parameters','slot':0,'patch':1})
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
        command('effect',target='pre',command={'op':'toggle','slot':0,'patch':1})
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
            command('effect', target='pre', command={'op':'toggle','slot':0,'patch':1})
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
                wait(lambda: state()['drums']['activity']=='playing',seconds=35)
                assert all(l['state']==14 for l in state()['loops'][:2])
            wait(lambda: all(l['state']==4 for l in state()['loops'][:2]),seconds=35)
            aligned()
            command('master',action='pause')
            wait(lambda: all(l['state']==14 for l in state()['loops'][:2]))
            command('master',action='pause')
            wait(lambda: all(l['state']==4 for l in state()['loops'][:2]))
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
        wait(lambda: all(l['state']==4 for l in state()['loops'][:2]) and state()['drums']['activity']=='playing',seconds=35)
        aligned()
        command('master',action='stop')
        wait(lambda: all(l['state'] in (0,14) and not l['transport_busy'] for l in state()['loops']))
        command('bypass',client='TLZoom_Drums',enabled=False)
        command('loop',loop=2,action='clear')
        wait(lambda: state()['loops'][1]['state']==0)
        command('drums', action='start')
        wait(lambda: state()['drums']['activity'] == 'playing', seconds=30)
        first = state()['drums']['clock']['fraction']
        wait(lambda: state()['drums']['clock']['fraction'] != first,seconds=5)
        command('drums', action='stop')
        wait(lambda: state()['drums']['activity'] == 'stopped')
        command('drum-settings', settings=dict(quantized=True,intro=0,bars=1,tempo=240))
        command('loop',loop=2,action='record_play')
        wait(lambda: state()['loops'][1]['record_waiting'])
        wait(lambda: state()['loops'][1]['state']==2,seconds=60)
        command('loop',loop=2,action='record_play')
        wait(lambda: state()['loops'][1]['state']==4)
        for intro in (0,1):
            # Record two Sync takes at separate live boundaries, then compare actual audio.
            command('master',action='stop')
            wait(lambda: all(l['state'] in (0,14) and not l['transport_busy'] for l in state()['loops']))
            for number in (1,2):command('loop',loop=number,action='clear')
            wait(lambda: all(l['state']==0 and not l['transport_busy'] for l in state()['loops'][:2]))
            command('drum-settings',settings=dict(quantized=True,intro=intro,bars=1,tempo=240))
            command('bypass',client='TLZoom_Drums',enabled=True)
            command('loop-record-mode',loop=2,enabled=True)
            for number in (1,2):
                command('loop',loop=number,action='record_play')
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
        command('jack-connection',pairs=pair,enabled=False)
        matrix_peaks.clear()
        wait(lambda: len(matrix_peaks)>=10 and max(matrix_peaks[-10:])<1e-5)
        command('engine-stop')
        wait(lambda: state()['engine']['phase'] == 'stopped')
        command('engine-start')
        wait(lambda: state()['ready'])
        command('shutdown')
        engine.wait(timeout=10)
        assert engine.returncode == 0
        assert not manifest.exists()
        print('Rust runtime: loopers, audio, transport, scenes/effects, archives, drums/Sync/fades, routing/matrix, Carla/GFX/Guitarix, independent POST rack, MIDI gestures, lifecycle and authentication passed; isolated='+str(isolated)+'; desktop='+str(desktop))


if __name__ == '__main__':
    main()
