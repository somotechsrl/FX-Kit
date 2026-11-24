"""Mute ownership and audio routing must agree, including the selected dry source."""
import sys,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from midimix import InputSoloMute,set_track_mute
from tonelib_inputs import load_controls,save_controls,update_controls,tonelib_inputs

class MixerControls(unittest.TestCase):
    def test_mute_preserves_solo_and_source_selection_preserves_mute(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'controls.json'
            save_controls({'solo':'ardour:Guitar'},path)
            update_controls({'muted_tracks':['Guitar']},path)
            update_controls({'solo':'ardour:Mic'},path)
            self.assertEqual(load_controls(path),{'solo':'ardour:Mic','muted_tracks':['Guitar']})

    def test_selected_input_user_mute_is_independent_from_automatic_dry_mute(self):
        names=Mock(rows={1:'Guitar',2:'Mic'},mutes={1:False,2:False})
        owner=InputSoloMute(names)
        owner.update('ardour:Guitar',True)
        self.assertTrue(names.mutes[1])
        self.assertFalse(owner.logical_mute('Guitar',True))
        self.assertTrue(set_track_mute(names,owner,{'strip':1,'name':'Guitar','mute':True}))
        owner.restore()
        self.assertTrue(names.mutes[1])
        owner.update('ardour:Guitar',True)
        self.assertTrue(set_track_mute(names,owner,{'strip':1,'name':'Guitar','mute':False}))
        owner.restore()
        self.assertFalse(names.mutes[1])
        self.assertEqual(names.send.call_args.args,('/strip/mute',1,0))

    def test_native_mute_and_bank_identity_validation(self):
        names=Mock(rows={9:'Guitar'},mutes={9:False});owner=InputSoloMute(names)
        self.assertFalse(set_track_mute(names,owner,{'strip':9,'name':'Old bank','mute':True}))
        self.assertFalse(set_track_mute(names,owner,{'strip':9,'name':'Guitar','mute':'false'}))
        names.send.assert_not_called()
        self.assertTrue(set_track_mute(names,owner,{'strip':9,'name':'Guitar','mute':True}))
        names.send.assert_called_once_with('/strip/mute',9,1)

    def test_mute_blocks_mirrored_input_without_affecting_other_sources(self):
        graph={'ardour:Guitar/audio_in 1':{'output':False,'connections':['Hardware:capture_1']},
               'Hardware:capture_1':{'output':True,'connections':[]}}
        with patch.dict('os.environ',{'FX_KIT_APP':'tlzoom-kit'}):
            self.assertEqual(tonelib_inputs(graph,controls={'solo':'ardour:Guitar','muted_tracks':['Guitar']}),[set(),set()])
            self.assertEqual(tonelib_inputs(graph,controls={'solo':'ardour:Guitar','muted_tracks':['Mic']}),[{'Hardware:capture_1'},{'Hardware:capture_1'}])

if __name__=='__main__':unittest.main()
