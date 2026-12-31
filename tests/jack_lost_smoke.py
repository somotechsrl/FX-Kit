"""JACK ends while the engine plays: the engine must survive, say it and play again.

Private JACK servers only: in the container of packaging/validate_audio_runtime.py
--jack-lost, or on a Mac: jack_lost_smoke.py APP/Contents/MacOS/FX-Kit JACKD DRIVER_DIR
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ENGINE = sys.argv[1] if len(sys.argv) > 1 else os.environ['FX_KIT_QA_RUST_BINARY']
JACKD = sys.argv[2] if len(sys.argv) > 2 else 'jackd'
LOOPS = {0, 10, 14, 20}


def wait(check, seconds, what):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if value := check():
                return value
        except OSError:
            pass
        time.sleep(.1)
    raise AssertionError(what)


def main():
    root = Path(tempfile.mkdtemp(prefix='fxlost', dir='/tmp'))
    env = dict(os.environ, HOME=str(root), XDG_CONFIG_HOME=str(root / 'config'), XDG_DATA_HOME=str(root / 'data'),
               XDG_RUNTIME_DIR=str(root / 'run'), JACK_DEFAULT_SERVER='fxlost')
    (root / 'run').mkdir(mode=0o700)
    if len(sys.argv) > 3:
        env['JACK_DRIVER_DIR'] = sys.argv[3]
    log = (root / 'log').open('w+')
    servers = []

    def start_jack():
        servers.append(subprocess.Popen([JACKD, '-n', env['JACK_DEFAULT_SERVER'], '--no-realtime', '--timeout', '5000', '-d', 'dummy',
                                         '-r', '48000', '-p', '1024'], env=env, stdout=log, stderr=log))
        wait(lambda: subprocess.run([ENGINE, 'jack-probe'], env=env, stdout=log, stderr=log).returncode == 0, 15, 'JACK')

    def end_jack(kill):
        (servers[-1].kill if kill else servers[-1].terminate)()
        servers[-1].wait(15)

    manifest = root / 'web.json'
    engine = None

    def call(path, data=None):
        assert engine.poll() is None, f'engine ended: {engine.returncode}'
        session = json.loads(manifest.read_text())
        request = urllib.request.Request(session['origin'] + '/api/' + path,
                                         None if data is None else json.dumps(data).encode(),
                                         {'Authorization': 'Bearer ' + session['token'], 'Content-Type': 'application/json'})
        with urllib.request.urlopen(request, timeout=20) as reply:
            return json.load(reply)

    phase = lambda: call('state')['engine']['phase']
    playing = lambda: phase() == 'running' and all(loop['state'] in LOOPS for loop in call('state')['loops'])
    try:
        start_jack()
        engine = subprocess.Popen([ENGINE, '--root', str(root / 'kit'), '--runtime', str(root / 'run'),
                                   '--manifest', str(manifest), '--port', '0'], env=env, stdout=log, stderr=log)
        wait(manifest.exists, 20, 'manifest')
        wait(playing, 40, 'engine not running')
        for kill in (True, False, True):
            end_jack(kill)
            wait(lambda: phase() == 'stopped', 15, 'engine still on without JACK')
            time.sleep(1)
            assert call('state')['engine']['error'], 'the reason is missing'
            start_jack()
            call('command', {'kind': 'engine-start'})
            wait(playing, 40, 'engine not running again')
            print('JACK', 'killed' if kill else 'stopped', 'and back: OK', flush=True)
        # Lost, and the user quits at once.
        end_jack(True)
        call('command', {'kind': 'shutdown'})
        assert engine.wait(15) == 0, engine.returncode
        print('Quit without JACK: OK')
    except BaseException:
        if engine and engine.poll() is None and manifest.exists():
            state = call('state')
            print(state['engine'], [loop['state'] for loop in state['loops']])
        log.seek(0)
        print(log.read()[-4000:])
        for path in (root / 'kit/log').glob('*.log'):
            print(path.name, path.read_text(errors='replace')[-2000:])
        raise
    finally:
        for process in (engine, *servers):
            if process and process.poll() is None:
                process.kill()
        shutil.rmtree(root, ignore_errors=True)


main()
