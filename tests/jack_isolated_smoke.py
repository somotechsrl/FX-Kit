"""Exercise both directions of the bridge with disposable JACK servers."""
from contextlib import ExitStack
import ctypes as C
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
import time

from jack_graph import JackGraph
from jack_isolated import (DesktopRoutes, apply_matrix_request, bridge_process,
                           matrix_listener, private, replace_text, wait_for_ports)
from isolated_routing import desktop_matrix_request
from native_process import close_process


def probe(stack, name, signal):
    graph = JackGraph(name)
    stack.callback(graph.close)
    lib = graph.lib
    ptr = C.c_void_p
    callback_type = C.CFUNCTYPE(C.c_int, C.c_uint, ptr)
    lib.jack_port_register.argtypes = [ptr, C.c_char_p, C.c_char_p, C.c_ulong, C.c_ulong]
    lib.jack_port_register.restype = ptr
    lib.jack_port_get_buffer.argtypes = [ptr, C.c_uint]
    lib.jack_port_get_buffer.restype = C.POINTER(C.c_float)
    lib.jack_set_process_callback.argtypes = [ptr, callback_type, ptr]
    lib.jack_activate.argtypes = [ptr]
    capture = lib.jack_port_register(graph.client, b'in', b'32 bit float mono audio', 1, 0)
    playback = lib.jack_port_register(graph.client, b'out', b'32 bit float mono audio', 2, 0)
    assert capture and playback
    readings = []
    timing = {}
    pulse_start = time.monotonic() + 1

    @callback_type
    def process(frames, _):
        received = lib.jack_port_get_buffer(capture, frames)
        readings.append(received[frames - 1])
        now = time.monotonic()
        if (name == 'ExternalProbe' and readings[-1] < -.35 or
                name == 'InternalProbe' and readings[-1] > .18):
            timing.setdefault('received', now)
        amplitude = signal
        if pulse_start <= now < pulse_start + .15:
            amplitude *= 2
            timing.setdefault('sent', now)
        generated = lib.jack_port_get_buffer(playback, frames)
        for i in range(frames):
            generated[i] = amplitude
        return 0

    graph.callback = process
    assert lib.jack_set_process_callback(graph.client, process, None) == 0
    assert lib.jack_activate(graph.client) == 0
    return graph, readings, timing


def start_probe(stack, name, signal, data_path, routes):
    child = subprocess.Popen([sys.executable, __file__, name, str(signal), str(data_path)])
    stack.callback(close_process, child)
    for _ in range(40):
        names = subprocess.check_output(['jack_lsp'], text=True).splitlines()
        if f'{name}:out' in names and f'{name}:in' in names:
            break
        time.sleep(.1)
    else:
        raise RuntimeError(f'Probe JACK non disponibile: {name}')
    for source, target in routes:
        subprocess.run(['jack_connect', source, target], check=True)
    return child


if len(sys.argv) > 1:
    _, name, value, destination = sys.argv
    with ExitStack() as stack:
        _, readings, timing = probe(stack, name, float(value))
        time.sleep(3)
        Path(destination).write_text(json.dumps(dict(samples=readings[-40:], timing=timing)))
        time.sleep(2)
    sys.exit()

