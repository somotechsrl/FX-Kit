"""Exercise shared ARM board profiles with dummy JACK in private IPC."""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen
from urllib.error import URLError


def worker():
    from unittest.mock import patch
    import raspberry_server as pi

    launch, wait_ports = pi.launch, pi.wait_ports

    def simulate_launch(stack, args):
        if args[0] == 'jackd':
            assert args[args.index('-P') + 1] == 'test-hdmi'
            args = ['jackd', '-r', '-n', 'fx-kit-pi', '-d', 'dummy', '-r', '48000', '-p', '512']
        elif args[0] == 'zita-a2j':
            assert args[args.index('-d') + 1] == 'test-usb'
            args = ['sleep', '90']
        return launch(stack, args)

    def simulate_capture(process, prefix, count):
        if prefix == pi.DEVICE_CAPTURE_CLIENT + ':':
            prefix = 'system:capture_'
        return wait_ports(process, prefix, count)

    signal.signal(signal.SIGTERM, pi.stop)
    sys.argv = ['fx-kit-pi', '--input', 'test-usb', '--output', 'test-hdmi']
    try:
        with patch.object(pi, 'launch', simulate_launch), patch.object(pi, 'wait_ports', simulate_capture):
            pi.main()
    except KeyboardInterrupt:
        pass


if len(sys.argv) > 1:
    worker()
    raise SystemExit(0)

sys.path.insert(0, '/work/packaging')
from build_raspberry_deb import stage

with tempfile.TemporaryDirectory() as work:
    private = Path(work)
    staged = private / 'staged'
    board = os.environ.get('FX_KIT_TEST_HEADLESS_TARGET', 'raspberry')
    stage(staged, board)
    target = Path('/opt/fx-kit')
    drivers = Path('apps/tlzoom-kit/config/Jack/Drivers.d')
    pedals = staged / 'opt/fx-kit' / drivers / 'tsmega-midi'
    pedals.write_text('#!/bin/sh\nexit 0\n')
    pedals.chmod(0o755)
    shutil.rmtree(target / 'apps/tlzoom-kit')
    shutil.copytree(staged / 'opt/fx-kit', target, dirs_exist_ok=True, symlinks=True,
                    ignore=shutil.ignore_patterns('*.pyc', '__pycache__'))
    runtime = private / 'run'
    home = private / 'home'
    runtime.mkdir(mode=0o700)
    home.mkdir()
    audio_inventory = private / 'asound'
    (audio_inventory / 'seq').mkdir(parents=True)
    (audio_inventory / 'seq/clients').write_text('')
    env = dict(os.environ, HOME=str(home), XDG_RUNTIME_DIR=str(runtime),
               PATH=str(target / 'runtime') + ':' + str(target / 'bin') + ':' + os.environ['PATH'],
               XDG_CONFIG_HOME=str(private / 'settings'), FX_KIT_WEB_PORT='0',
               FX_KIT_ASOUND_ROOT=str(audio_inventory), PYTHONPATH=str(target / 'runtime'))
    manifest = runtime / 'fx-kit/web.json'
    with (private / 'worker.log').open('w+') as log:
        process = subprocess.Popen([sys.executable, __file__, 'worker'], env=env, stdout=log,
                                   stderr=subprocess.STDOUT)
        try:
            def api(path, payload=None):
                connection = json.loads(manifest.read_text())
                request = Request(connection['origin'] + '/api/' + path,
                                  data=json.dumps(payload).encode() if payload is not None else None,
                                  headers={'Authorization': 'Bearer ' + connection['token'],
                                           'Content-Type': 'application/json'})
                with urlopen(request, timeout=5) as response:
                    return json.load(response)

            deadline = time.monotonic() + 24
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    if manifest.exists() and api('state')['engine']['phase'] == 'running':
                        break
                except (ConnectionError, TimeoutError, URLError):
                    pass  # The manifest can appear before HTTP is ready to accept requests.
                time.sleep(.2)
            else:
                raise AssertionError('Engine did not reach running state')

            catalog = api('catalog')
            assert catalog['instances'] == 4 and catalog['desktop_editors'] is False
            assert {item['id'] for item in catalog['devices']} == {'zoom', 'pocket', 'guitarix'}
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                routes = api('routing')
                if any(port.startswith('FXKit_Output_') for port in routes['ports']):
                    break
                time.sleep(.2)
            else:
                raise AssertionError('No output gain stage')
            selected = {i['role']: i['ports'] for i in routes['endpoints'] if i['selected']}
            assert selected == {'input': ['system:capture_1'],
                                'output': ['system:playback_1', 'system:playback_2']}, selected
            api('command', dict(kind='shutdown'))
            assert process.wait(timeout=20) == 0
            print(f'PASS: {board} profile, headless Web, four loopers, capture and stereo output via isolated JACK.')
        except Exception:
            log.seek(0)
            print(log.read()[-6000:], file=sys.stderr)
            for file in private.rglob('*.log'):
                if file.name != 'worker.log':
                    print(f'{file.name}: {file.read_text()[-3000:]}', file=sys.stderr)
            raise
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=30)
