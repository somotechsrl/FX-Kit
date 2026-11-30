"""Chocolate gestures across recording, dub, stopped and empty loop states."""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from controls import transition

class ChocolateControls(unittest.TestCase):
 def test_record_starts_and_finishes(self):
  self.assertEqual(transition('record_play',0,0),(['record'],2,False))
  self.assertEqual(transition('record_play',2,4),(['record'],4,True))
  for state in (4,14):
   self.assertEqual(transition('record_play',state,4),(['trigger'],4,False))
  self.assertEqual(transition('record_play',5,4),(['overdub','trigger'],4,True))
 def test_explicit_record_can_replace_existing_audio(self):
  self.assertEqual(transition('record',14,4),(['pause_off','mute_off','record'],2,False))
 def test_dub_toggles_and_requires_recorded_loop(self):
  self.assertEqual(transition('overdub',0,0),([],0,False))
  self.assertEqual(transition('overdub',4,4),(['pause_off','mute_off','overdub'],5,False))
  self.assertEqual(transition('overdub',5,4),(['overdub'],4,True))
  self.assertEqual(transition('overdub',2,4),(['overdub'],5,False))
 def test_stop_finishes_recording_or_dub_and_restart_triggers_beginning(self):
  self.assertEqual(transition('pause',4,4),(['pause_on'],14,True))
  self.assertEqual(transition('pause',2,4),(['record','pause_on'],14,True))
  self.assertEqual(transition('pause',5,4),(['overdub','pause_on'],14,True))
  self.assertEqual(transition('pause',14,4),(['trigger'],4,False))
  self.assertEqual(transition('pause',0,0),([],0,False))
 def test_clear_leaves_empty_loop_in_all_states(self):
  for state in (0,2,3,4,5,14):
   commands,new_state,save=transition('clear',state,4)
   self.assertEqual(commands[-1],'undo_all');self.assertEqual(new_state,0);self.assertTrue(save)
if __name__=='__main__':unittest.main()