with tempfile.TemporaryDirectory(prefix='fx-kit-jack-') as temp, ExitStack() as stack:
    root = Path(temp)
    directory = root / 'isolated'
    directory.mkdir()
    os.environ.update(XDG_CONFIG_HOME=temp, JACK_NO_START_SERVER='1', JACK_DEFAULT_SERVER='outer')
    server = subprocess.Popen(['jackd', '-r', '-n', 'outer', '-d', 'dummy', '-r', '48000', '-p', '512'],
                              stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    stack.callback(close_process, server)
    for _ in range(40):
        if subprocess.run(['jack_lsp'], capture_output=True).returncode == 0:
            break
        time.sleep(.1)
    else:
        raise RuntimeError('Test JACK desktop non disponibile')
    bridge = bridge_process('public', directory)
    stack.callback(close_process, bridge)
    wait_for_ports(bridge, 'FX-Kit:')
    (directory / 'ready').touch()
    # Verify a desktop connection can be changed through the bridge control path.
    graph = JackGraph('MatrixTest')
    try:
        desktop = DesktopRoutes(directory, graph)
        pairs = [[f'system:capture_{channel}', f'system:playback_{channel}']
                 for channel in (1, 2)]
        os.environ['FX_KIT_ISOLATED_JACK'] = str(directory)
        try:
            with matrix_listener(directory) as listener, ThreadPoolExecutor() as worker:
                for operation, value in (('connection', True), ('gain', -12), ('gain', 6), ('gain', 0), ('connection', False)):
                    request = worker.submit(desktop_matrix_request, operation, pairs, value)
                    while not request.done():
                        apply_matrix_request(listener, desktop)
                        time.sleep(.01)
                    request.result()
                    snapshot = json.loads((directory / 'desktop-ports.json').read_text())
                    assert all((target in snapshot['matrix'][source]['connections']) == (value is not False)
                               for source, target in pairs)
                    if operation == 'gain' and value != 0:
                        assert sorted(item['db'] for item in snapshot['matrix_volumes']) == [value, value]
                        assert all(target not in graph.read()[source]['connections'] for source, target in pairs)
        finally:
            del os.environ['FX_KIT_ISOLATED_JACK']
    finally:
        desktop.matrix.close()
        graph.close()
    print('JACK isolato: collegamento diretto e volume sulla matrice desktop verificato.')

    outer_file = root / 'outer.json'
    outer = start_probe(stack, 'ExternalProbe', .125, outer_file,
                        [('ExternalProbe:out', 'FX-Kit:input_1'),
                         ('FX-Kit:output_1', 'ExternalProbe:in')])
    outer_ports = subprocess.check_output(['jack_lsp'], text=True).splitlines()
    assert {name for name in outer_ports if name.startswith('FX-Kit:')} == {
        'FX-Kit:input_1', 'FX-Kit:input_2', 'FX-Kit:output_1', 'FX-Kit:output_2'
    }

    os.environ['JACK_DEFAULT_SERVER'] = 'inner'
    stack.enter_context(private(directory))
    inside = subprocess.check_output(['jack_lsp'], text=True).splitlines()
    assert not any(name.startswith('FX-Kit:') for name in inside)
    assert not any(name.startswith('ExternalProbe:') for name in inside)
    inner_file = root / 'inner.json'
    inner = start_probe(stack, 'InternalProbe', -.25, inner_file,
                        [('InternalProbe:out', 'FXKit_Bridge:playback_1'),
                         ('FXKit_Bridge:capture_1', 'InternalProbe:in')])
    outside = subprocess.check_output(['jack_lsp'], env=dict(os.environ, JACK_DEFAULT_SERVER='outer'), text=True)
    assert 'InternalProbe:' not in outside
    replace_text(directory / 'output-gains', '1 1\n1 0.5\n')
    os.environ['JACK_DEFAULT_SERVER'] = 'outer'
    for _ in range(40):
        if 'FX-Kit:output_4' in subprocess.check_output(['jack_lsp'], text=True):
            break
        time.sleep(.1)
    else:
        raise AssertionError('Seconda coppia di uscite pubbliche assente')
    secondary_file = root / 'secondary.json'
    secondary = start_probe(stack, 'SecondaryOutput', 0., secondary_file,
                            [('FX-Kit:output_3', 'SecondaryOutput:in')])
    assert outer.wait(timeout=6) == 0
    assert inner.wait(timeout=6) == 0
    assert secondary.wait(timeout=6) == 0
    outer_result = json.loads(outer_file.read_text())
    inner_result = json.loads(inner_file.read_text())
    outer_samples = outer_result['samples']
    inner_samples = inner_result['samples']
    secondary_samples = json.loads(secondary_file.read_text())['samples']
    assert len(outer_samples) == 40 and all(abs(x + .25) < 1e-6 for x in outer_samples), outer_samples
    assert len(inner_samples) == 40 and all(abs(x - .125) < 1e-6 for x in inner_samples), inner_samples
    assert len(secondary_samples) == 40 and all(abs(x + .125) < 1e-6 for x in secondary_samples), secondary_samples
    times = (outer_result['timing'], inner_result['timing'])
    delays = [(destination['received'] - source['sent']) * 1000 for source, destination in
              (times, times[::-1])]
    assert all(0 < delay < 150 for delay in delays), delays
    print(f'JACK isolato: audio bidirezionale, livelli indipendenti, ponte {sum(delays):.1f} ms a/r.')
