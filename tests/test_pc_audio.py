"""Choose the desktop backend and preserve existing native JACK hardware ownership."""
import os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,MagicMock
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
from pc_audio import backend,main

class PCAudio(unittest.TestCase):
    def test_backend_follows_available_desktop_services(self):
        with tempfile.TemporaryDirectory() as folder:
            runtime=Path(folder);self.assertEqual(backend(runtime),'alsa')
            (runtime/'pipewire-0').touch();self.assertEqual(backend(runtime),'pipewire')
            (runtime/'pulse').mkdir();(runtime/'pulse/native').touch();self.assertEqual(backend(runtime),'pulse')
    def test_native_jack_hardware_is_reused_without_opening_alsa_again(self):
        graph=MagicMock();graph.read.return_value={'system:playback_1':{},'system:playback_2':{}}
        with patch.dict(os.environ,FX_KIT_ROOT=str(ROOT/'apps/tlzoom-kit')),patch('pc_audio.backend',return_value='alsa'),patch('jack_graph.JackGraph',return_value=graph),patch('pc_audio.Gst.parse_launch') as pipeline:
            main();pipeline.assert_not_called();graph.close.assert_called_once()
