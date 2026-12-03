"""PipeWire remains visible through the kit's stable PC bridge port names."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from desktop_audio import backend,bridge_label
from tonelib_inputs import routing_endpoints


class DesktopAudioTests(unittest.TestCase):
    def test_pipewire_pulse_compatibility_is_named_in_both_directions(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'pulse').mkdir();(root/'pulse/native').touch();(root/'pipewire-0').touch()
            self.assertEqual(backend(root),'pulse')
            self.assertEqual(bridge_label(root),'PipeWire')
            inputs=['FXKit_PC_in:out_1','FXKit_PC_in:out_2']
            outputs=['FXKit_PC_out:in_1','FXKit_PC_out:in_2']
            ports={name:dict(output=name in inputs,audio=True,connections=[]) for name in inputs+outputs}
            prefs={'direct_input':[inputs[1]],'direct_output':outputs}
            with patch.dict(os.environ,XDG_RUNTIME_DIR=folder),patch('device_settings.load',return_value=prefs):
                endpoints=routing_endpoints(ports)
            self.assertEqual([e['label'] for e in endpoints],['PipeWire · 1','PipeWire · 2','PipeWire'])
            self.assertEqual([e['ports'] for e in endpoints if e['selected']],[[inputs[1]],outputs])
    def test_native_pipewire_pulse_and_alsa_labels(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            self.assertEqual((backend(root),bridge_label(root)),('alsa','PC'))
            (root/'pipewire-0').touch()
            self.assertEqual((backend(root),bridge_label(root)),('pipewire','PipeWire'))
            (root/'pipewire-0').unlink();(root/'pulse').mkdir();(root/'pulse/native').touch()
            self.assertEqual((backend(root),bridge_label(root)),('pulse','PulseAudio'))
