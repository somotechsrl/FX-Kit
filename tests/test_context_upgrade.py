"""Upgrade context parameters without replacing recordings or user audio ports."""
import json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
import entry

class ContextUpgrade(unittest.TestCase):
    def test_three_loop_upgrade_preserves_all_recordings(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory)/'bundle';home=Path(directory)/'home';app='triple-looper-kit'
            source=base/'apps'/app/'config';source.mkdir(parents=True)
            defaults=dict(instances=3,looper_columns=2,chocolate_contexts=['drums','routing'],
                          chocolate_bindings={'drums':{'pause':'drums:toggle'}},
                          chocolate_hold_bindings={'editor':{'record_play':'patch_previous'}},
                          effect_control={'backend':'zoom-g-series','device_id':110})
            (source/'kit.json').write_text(json.dumps(defaults))
            root=home/'.local/share/fx-kit'/app/'kit'
            (root/'config').mkdir(parents=True);(root/'state').mkdir()
            (root/'config/kit.json').write_text(json.dumps(dict(instances=4,osc_port=23456)))
            recording=root/'state/looper-4.slsess_loop_00.wav';recording.write_bytes(b'preserved audio')
            with patch.object(entry,'BASE',base),patch.object(Path,'home',return_value=home):
                entry.prepare(app)
            actual=json.loads((root/'config/kit.json').read_text())
            self.assertEqual(actual['instances'],3)
            self.assertEqual(actual['osc_port'],23456)
            self.assertEqual(actual['chocolate_contexts'],defaults['chocolate_contexts'])
            self.assertEqual(actual['chocolate_bindings'],defaults['chocolate_bindings'])
            self.assertEqual(actual['chocolate_hold_bindings'],defaults['chocolate_hold_bindings'])
            self.assertEqual(actual['effect_control'],defaults['effect_control'])
            self.assertEqual(recording.read_bytes(),b'preserved audio')

if __name__=='__main__':unittest.main()
