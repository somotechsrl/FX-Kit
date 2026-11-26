"""Sample-continuous scene concatenation and tempo-aware clock boundaries."""
import sys,unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from scene_program import SceneProgram


class Timeline(unittest.TestCase):
    def test_continuous_samples_repeats_intro_and_clock(self):
        a=dict(audio=(np.ones((100,2),dtype='<f4'),np.full((20,2),3,dtype='<f4')),selection=dict(tempo=104,bars=1,intro=1),meter=4,repeats=2,db=0)
        b=dict(audio=(np.full((60,2),2,dtype='<f4'),np.zeros((0,2),dtype='<f4')),selection=dict(tempo=120,bars=1,intro=0),meter=4,repeats=3,db=0)
        program=SceneProgram([a,b]);chunks=[];frame=0
        while True:
            chunk=program.chunk(frame,37)
            if chunk is None:break
            chunks.append(chunk);frame+=len(chunk)
        audio=np.concatenate(chunks)
        np.testing.assert_array_equal(audio[:20],3)
        np.testing.assert_array_equal(audio[20:220],1)
        np.testing.assert_array_equal(audio[220:],2)
        self.assertEqual(frame,400)
        self.assertEqual(program.position(219)[:2],(0,2))
        self.assertEqual(program.position(220)[:2],(1,1))
        self.assertEqual(program.frame_at_tick(96),20)
        self.assertEqual(program.frame_at_tick(288),220)
        self.assertEqual(program.frame_at_tick(576),400)
        self.assertEqual(program.tick_at_frame(220),288)
        events=[];program.on_boundary=lambda i,phase:events.append((i,phase))
        for tick in range(577):program.dispatch(tick)
        self.assertEqual(events,[(0,'intro'),(0,'groove'),(1,'groove'),(2,'end')])
        program.freeze(150)
        np.testing.assert_array_equal(program.chunk(500),1)  # stopping fades the current scene, never the next one

    def test_loop_intros_only_on_first_pass_with_variable_tempo_and_meter(self):
        a=dict(audio=(np.ones((100,2),dtype='<f4'),np.full((20,2),3,dtype='<f4')),selection=dict(tempo=104,bars=1,intro=1),meter=4,repeats=2,db=0)
        b=dict(audio=(np.full((60,2),2,dtype='<f4'),np.full((30,2),4,dtype='<f4')),selection=dict(tempo=120,bars=1,intro=2),meter=3,repeats=3,db=0)
        program=SceneProgram([a,b],lead=5,loop=True)
        chunks=[];frame=0
        while frame<1195:
            chunk=program.chunk(frame,min(37,1195-frame));self.assertIsNotNone(chunk)
            chunks.append(chunk);frame+=len(chunk)
        audio=np.concatenate(chunks)
        expected=np.concatenate([np.zeros((5,2)),np.full((20,2),3),np.ones((200,2)),np.full((30,2),4),np.full((180,2),2)]+[np.ones((200,2)),np.full((180,2),2)]*2)
        np.testing.assert_array_equal(audio,expected)
        self.assertEqual(program.position(435)[:2],(0,1))
        self.assertEqual(program.position(635)[:2],(1,1))
        self.assertEqual(program.position(815)[:2],(0,1))
        self.assertEqual(program.locate(435)[1],25)
        for tick in (0,96,288,432,648,840,1056,1248,1464,2000):
            self.assertAlmostEqual(program.tick_at_frame(program.frame_at_tick(tick)),tick)
        events=[];program.on_boundary=lambda i,phase:events.append((i,phase))
        for tick in range(1465):program.dispatch(tick)
        self.assertFalse(program.stopped)
        self.assertEqual(events,[(0,'intro'),(0,'groove'),(1,'intro'),(1,'groove')]+[(0,'groove'),(1,'groove')]*2+[(0,'groove')])
        program.freeze(700)
        np.testing.assert_array_equal(program.chunk(820),2)

    def test_single_scene_skips_intro_on_every_later_pass(self):
        scene=dict(audio=(np.ones((100,2),dtype='<f4'),np.full((20,2),3,dtype='<f4')),selection=dict(tempo=104,bars=1,intro=1),meter=4,repeats=1,db=0)
        program=SceneProgram([scene],loop=True)
        for frame in (120,220,1020):
            self.assertEqual(program.locate(frame),(0,20))
            np.testing.assert_array_equal(program.chunk(frame),1)
            self.assertAlmostEqual(program.frame_at_tick(program.tick_at_frame(frame)),frame)

    def test_clock_during_startup_lead_without_intro(self):
        scene=dict(audio=(np.ones((100,2),dtype='<f4'),np.zeros((0,2),dtype='<f4')),selection=dict(tempo=120,bars=1,intro=0),meter=4,repeats=1,db=0)
        program=SceneProgram([scene],lead=5,loop=True)
        for tick in (-4,-1,0):
            self.assertAlmostEqual(program.tick_at_frame(program.frame_at_tick(tick)),tick)

    def test_recording_twice_drum_phrase_is_not_cut_in_half(self):
        phrase=round(44100*16*60/104)
        a=dict(audio=(np.ones((phrase,2),dtype='<f4'),np.zeros((0,2),dtype='<f4')),
               selection=dict(tempo=104,bars=4,intro=0),meter=4,repeats=2,db=0,
               loop_seconds=[18.463563,18.455,0,0],boundary_tolerance_seconds=512/48000)
        b=dict(audio=(np.ones((100,2),dtype='<f4'),np.zeros((0,2),dtype='<f4')),
               selection=dict(tempo=120,bars=1,intro=0),meter=4,repeats=1,db=0)
        program=SceneProgram([a,b])
        self.assertEqual(program.scenes[0]['phrases_per_cycle'],2)
        self.assertEqual(program.starts[1],phrase*4)
        self.assertEqual(program.position(phrase)[:2],(0,1))
        self.assertEqual(program.position(phrase*2)[:2],(0,2))
        self.assertEqual(program.position(phrase*4-1)[:2],(0,2))
        self.assertEqual(program.position(phrase*4)[:2],(1,1))
        self.assertEqual(program.frame_at_tick(384*4),phrase*4)

if __name__=='__main__':unittest.main()
