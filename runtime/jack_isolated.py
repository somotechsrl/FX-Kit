"""Lifecycle and initial routing for the opt-in private JACK graph."""
from contextlib import contextmanager
import errno
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

from native_process import close_process

BRIDGE = Path(__file__).with_name('jack-isolated-bridge')
CAPTURE = ['FXKit_Bridge:capture_1', 'FXKit_Bridge:capture_2']
PLAYBACK = ['FXKit_Bridge:playback_1', 'FXKit_Bridge:playback_2']


def wait_for_ports(process, name):
    deadline = time.monotonic() + 6
    while process.poll() is None and time.monotonic() < deadline:
        ports = subprocess.run(['jack_lsp', name], capture_output=True, text=True, timeout=2)
        if len(ports.stdout.splitlines()) >= 4:
            return
        time.sleep(.1)
    raise RuntimeError(f'Porte JACK di {name} non disponibili')


def bridge_process(side, directory):
    args = [BRIDGE, side, directory / 'audio']
    if side == 'public':
        args.append(directory / 'output-gains')
    return subprocess.Popen(args)



def replace_text(path, contents):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(contents)
    temporary.replace(path)


@contextmanager
def matrix_listener(directory):
    path = directory / 'routing.sock'
    path.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        listener.bind(str(path))
        listener.listen()
        listener.setblocking(False)
        try:
            yield listener
        finally:
            path.unlink(missing_ok=True)


def apply_matrix_request(listener, desktop):
    from audio_format import MAX_GAIN_DB
    from jack_graph import audio_connection_pairs

    try:
        connection, _ = listener.accept()
    except BlockingIOError:
        return
    with connection:
        connection.settimeout(.1)
        try:
            operation, pairs, value = json.loads(connection.recv(4096))
            if operation == 'watch':
                desktop.matrix.watch(desktop.matrix.view(desktop.graph.read()))
            elif (operation == 'connection' and type(value) is bool or
                  operation == 'gain' and type(value) in (int, float) and -60 <= value <= MAX_GAIN_DB):
                desktop.matrix.change(operation, audio_connection_pairs(pairs), value)
            else:
                raise ValueError('Collegamento JACK non valido')
            desktop.poll()
            response = {}
        except (OSError, ValueError, TypeError) as error:
            response = {'error': str(error)}
        try:
            connection.sendall(json.dumps(response).encode())
        except OSError:
            pass


class DesktopRoutes:
    def __init__(self, directory, graph):
        from matrix_audio import MatrixAudio

        self.directory = directory
        self.graph = graph
        self.matrix = MatrixAudio(graph)
        self.managed = set()
        self.slots = {}
        self.gains = ''
        self.snapshot = None

    def poll(self):
        from output_level import level_db
        from tonelib_inputs import capture_sources, selected_direct_input, selected_outputs

        ports = self.graph.read()
        outside = {name: data for name, data in ports.items() if not name.startswith('FX-Kit:')}
        sources = capture_sources(outside)
        inputs = [name for name in selected_direct_input(outside) if name in sources]
        outputs = list(map(tuple, selected_outputs(outside)))
        self.slots = {group: slot for group, slot in self.slots.items() if group in outputs}
        for group in outputs:
            if group not in self.slots:
                free = next((index for index in range(64) if index not in self.slots.values()), None)
                if free is not None:
                    self.slots[group] = free

        gains = [f'{int(index == 0)} {int(index == 0)}' for index in range(64)]
        wanted = set(zip((inputs * 2)[:2], ('FX-Kit:input_1', 'FX-Kit:input_2')))
        output_bindings = {}
        for group, slot in self.slots.items():
            gains[slot] = f'1 {10 ** (level_db(group) / 20):.9f}'
            binding = [f'FX-Kit:output_{slot * 2 + channel}' for channel in (1, 2)]
            output_bindings[group] = binding
            wanted.update(zip(binding, (group * 2)[:2]))
        contents = '\n'.join(gains) + '\n'
        if contents != self.gains:
            replace_text(self.directory / 'output-gains', contents)
            self.gains = contents

        for source, target in self.managed - wanted:
            if source in ports and target in ports:
                self.graph.lib.jack_disconnect(self.graph.client, source.encode(), target.encode())
        self.managed.intersection_update(wanted)
        for source, target in wanted:
            if source not in ports or target not in ports or target in ports[source]['connections']:
                continue
            code = self.graph.lib.jack_connect(self.graph.client, source.encode(), target.encode())
            if code in (0, errno.EEXIST):
                self.managed.add((source, target))

        # Keep the desktop matrix separate from the projected FX-Kit diagram.
        snapshot = dict(matrix={name: data for name, data in self.matrix.view(ports).items() if data['audio']},
                        matrix_levels=self.matrix.levels(), matrix_volumes=self.matrix.volumes(),
                        ports={name: dict(data, connections=[]) for name, data in outside.items()
                               if data.get('audio') and not data.get('dummy')},
                        inputs=[list(ports.get(f'FX-Kit:input_{channel}', {}).get('connections', ()))
                                for channel in (1, 2)],
                        outputs=[dict(ports=group, connections=[
                            list(ports.get(name, {}).get('connections', ())) for name in bind])
                            for group, bind in output_bindings.items()])
        if snapshot != self.snapshot:
            replace_text(self.directory / 'desktop-ports.json', json.dumps(snapshot))
            self.snapshot = snapshot

