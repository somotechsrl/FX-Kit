"""The MIDI grid must follow the audible timeline after clock-rate corrections."""
import sys,threading,types,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
import looper_sync as sync

class ClockTimeline(unittest.TestCase):
 def test_audio_clock_correction_does_not_accumulate_midi_phase_error(self):
  second=1_000_000_000
  class Clock:
   now=0
   def get_time(self):return self.now
   def new_single_shot_id(self,at):return at
  clock=Clock()
  class Pipeline:
   def get_state(self,timeout):return None,1,None
   def get_clock(self):return clock
   def query_position(self,kind):
    # A 400 ppm sink calibration begins after a minute of otherwise steady audio.
    return True,round(clock.now+max(0,clock.now-60*second)*.0004)
  pipeline=Pipeline();errors=[]
  worker=sync.DrumClock.__new__(sync.DrumClock)
  worker.player=types.SimpleNamespace(record_intro=False,clock_resuming=False)
  worker.pipeline=pipeline;worker.realign=None;worker.lead_ns=0
  worker.grid=sync.TickGrid(types.SimpleNamespace(playing_selection=dict(bars=4,intro=0),pcm=range(264600),_intro_frames=0,_start_offset=0),4)
  worker.cancel=threading.Event();worker.lock=threading.Lock();worker.wait_id=None;worker.bar_actions=[];worker.targets=[{}];worker.error=''
  def emit(target,message):
   tick=len(errors);position=pipeline.query_position(1)[1]
   errors.append((position-tick*second/64)/second)
   if position>=125*second:worker.cancel.set()
  worker.seq=types.SimpleNamespace(send_clock=emit,close=lambda:None)
  def wait(at):clock.now=max(clock.now,at);return 0,0
  gst=types.SimpleNamespace(SECOND=second,State=types.SimpleNamespace(PLAYING=1),Format=types.SimpleNamespace(TIME=1),Clock=types.SimpleNamespace(id_wait=wait,id_unschedule=lambda _:None),ClockReturn=types.SimpleNamespace(OK=0,EARLY=1))
  with patch.dict(sys.modules,{'gi.repository':types.SimpleNamespace(Gst=gst)}),patch.object(sync,'_gst',types.SimpleNamespace(gst_clock_id_unref=lambda _:None)):
   worker.run()
  self.assertEqual(worker.error,'')
  self.assertGreater(len(errors),7500)
  self.assertLess(max(map(abs,errors)),.001)

if __name__=='__main__':unittest.main()
