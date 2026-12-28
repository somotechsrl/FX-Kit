#!/usr/bin/env python3
"""Add, move, remove and restore plug-ins in a Carla chain on private JACK.

Also checks that a plug-in which stops Carla leaves the chain as it was. With
the ToneLib GFX VST3 mounted, plays it between two other effects.
"""
import ctypes
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import time

BINARY = os.environ['FX_KIT_QA_RUST_BINARY']
TESTS = Path(__file__).resolve().parent
GFX = Path('/usr/local/lib/vst3/ToneLib-GFX.vst3')
PORT = '[ a lv2:AudioPort, lv2:%sPort ; lv2:index %d ; lv2:symbol "%s" ; lv2:name "%s" ]'
PLUGIN = '<%s> a lv2:Plugin, lv2:UtilityPlugin ; lv2:binary <crash.so> ; doap:name "%s" ; lv2:port ' \
    + PORT % ('Input', 0, 'in', 'In') + ', ' + PORT % ('Output', 1, 'out', 'Out') + ' .\n'


def wait(predicate, seconds=15, message=''):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.05)
    raise AssertionError(message or 'timeout')


class Pointer:
    """The mouse on the private display, relative to a window."""

    def __init__(self, env, title):
        self.x11, self.test = ctypes.CDLL('libX11.so.6'), ctypes.CDLL('libXtst.so.6')
        self.x11.XOpenDisplay.restype = ctypes.c_void_p
        self.display = ctypes.c_void_p(self.x11.XOpenDisplay(env['DISPLAY'].encode()))
        tree = subprocess.check_output(['xwininfo', '-root', '-tree'], env=env, text=True)
        lines = [line for line in tree.splitlines() if title in line]
        assert lines, tree
        text = subprocess.check_output(['xwininfo', '-id', lines[0].split()[0]], env=env, text=True)
        self.left, self.top = (int(text.split(f'Absolute upper-left {axis}:')[1].split()[0]) for axis in 'XY')

    def move(self, x, y):
        self.test.XTestFakeMotionEvent(self.display, -1, int(self.left+x), int(self.top+y), 0)
        self.x11.XFlush(self.display)
        time.sleep(.03)

    def button(self, down):
        self.test.XTestFakeButtonEvent(self.display, 1, int(down), 0)
        self.x11.XFlush(self.display)
        time.sleep(.1)

    def click(self, x, y):
        self.move(x, y)
        self.button(True)
        self.button(False)
        time.sleep(1)

    def drag(self, start, end):
        self.move(*start)
        self.button(True)
        for i in range(1, 21):
            self.move(*(a+(b-a)*i/20 for a, b in zip(start, end)))
        time.sleep(.3)
        self.button(False)


class Chain:
    """The Carla host process, driven as the engine drives it."""

    def __init__(self, root, env):
        self.root, self.env, self.process = root, env, None
        self.start()

    def start(self):
        self.control = self.root/'control.sock'
        self.control.unlink(missing_ok=True)
        self.log = (self.root/'carla.log').open('ab')
        self.process = subprocess.Popen(
            [BINARY, '--carla-host', '--root', str(self.root), '--carla-socket', str(self.control),
             '--carla-name', 'Chain'], env=self.env, stdout=self.log, stderr=self.log)
        wait(lambda: self.control.exists() or self.process.poll() is not None, 25)
        assert self.process.poll() is None, (self.root/'carla.log').read_text(errors='replace')[-3000:]
        for a, b in (('Probe:out', 'Chain:audio-in1'), ('Probe:out', 'Chain:audio-in2'),
                     ('Chain:audio-out1', 'Probe:in')):
            subprocess.run(['jack_connect', a, b], env=self.env, check=True, capture_output=True)

    def request(self, op=None, **values):
        with socket.socket(socket.AF_UNIX) as link:
            link.settimeout(30)
            link.connect(str(self.control))
            link.sendall(json.dumps(op and dict(op=op, **values)).encode()+b'\n')
            reply = json.loads(link.makefile().read())
        if 'error' in reply:
            raise RuntimeError(reply['error'])
        return reply['state']

    def names(self):
        return [e['name'] for e in self.request()['effects']]

    def slot(self, name):
        effect = next(e for e in self.request()['effects'] if e['name'] == name)
        return dict(slot=effect['slot'], effect_id=effect['id'])

    def stop(self):
        self.process.send_signal(signal.SIGTERM)
        self.process.wait(10)


