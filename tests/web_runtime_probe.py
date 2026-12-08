"""Interactive QA fixture: real loop engines, private JACK/IPC and disposable data.

Run inside the audio validation container. This never mounts the user's HOME.
"""
import json
import os
from pathlib import Path
import subprocess
import socket
import sys
import tempfile
import time

sys.path.insert(0,'/opt/fx-kit/runtime')
from entry import prepare

with tempfile.TemporaryDirectory(prefix='fx-web-') as temporary:
    base=Path(temporary);home=base/'home';home.mkdir();run=base/'run';run.mkdir(mode=0o700)
    binaries=base/'bin';binaries.mkdir()
    stub=binaries/'jack_control';stub.write_text('#!/bin/sh\nexit 0\n');stub.chmod(0o755)
    os.environ.update(HOME=str(home),XDG_RUNTIME_DIR=str(run),XDG_CONFIG_HOME=str(base/'settings'),
        FX_KIT_APP='tlzoom-kit',FX_KIT_MULTI_LOOP='1',FX_KIT_UNITS=str(run/'units'),
        FX_KIT_WEB_PORT='0',
        FX_KIT_WEB_MANIFEST=os.environ.get('FX_KIT_QA_MANIFEST', '/tmp/fx-kit-web-probe.json'),
        JACK_DEFAULT_SERVER='fx-web-qa',PATH=str(binaries)+':'+os.environ['PATH'])
    root=prepare('tlzoom-kit');os.environ['FX_KIT_ROOT']=str(root)
    config_path=root/'config/kit.json';config=json.loads(config_path.read_text());config['osc_port']=23961
    config['effect_control']['default_device']='guitarix'
    with socket.socket() as reserve:
        reserve.bind(('127.0.0.1',0));rpc_port=reserve.getsockname()[1]
    config['effect_control']['devices']['guitarix']['rpc_port']=rpc_port
    config['effect_control']['devices']['guitarix']['native_editor']['command'][-1]=str(rpc_port)
    config_path.write_text(json.dumps(config))
    # Expose only the sequencer transport to SooperLooper; hide physical MIDI
    # devices from the controller discovery adapters in this QA fixture.
    asound=base/'asound';(asound/'seq').mkdir(parents=True);(asound/'seq/clients').write_text('')
    os.environ['FX_KIT_ASOUND_ROOT']=str(asound)
    jack=subprocess.Popen(['jackd','-r','-n','fx-web-qa','-d','dummy','-r','48000','-p','256'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    from units import start,stop_all
    try:
        time.sleep(1)
        def start_units():
            start(['--unit=tlzoom-kit',sys.executable,'/opt/fx-kit/runtime/looper_service.py'])
            start(['--unit=fx-kit-output',sys.executable,'/opt/fx-kit/runtime/output_service.py'])

        if not os.environ.get('FX_KIT_TEST_DESKTOP'):
            os.environ.pop('DISPLAY', None)
            os.environ.pop('WAYLAND_DISPLAY', None)
        from engine_server import main
        main(start_units,stop_all)
        assert 'gi.repository.Gtk' not in sys.modules
    finally:
        stop_all();jack.terminate()
        try:jack.wait(timeout=5)
        except subprocess.TimeoutExpired:jack.kill();jack.wait(timeout=5)
