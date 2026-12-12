"""Position interpolation remains smooth and bounded by audio telemetry."""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from loop_progress import LoopProgress, record_waiting, record_wait_notice


class LoopProgressTests(unittest.TestCase):
    def test_record_wait_covers_intro_sync_and_direct_arming_until_recording(self):
        for flags in ({'state': 1}, {'state': 0, 'intro_pending': True},
                      {'state': 4, 'record_pending': True}):
            loop = dict(ready=True, **flags)
            self.assertTrue(record_waiting(loop))
            for actual in (2, 3, 5):
                self.assertFalse(record_waiting(dict(loop, state=actual)))
            self.assertFalse(record_waiting(dict(loop, ready=False)))
        for actual in (0, 4, 14):
            self.assertFalse(record_waiting(dict(ready=True, state=actual)))

    def test_shared_notice_names_only_waiting_loops_and_clears_after_cancel(self):
        waiting = dict(ready=True, state=0, intro_pending=True)
        playing = dict(ready=True, state=4)
        self.assertEqual(record_wait_notice([playing, waiting, waiting]),
                         'Loop 2, Loop 3 · attesa Sync')
        self.assertEqual(record_wait_notice([playing, dict(waiting, intro_pending=False)]), '')

    def test_jitter_duplicates_and_wrap_keep_forward_frame_motion(self):
        progress=LoopProgress()
        duration=2.
        progress.update(.9,duration,True,0.)
        previous=progress.value
        for frame in range(1,241):
            now=frame/60
            if frame%6==0:
                # Two independent 10 Hz polls can repeat a sample, then skip one.
                lag=.1 if frame%18==0 else .02 if frame%12==0 else 0.
                fraction=(.9+(now-lag)/duration)%1.
                progress.update(fraction,duration,True,now)
            value=progress.advance(now)
            step=(value-previous)%1.
            self.assertGreater(step,0.)
            self.assertLess(step,.014)
            error=(value-(.9+now/duration)+.5)%1.-.5
            self.assertLess(abs(error)*duration,.11)
            previous=value

    def test_stop_restart_and_recording_are_immediate(self):
        progress=LoopProgress()
        progress.update(.4,8.,True,0.)
        progress.advance(.1)
        progress.update(.4125,8.,False,.1)
        self.assertEqual(progress.advance(1.),.4125)
        progress.update(0.,8.,True,1.)
        self.assertEqual(progress.value,0.)
        self.assertAlmostEqual(progress.advance(1.1),.0125)
        progress.update(1.,1.,False,2.)
        self.assertEqual(progress.advance(3.),1.)

    def test_stale_or_duplicate_telemetry_cannot_run_indefinitely(self):
        progress=LoopProgress()
        progress.update(.2,4.,True,0.)
        for index in range(1,11):
            progress.update(.2,4.,True,index/10)
        self.assertFalse(progress.moving(1.))
        self.assertAlmostEqual(progress.advance(2.),.275)
        progress.update(.7,4.,True,2.)
        self.assertTrue(progress.moving(2.))
        self.assertEqual(progress.value,.7)

    def test_duration_change_and_seek_snap_to_new_audio_position(self):
        progress=LoopProgress()
        progress.update(.1,8.,True,0.)
        progress.update(.6,8.,True,.1)
        self.assertEqual(progress.value,.6)
        progress.update(.2,4.,True,.2)
        self.assertEqual(progress.value,.2)


if __name__=='__main__':unittest.main()
