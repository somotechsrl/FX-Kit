"""Long fill cadences must preserve the groove and the post-fill crash."""
import gzip,json,sys,unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'runtime'))
from drum_patterns import notes_for_fill


class FillCadence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with gzip.open(ROOT/'apps/tonelib-kit/data/drums/patterns.json.gz','rt') as source:
            cls.patterns=json.load(source)

    def test_new_intervals_match_canonical_fill_rules_for_every_groove(self):
        for pattern in self.patterns:
            meter=pattern['meter'];division=pattern['stepsPerBeat']
            for interval in (12,16):
                with self.subTest(pattern=pattern['id'],interval=interval):
                    expected={(beat,midi):velocity for beat,midi,velocity in pattern['variants']['0']}
                    for end_bar in range(interval,33,interval):
                        end=end_bar*meter
                        for key in list(expected):
                            if end-1<=key[0]<end and key[1] in (38,42,46,51,53):del expected[key]
                        for step in range(division):
                            midi=(38,38,45,41)[min(3,step*4//division)]
                            expected[round(end-1+step/division,6),midi]=round(.48+.1*step,4)
                        if end_bar<32:expected.setdefault((end,49),.78)
                    expected=[[beat,midi,velocity] for (beat,midi),velocity in sorted(expected.items())]
                    self.assertEqual(notes_for_fill(pattern,interval),expected)

    def test_rock_fill_and_crash_timing(self):
        pattern=next(p for p in self.patterns if p['id']=='rock-pocket')
        for interval,crashes in ((12,[48,96]),(16,[64])):
            notes=notes_for_fill(pattern,interval)
            self.assertEqual([beat for beat,midi,_ in notes if midi==49],crashes)
            self.assertFalse(any(midi in (41,45) and beat<(interval-1)*4 for beat,midi,_ in notes))

    def test_existing_variants_are_preserved_exactly(self):
        for pattern in self.patterns:
            for interval in (0,2,4,8):
                self.assertEqual(notes_for_fill(pattern,interval),pattern['variants'][str(interval)])
