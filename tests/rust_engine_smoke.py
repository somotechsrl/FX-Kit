"""Rust-owned runtime integration. Invoked only by the private IPC validator."""
from contextlib import ExitStack
import json
import ctypes as C
import math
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
    with tempfile.TemporaryDirectory(prefix='fx-kit-rust-') as tmp, ExitStack() as stack:
        root = Path(tmp)
        env = dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=str(root/'config'),
                   XDG_DATA_HOME=str(root/'data'), XDG_RUNTIME_DIR=str(root/'run'))
        log = stack.enter_context((root/'audio.log').open('w+'))
        jack = subprocess.Popen(['jackd', '--no-realtime', '-d', 'dummy', '-r', '48000', '-p', '256'], env=env,
                                stdout=log, stderr=log)
        stack.callback(close, jack)
        wait(lambda: subprocess.run(['jack_lsp'], env=env, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL).returncode == 0)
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
        phase=[0]
        @callback_type
        def process(frames,_):
            generated=lib.jack_port_get_buffer(tone,frames)
            received=lib.jack_port_get_buffer(capture,frames)
            peaks.append(max(abs(received[i]) for i in range(frames)))
            for i in range(frames):
                generated[i]=.1*math.sin(2*math.pi*440*(phase[0]+i)/48000)
            phase[0]+=frames
            return 0
        probe.callback=process
        assert lib.jack_set_process_callback(probe.client,process,None)==0
        assert lib.jack_activate(probe.client)==0
        engine = subprocess.Popen(['/work/target/debug/fx-kit-engine', '--resources', '/work', '--root', str(root/'kit'),
                                   '--runtime', str(root/'run'), '--port', '0'], env=env, stdout=log, stderr=log)
        stack.callback(close, engine)
        manifest = root/'run/web.json'
        wait(manifest.exists)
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
        try:
            request('/api/state', auth=False)
        except urllib.error.HTTPError as error:
            assert error.code == 403
        else:
            raise AssertionError('Anonymous API accepted')
        catalog = request('/api/catalog')
        assert catalog['instances'] == 4 and len(catalog['patterns']) == 510
        command('drum-settings', settings=dict(quantized=False, intro=0, stop_fade_seconds=0, bars=1, tempo=120))
        command('loop', loop=1, action='record_play')
        wait(lambda: state()['loops'][0]['state'] == 2)
        time.sleep(.35)
        command('loop', loop=1, action='record_play')
        wait(lambda: state()['loops'][0]['state'] == 4)
        command('monitor', enabled=False)
        wait(lambda: any(peak > .03 for peak in peaks[-10:]))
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
        command('master', action='stop')
        wait(lambda: all(item['state'] in (0, 14) and not item['transport_busy'] for item in state()['loops']))
        command('scene', action='save', name='Rust audio QA', confirmed=False)
        assert state()['scenes'][0]['name'] == 'Rust audio QA'
        headers={'Authorization':'Bearer '+session['token'],'Content-Type':'application/json'}
        with urllib.request.urlopen(urllib.request.Request(session['origin']+'/api/scene/export',json.dumps({'name':'Rust audio QA'}).encode(),headers),timeout=30) as reply:
            archive=reply.read()
        assert archive.startswith(b'PK')
        headers['Content-Type']='application/octet-stream'
        with urllib.request.urlopen(urllib.request.Request(session['origin']+'/api/scene/import',archive,headers),timeout=30) as reply:
            assert json.load(reply)['ok']
        assert len(state()['scenes'])==2
        command('loop', loop=1, action='clear')
        wait(lambda: state()['loops'][0]['state'] == 0)
        command('scene', action='load', name='Rust audio QA', confirmed=False)
        wait(lambda: abs(state()['loops'][0]['loop_seconds']-length) < .03)
        wait(lambda: abs(state()['loops'][0]['pan']+50) < .01)
        command('drums', action='start')
        wait(lambda: state()['drums']['activity'] == 'playing', seconds=30)
        first = state()['drums']['clock']['fraction']
        time.sleep(.15)
        assert state()['drums']['clock']['fraction'] != first
        command('drums', action='stop')
        wait(lambda: state()['drums']['activity'] == 'stopped')
        command('drum-settings', settings=dict(quantized=True,intro=0,bars=1,tempo=240))
        command('loop',loop=2,action='record_play')
        wait(lambda: state()['loops'][1]['record_waiting'])
        wait(lambda: state()['loops'][1]['state']==2,seconds=60)
        command('loop',loop=2,action='record_play')
        wait(lambda: state()['loops'][1]['state']==4)
        command('drum-settings',settings=dict(stop_fade_seconds=.2))
        command('master',action='stop')
        wait(lambda: all(item['state'] in (0,14) and not item['transport_busy'] for item in state()['loops']))
        command('engine-stop')
        wait(lambda: state()['engine']['phase'] == 'stopped')
        command('engine-start')
        wait(lambda: state()['ready'])
        command('shutdown')
        engine.wait(timeout=10)
        assert engine.returncode == 0
        assert not manifest.exists()
        print('Rust runtime: four real loopers, transport, DUB/Undo, gain/pan, scenes and archive roundtrip, drum PCM, REC Sync, fades, lifecycle, authentication passed.')


if __name__ == '__main__':
    main()
