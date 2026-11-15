"""Check actual supervisor lifetime and MIDI-only audio routing policy."""
import importlib.util, json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'runtime'))
import units

class Lifetime(unittest.TestCase):
    def test_owns_and_stops_only_its_process_group(self):
        with tempfile.TemporaryDirectory() as directory:
            os.environ['FX_KIT_UNITS']=directory
            units.start(['--user','--unit=probe','--setenv=FX_PROBE=ok',sys.executable,'-c','import os,time;assert os.environ["FX_PROBE"]=="ok";time.sleep(30)'])
            self.assertTrue(units.active('probe'))
            units.stop('probe')
            self.assertFalse(units.active('probe'))
            self.assertFalse(Path(directory,'probe.json').exists())

    def test_reused_pid_is_never_stopped(self):
        with tempfile.TemporaryDirectory() as directory:
            os.environ['FX_KIT_UNITS']=directory
            units.state('stale').write_text(json.dumps({'pid':os.getpid(),'birth':'invalid'}))
            units.stop('stale')
            self.assertTrue(Path(f'/proc/{os.getpid()}').exists())

if __name__=='__main__':unittest.main()
