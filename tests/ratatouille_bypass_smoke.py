"""Verify FX-Kit bypass against the real Ratatouille LV2 plugin."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime'))
from carla_editor import Controller
from carla_backend import (
    BINARY_POSIX64, CarlaHostDLL, ENGINE_OPTION_PLUGIN_PATH,
    ENGINE_OPTION_PROCESS_MODE, ENGINE_PROCESS_MODE_CONTINUOUS_RACK,
    PARAMETER_ACTIVE, PLUGIN_LV2,
)

os.environ['JACK_DEFAULT_SERVER'] = f'fx-ratatouille-{os.getpid()}'
with tempfile.TemporaryFile() as log:
    jack = subprocess.Popen(
        ['jackd', '-r', '-n', os.environ['JACK_DEFAULT_SERVER'],
         '-d', 'dummy', '-r', '48000', '-p', '256'],
        stdout=log, stderr=log,
    )
    host = CarlaHostDLL('/usr/lib/carla/libcarla_standalone2.so', False)
    try:
        time.sleep(1)
        host.set_engine_option(ENGINE_OPTION_PROCESS_MODE, ENGINE_PROCESS_MODE_CONTINUOUS_RACK, '')
        host.set_engine_option(ENGINE_OPTION_PLUGIN_PATH, PLUGIN_LV2, os.environ['LV2_PATH'])
        assert host.engine_init('JACK', 'FXKitRatatouilleTest'), host.get_last_error()
        assert host.add_plugin(BINARY_POSIX64, PLUGIN_LV2, None, None,
                               'urn:brummer:ratatouille', 0, None, 0), host.get_last_error()
        controller = Controller.__new__(Controller)
        controller.host = host
        controller.loaded = True
        controller.selected = 0
        assert controller.snapshot()['enabled']
        for expected in (False, True) * 10:
            assert controller.execute('toggle')['enabled'] == expected
            assert host.get_internal_parameter_value(0, PARAMETER_ACTIVE)
            time.sleep(.02)
        host.set_active(0, False)
        assert not controller.snapshot()['enabled']
        assert controller.execute('toggle')['enabled']
        print('Ratatouille bypass verified with JACK and an active LV2 instance.')
    finally:
        if host.is_engine_running():
            host.engine_close()
        jack.terminate()
        jack.wait(timeout=5)