def host(directory, prefs):
    from jack_graph import JackGraph

    process = bridge_process('public', directory)
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        wait_for_ports(process, 'FX-Kit:')
        graph = JackGraph('FXKit_Bridge_Setup')
        from device_settings import desktop_routing_path, using, save
        with using(desktop_routing_path()):
            if not desktop_routing_path().is_file():
                save(**{key:prefs[key] for key in ('direct_input','direct_output','input_groups','output_levels') if key in prefs})
            desktop = DesktopRoutes(directory, graph)
            try:
                desktop.poll()
                deadline = time.monotonic() + 30
                with (directory / 'runtime.lock').open('a') as lock, matrix_listener(directory) as listener:
                    (directory / 'ready').touch()
                    while not stopping and process.poll() is None:
                        try:
                            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError:
                            deadline = time.monotonic() + 2
                        else:
                            fcntl.flock(lock, fcntl.LOCK_UN)
                            if time.monotonic() >= deadline:
                                return
                        apply_matrix_request(listener, desktop)
                        desktop.poll()
                        time.sleep(.15)
            finally:
                desktop.matrix.close()
                graph.close()
        if not stopping:
            raise RuntimeError('Ponte JACK desktop terminato')
    finally:
        (directory / 'ready').unlink(missing_ok=True)
        close_process(process)


def seed_settings():
    from device_settings import load, save, settings_path

    prefs = load()
    isolated = settings_path().with_name('device-isolated.json')
    os.environ['FX_KIT_DEVICE_SETTINGS'] = str(isolated)
    if isolated.is_file():
        prefs = load()
    prefs.update(direct_input=CAPTURE, direct_output=[PLAYBACK],
                 input_groups=[CAPTURE], output_levels=[])
    save(**prefs)


@contextmanager
def private(directory):
    if not (directory / 'ready').is_file():
        raise RuntimeError('Ponte JACK desktop non disponibile')
    seed_settings()
    with (directory / 'runtime.lock').open('a') as lock, (directory / 'jack.log').open('w') as log:
        fcntl.flock(lock, fcntl.LOCK_EX)
        jack = subprocess.Popen(['jackd', '-r', '-n', os.environ['JACK_DEFAULT_SERVER'],
                                 '-d', 'dummy', '-r', '48000', '-p', '256'],
                                stdout=log, stderr=subprocess.STDOUT)
        bridge = None
        try:
            deadline = time.monotonic() + 6
            while jack.poll() is None and time.monotonic() < deadline:
                if subprocess.run(['jack_lsp'], stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=2).returncode == 0:
                    break
                time.sleep(.1)
            else:
                raise RuntimeError(f'JACK privato non disponibile:\n{(directory / "jack.log").read_text()}')
            bridge = bridge_process('private', directory)
            wait_for_ports(bridge, 'FXKit_Bridge:')
            yield
        finally:
            close_process(bridge)
            close_process(jack)


if __name__ == '__main__':
    host(Path(sys.argv[1]), json.loads(sys.argv[2]))