with tempfile.TemporaryDirectory(prefix='carla-chain-') as folder:
    home = Path(folder)
    bundle = home/'lv2/crash.lv2'
    bundle.mkdir(parents=True)
    (bundle/'manifest.ttl').write_text(
        '@prefix lv2: <http://lv2plug.in/ns/lv2core#> .\n@prefix doap: <http://usefulinc.com/ns/doap#> .\n'
        + PLUGIN % ('urn:fx-kit:crash-playing', 'Crash Playing')
        + PLUGIN % ('urn:fx-kit:crash-loading', 'Crash Loading'))
    subprocess.run(['cc', '-shared', '-fPIC', str(TESTS/'carla_crash_fixture.c'), '-o', str(bundle/'crash.so')], check=True)
    subprocess.run(['cc', '-O2', str(TESTS/'chain_probe.c'), '-ljack', '-lm', '-o', str(home/'probe')], check=True)
    env = dict(os.environ, HOME=folder, LV2_PATH=f'{home}/lv2:/usr/lib/lv2')
    found = {}
    for attempt in ('first', 'cached'):
        started = time.monotonic()
        subprocess.run([BINARY, '--carla-plugins', str(home/'list.json'), '--root', str(home/'cache.json')],
                       env=env, check=True, capture_output=True)
        print(f'Search ({attempt}): {time.monotonic()-started:.2f} s', flush=True)
    for plugin in json.loads((home/'list.json').read_text()):
        found.setdefault((plugin['format'], plugin['name']), plugin)
    print(len(found), 'plug-ins;', sorted({f for f, _ in found}), flush=True)
    jack = subprocess.Popen(['jackd', '--no-realtime', '-d', 'dummy', '-r', '48000', '-p', '256'],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    probe = chain = None
    try:
        wait(lambda: subprocess.run(['jack_lsp'], env=env, capture_output=True).returncode == 0)
        probe = subprocess.Popen([str(home/'probe')], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        wait(lambda: 'Probe:in' in subprocess.run(['jack_lsp'], env=env, capture_output=True, text=True).stdout)

        def heard():
            probe.stdin.write('r\n')
            probe.stdin.flush()
            gap, frames, peak, xruns = probe.stdout.readline().split()
            return int(gap)/48, float(peak), int(xruns)

        def measured(label, action):
            time.sleep(.3)
            heard()
            time.sleep(.3)
            started = time.monotonic()
            action()
            took = time.monotonic()-started
            time.sleep(.5)
            gap, peak, xruns = heard()
            print(f'{label}: silence {gap:.1f} ms, peak {peak:.3f}, XRun {xruns}, command {took*1000:.0f} ms', flush=True)
            assert peak > .01, label
            return gap

        chain = Chain(home, env)
        add = lambda plugin: chain.request('add-plugin', definition=plugin)
        gain = found['internal', 'Audio Gain (Stereo)']
        add(gain)
        gaps = []
        wanted = [p for p in (found.get(('lv2', 'Dragonfly Room Reverb')), found.get(('lv2', 'ACE Compressor')),
                              found.get(('lv2', 'Neural Amp Modeler'))) if p] or \
            [p for (f, _), p in found.items() if f == 'lv2' and p['category'] in ('eq', 'reverb')][:3]
        assert wanted, 'no LV2 to add'
        for plugin in wanted[:2]:
            gaps.append(measured('Add '+plugin['name'], lambda: add(plugin)))
        before = chain.names()
        gaps.append(measured('Move last to first', lambda: chain.request('move-plugin', **chain.slot(before[-1]), to=0)))
        assert chain.names() == [before[-1], *before[:-1]], chain.names()
        chain.request('move-plugin', **chain.slot(before[-1]), to=len(before)-1)
        assert chain.names() == before

        # Settings survive removal: value, On/Off and place.
        target = before[1]
        shown = chain.request('parameters', **chain.slot(target))['parameter_editor']['parameters']
        change = next(p for p in shown if not p['readonly'] and not p.get('options') and p['max']-p['min'] > 1)
        value = change['min']+(change['max']-change['min'])*.25
        chain.request('set-parameters', **chain.slot(target), values={change['id']: value})
        stored = {p['id']: p['value'] for p in chain.request('parameters', **chain.slot(target))['parameter_editor']['parameters']
                  if not p['readonly']}
        gaps.append(measured('Remove', lambda: chain.request('remove-plugin', **chain.slot(target))))
        state = chain.request()
        assert target not in [e['name'] for e in state['effects']] and state['removed'] == target
        gaps.append(measured('Restore', lambda: chain.request('undo-remove')))
        assert chain.names() == before and chain.request()['removed'] is None
        again = {p['id']: p['value'] for p in chain.request('parameters', **chain.slot(target))['parameter_editor']['parameters']
                 if not p['readonly']}
        assert all(abs(again[i]-v) < 1e-3*max(1, abs(v)) for i, v in stored.items()), (stored, again)
        for bad in (dict(slot=0, effect_id='wrong', to=1), dict(slot=9, effect_id='x', to=0),
                    dict(**chain.slot(before[0]), to=99)):
            try:
                chain.request('move-plugin', **bad)
            except RuntimeError:
                pass
            else:
                raise AssertionError(bad)
        assert chain.names() == before
        print('PASS: add, move, remove and restore keep order and settings', flush=True)

        # Off mutes the chain, bypass lets the sound through; both are saved.
        def flags(name):
            effect = next(e for e in chain.request()['effects'] if e['name'] == name)
            return effect['active'], effect['bypassed'], effect['enabled']

        def level():
            time.sleep(.5)
            heard()
            time.sleep(.5)
            return heard()[1]

        for name in before:
            assert flags(name) == (True, False, True), name
            chain.request('active', **chain.slot(name))
            assert flags(name) == (False, False, False) and level() < 1e-4, name
            chain.request('toggle', **chain.slot(name))
            assert flags(name) == (True, False, True) and level() > .01, name
            chain.request('bypass', **chain.slot(name))
            assert flags(name) == (True, True, False) and level() > .01, name
            chain.request('active', **chain.slot(name))
            chain.request('bypass', **chain.slot(name))
            assert flags(name) == (False, False, False) and level() < 1e-4, name
            chain.request('active', **chain.slot(name))
        chain.request('bypass', **chain.slot(target))
        chain.request('active', **chain.slot(before[-1]))
        chain.stop()
        chain.start()
        assert flags(target)[1] and not flags(before[-1])[0], chain.request()
        chain.request('bypass', **chain.slot(target))
        chain.request('active', **chain.slot(before[-1]))
        assert level() > .01
        print('PASS: Off mutes, bypass passes the sound, both return after a restart', flush=True)

        for name in ('Crash Playing', 'Crash Loading'):
            try:
                add(found['lv2', name])
            except (RuntimeError, OSError, ValueError):
                pass
            chain.process.wait(20)
            chain.start()
            state = chain.request()
            assert [e['name'] for e in state['effects']] == before and state['recovered'] == name, state
            time.sleep(.3)
            heard()
            time.sleep(.3)
            assert heard()[1] > .01
        chain.stop()
        chain.start()
        assert chain.names() == before and chain.request()['recovered'] is None
        print('PASS: a plug-in that stops Carla is left out and the chain returns', flush=True)

        # Every format reaches Carla: one plug-in each.
        for kind in ('ladspa', 'dssi', 'vst2', 'vst3', 'jsfx', 'sf2'):
            plugin = next((p for (f, n), p in found.items() if f == kind and n != 'ToneLib-GFX'), None)
            if plugin:
                add(plugin)
                chain.request('remove-plugin', **{k: chain.request()['effects'][-1][k2] for k, k2 in (('slot', 'slot'), ('effect_id', 'id'))})
                print('Loaded', kind, plugin['name'], flush=True)
        assert chain.names() == before

        if GFX.is_dir():
            gfx = found['vst3', 'ToneLib-GFX']
            gate = next((p for (f, n), p in found.items() if f == 'lv2' and 'gate' in n.lower() and p['audio_ins'] == 2), gain)
            while chain.names():
                effect = chain.request()['effects'][0]
                chain.request('remove-plugin', slot=effect['slot'], effect_id=effect['id'])
            add(gate)
            add(wanted[0])
            measured('Add ToneLib-GFX', lambda: add(gfx))
            measured('Move ToneLib-GFX', lambda: chain.request('move-plugin', **chain.slot('ToneLib-GFX'), to=1))
            state = chain.request()
            card = state['effects'][1]
            print('Chain:', chain.names(), 'window_only', card['window_only'], flush=True)
            assert card['name'] == 'ToneLib-GFX' and card['window_only'] and card['has_native_ui']
            chain.request('plugin-editor', **chain.slot('ToneLib-GFX'))
            wait(lambda: 'tonelib' in subprocess.run(['xwininfo', '-root', '-tree'], env=env, capture_output=True, text=True).stdout.lower(), 15, 'no GFX window')
            chain.request('remove-plugin', **chain.slot('ToneLib-GFX'))
            chain.request('undo-remove')
            chain.stop()
            chain.start()
            assert chain.names()[1] == 'ToneLib-GFX'
            # NAM models go through the C++ runtime the plug-in carries: from the
            # welcome page, the first models of the NAM tab onto the empty chain.
            chain.request('plugin-editor', **chain.slot('ToneLib-GFX'))
            time.sleep(5)
            mouse = Pointer(env, 'ToneLib-GFX')
            mouse.click(804, 517)
            mouse.click(870, 55)
            mouse.drag((829, 216), (363, 210))
            wait(lambda: chain.process.poll() is not None or 'NAM model prepared' in
                 (home/'carla.log').read_text(errors='replace'), 15, 'no NAM model')
            assert chain.process.poll() is None, 'NAM model stopped Carla'
            assert 'sampleRate=, ' not in (home/'carla.log').read_text(errors='replace')
            print('PASS: ToneLib GFX loads a NAM model', flush=True)
            print('PASS: ToneLib GFX plays inside a chain, with its window, and returns after a restart', flush=True)
        chain.stop()
        print(f'Longest silence while editing the chain: {max(gaps):.1f} ms', flush=True)
        assert max(gaps) < 60, gaps
    finally:
        for process in (chain and chain.process, probe, jack):
            if process and process.poll() is None:
                process.terminate()
                process.wait(10)
