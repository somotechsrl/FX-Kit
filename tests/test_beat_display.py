import unittest
from transport_clock import beat_clock

class BeatClockTests(unittest.TestCase):
    def test_audio_position_drives_bar_beat_phase_and_progress(self):
        state=beat_clock(2.75,8,120,4,True)
        self.assertEqual((state['bar'],state['beat'],state['meter']),(2,2,4))
        self.assertEqual(state['phase'],.5);self.assertEqual(state['fraction'],2.75/8)
        self.assertTrue(state['running'])
    def test_five_bar_phrase_is_independent_from_four_beat_meter(self):
        state=beat_clock(4.49,7.5,160,4,True)
        self.assertEqual((state['bar'],state['bars'],state['beat'],state['meter']),(3,5,4,4))
        self.assertEqual(beat_clock(0,7.50001,160,4)['bars'],5)
        self.assertEqual(beat_clock(0,7.6,160,4,bars=5)['bars'],5)
    def test_meter_pause_and_end_of_count_in(self):
        state=beat_clock(2,6,90,3,False)
        self.assertEqual((state['bar'],state['beat']),(2,1));self.assertFalse(state['running'])
        end=beat_clock(2,2,120,4,True)
        self.assertEqual((end['bar'],end['beat']),(1,4))
        self.assertEqual(beat_clock(2,6,90,3,False),state)
    def test_stopped_or_invalid_transport_has_no_fictitious_beat(self):
        for position,duration in ((0,0),(float('nan'),8),(0,float('inf'))):
            state=beat_clock(position,duration,120,4,True)
            self.assertIsNone(state['beat']);self.assertFalse(state['running'])

if __name__=='__main__':unittest.main()
