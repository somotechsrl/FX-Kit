"""An Ardour source must never reopen Pocket Master's USB audio paths."""
import importlib.util,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'runtime'))
spec=importlib.util.spec_from_file_location('sonic_routing',ROOT/'apps/sonicmaster-kit/bin/routing.py')
routing=importlib.util.module_from_spec(spec);spec.loader.exec_module(routing)

class AudioPolicy(unittest.TestCase):
    def test_ardour_sources_replace_both_usb_directions(self):
        graph={}
        def port(name,output=False,connections=()):graph[name]={'output':output,'connections':list(connections)}
        for number in (1,2):
            port(f'A100_in:capture_{number}',True)
            port(f'ardour:Guitar/audio_in {number}',connections=[f'A100_in:capture_{number}'])
            port(f'PocketMaster_in:capture_{number}',True)
            port(f'PocketMaster_out:playback_{number}')
            port(f'SonicMaster_Looper:common_in_{number}',connections=[f'PocketMaster_in:capture_{number}'])
            port(f'SonicMaster_Looper:common_out_{number}',True,[f'PocketMaster_out:playback_{number}'])
            port(f'ardour:TSMA-Kit/audio_in {number}')
        previous=routing.load_controls
        try:
            routing.load_controls=lambda:{'solo':'ardour:Guitar'}
            added,removed=routing.plan(graph,ardour=True)
        finally:routing.load_controls=previous
        for number in (1,2):
            self.assertIn((f'A100_in:capture_{number}',f'SonicMaster_Looper:common_in_{number}'),added)
            self.assertIn((f'SonicMaster_Looper:common_out_{number}',f'ardour:TSMA-Kit/audio_in {number}'),added)
            self.assertIn((f'PocketMaster_in:capture_{number}',f'SonicMaster_Looper:common_in_{number}'),removed)
            self.assertIn((f'SonicMaster_Looper:common_out_{number}',f'PocketMaster_out:playback_{number}'),removed)
        self.assertFalse(any('PocketMaster_' in a+b for a,b in added))

if __name__=='__main__':unittest.main()
