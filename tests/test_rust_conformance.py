"""Differential checks against the stable runtime: no JACK, MIDI or personal data.

Build `cargo build -p fx-kit-rust` first. Python is only the test oracle; the
new production binaries do not import or embed it.
"""
import json
from pathlib import Path
import random
import struct
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'runtime'))
import controls
import multi_loop
import osc
import pocket_protocol as pocket

BINARY = ROOT / 'target/debug/fx-kit-rust'


@unittest.skipUnless(BINARY.is_file(), 'Build the Rust migration CLI first')
class RustConformance(unittest.TestCase):
    def run_vectors(self, requests):
        completed = subprocess.run([str(BINARY), 'conformance'],
            input=''.join(json.dumps(r) + '\n' for r in requests),
            text=True, capture_output=True, check=True, timeout=30)
        results = [json.loads(line) for line in completed.stdout.splitlines()]
        self.assertEqual(len(results), len(requests))
        return results

    def test_gfx_assignments_match_packaged_native_presets(self):
        import gfx_bindings
        requests,expected=[],[]
        for path in sorted((ROOT/'apps/tonelib-kit/config/Gadwin/Shared/presets_4.0').glob('*.tlgfx')):
            requests.append(dict(op='gfx-preset',data=list(path.read_bytes())))
            expected.append(gfx_bindings.preset_bindings(path))
        self.assertTrue(requests)
        self.assertEqual(self.run_vectors(requests),expected)
        path=ROOT/'apps/tonelib-kit/config/Gadwin/ToneLib GFX/_app.cfg'
        self.assertEqual(self.run_vectors([dict(op='gfx-midi',xml=path.read_text())]),[{str(k):list(v) for k,v in gfx_bindings.midi_bindings(path).items()}])

    def test_pocket_packets_match_reference_byte_for_byte(self):
        rng = random.Random(51711)
        requests, expected = [], []
        for length in range(256):
            for _ in range(3):
                payload = [rng.randrange(256) for _ in range(length)]
                requests.append(dict(op='pocket-build', payload=payload))
                expected.append(pocket.build(payload))
        for index in range(100):
            requests.append(dict(op='pocket-select', index=index))
            expected.append(pocket.select_preset(index))
        for value in range(101):
            requests.append(dict(op='pocket-volume', value=value))
            expected.append(pocket.preset_volume(value))
        for module in range(10):
            for algorithm in range(8):
                for value in (-100, -.1234, 0, .654321, 99.999):
                    requests.append(dict(op='pocket-param', module=module, algorithm=algorithm, value=value))
                    expected.append(pocket.set_param(module, algorithm, value))
        self.assertEqual(self.run_vectors(requests), expected)

    def test_zoom_patches_match_reference_bit_fields_and_crc(self):
        from test_zoom_control import patch_reply
        from zoom_control import decode_patch
        requests, expected = [], []
        rng = random.Random(916)
        for _ in range(100):
            values = [rng.randrange(1 << width) for width in (12,12,12,12,12,8,8,8,12,12,12,12)]
            data = patch_reply(bool(rng.randrange(2)), values=values)
            requests.append(dict(op='zoom-decode', data=list(data)))
            expected.append(decode_patch(data, 9))
        self.assertEqual(self.run_vectors(requests), expected)

    def test_context_commands_and_holds_match_all_available_contexts(self):
        config = json.loads((ROOT / 'apps/tlzoom-kit/config/kit.json').read_text())
        requests, expected = [], []
        for selected in [0, 1, 2, 3, 4, 'drums', 'editor', 'routing']:
            for action in ['next', 'previous', 'record', 'record_play', 'record_in_place',
                    'overdub', 'pause', 'undo', 'clear', 'save', 'patch_previous', 'channel_mute',
                    'effect_previous', 'post-fx-toggle', 'loop-record-toggle',
                    'master:start', 'master:pause', 'master:stop', 'master:stop-now', 'master:sync-toggle', 'pause_toggle', 'stop', 'stop_fade', 'drums:start',
                    'drums:stop', 'drums:pause', 'drums:fill', 'drums:sync-toggle', 'master-hold', 'master-resume',
                    'master-pause', '{"action":"master-stop"}',
                    '{"action":"loop-pan","pan":-50}', '{"action":"editor-control"}',
                    '{"token":"test-only"}', '{"token":0}', '{"token":false}', '{"token":null}',
                    '{"token":[]}', '{"token":{}}', '{"token":""}', 'select:routing', 'select:4', 'select:5']:
                selection = multi_loop.Selection(config['instances'], config['chocolate_contexts'],
                    config['chocolate_bindings'], config['chocolate_hold_bindings'],
                    post_fx=config['looper_post_fx'])
                selection.selected = selected
                commands = selection.dispatch(action)
                expected.append(dict(selected=selection.selected,
                    commands=[dict(target=t, action=a) for t, a in commands],
                    holds={str(k): v for k, v in selection.long_actions().items()}))
                requests.append(dict(op='dispatch', config=config, selected=selected, action=action))
        for request, actual, reference in zip(requests, self.run_vectors(requests), expected):
            self.assertEqual(actual, reference, request)

    def test_all_eight_gesture_labels_match(self):
        from context_legend import gesture_bindings
        config = json.loads((ROOT / 'apps/tlzoom-kit/config/kit.json').read_text())
        requests, expected = [], []
        for context in [0,1,2,3,4,'drums','routing','editor']:
            selection = multi_loop.Selection(config['instances'], config['chocolate_contexts'],
                config['chocolate_bindings'], config['chocolate_hold_bindings'], post_fx=True)
            selection.selected = context
            requests.append(dict(op='gestures', config=config, selected=context))
            expected.append(gesture_bindings(selection))
        self.assertEqual(self.run_vectors(requests), expected)

    def test_every_transport_transition_matches(self):
        requests, expected = [], []
        for state in range(-1, 21):
            for length in (0, .25, 27.12345):
                for action in ('record', 'record_play', 'restart', 'overdub', 'pause', 'clear', 'invalid'):
                    commands, next_state, save = controls.transition(action, state, length)
                    requests.append(dict(op='transition', action=action, state=state, length=length))
                    expected.append(dict(commands=commands, state=next_state, save=save))
        self.assertEqual(self.run_vectors(requests), expected)

    def test_osc_decoding_matches_wire_numbers(self):
        rng = random.Random(9124)
        requests, expected = [], []
        for n in range(100):
            data = osc.encode('/sl/0/set', 'loop_len', n, rng.random() * 300)
            path, args = osc.decode(data)
            requests.append(dict(op='osc-decode', data=list(data)))
            expected.append((path, args))
        for actual, (path, args) in zip(self.run_vectors(requests), expected):
            self.assertEqual(actual['path'], path)
            self.assertEqual(actual['args'][:2], args[:2])
            self.assertAlmostEqual(actual['args'][2], args[2], delta=3e-5)


if __name__ == '__main__':
    unittest.main()
