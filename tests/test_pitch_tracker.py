import math,unittest
import numpy as np
from pitch_tracker import detect_pitch,note_for,PitchTracker

RATE=48000

def tone(frequency,amplitude=.1):
    t=np.arange(8192)/RATE
    return amplitude*(np.sin(2*np.pi*frequency*t)+.35*np.sin(4*np.pi*frequency*t)+.15*np.sin(6*np.pi*frequency*t))

class PitchTests(unittest.TestCase):
    def test_guitar_bass_and_detuned_notes(self):
        for frequency in (41.2034,55.,82.4069,110.,146.8324,220.,329.6276,440.,659.2551,880.,1100.):
            with self.subTest(frequency=frequency):
                result=detect_pitch(tone(frequency),RATE)
                self.assertIsNotNone(result)
                self.assertLess(abs(1200*math.log2(result['frequency']/frequency)),1.)
        self.assertEqual((note_for(440.)['note'],note_for(440.)['octave']),('A',4))
        self.assertAlmostEqual(note_for(440*2**(17/1200))['cents'],17.)
    def test_silence_noise_and_short_buffers_do_not_report_a_note(self):
        for data in (np.zeros(8192),np.random.default_rng(1).normal(0,.02,8192),np.ones(20),np.full(8192,np.nan)):
            self.assertIsNone(detect_pitch(data,RATE))
    def test_decay_is_held_briefly_without_showing_stale_notes(self):
        tracker=PitchTracker();first=tracker.update(tone(110),RATE,0.)
        self.assertEqual(first['note'],'A');self.assertEqual(first['octave'],2)
        held=tracker.update(np.zeros(8192),RATE,.2)
        self.assertTrue(held['held']);self.assertEqual(held['frequency'],first['frequency'])
        self.assertIsNone(tracker.update(np.zeros(8192),RATE,.6))
        self.assertEqual(tracker.update(tone(329.6276),RATE,.7)['note'],'E')
    def test_real_note_change_resets_smoothing_immediately(self):
        tracker=PitchTracker()
        for now in (0.,.08,.16):tracker.update(tone(110),RATE,now)
        self.assertEqual(tracker.update(tone(440),RATE,.24)['octave'],4)

if __name__=='__main__':unittest.main()
