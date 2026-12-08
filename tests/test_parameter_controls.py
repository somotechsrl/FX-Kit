"""Parameter edits are bounded, typed and checked against real readback."""
import sys,unittest
from collections import deque
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from parameter_controls import validate_changes,verify_changes,enqueue_effect

class Parameters(unittest.TestCase):
    def setUp(self):self.params=[dict(id='gain',name='Gain',min=0,max=100,step=1,value=50),dict(id='mode',name='Mode',options=[dict(value=0,label='A'),dict(value=1,label='B')],value=0)]
    def test_invalid_changes_never_become_writes(self):
        for changes in ({'gain':101},{'gain':float('nan')},{'gain':1.5},{'unknown':1},{'mode':2},{'gain':True}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):validate_changes(self.params,changes)
        self.assertEqual(validate_changes(self.params,{'gain':0})[0][1],0)
    def test_readback_must_match_requested_value(self):
        verify_changes(self.params,{'gain':50})
        with self.assertRaises(OSError):verify_changes(self.params,{'gain':51})

    def test_live_queue_coalesces_only_same_context(self):
        command=dict(op='set-parameters',patch=1,slot=2,effect_id='amp',device='zoom',values={'gain':10})
        pending=deque([command])
        enqueue_effect(pending,{**command,'values':{'gain':20,'mode':1}})
        self.assertEqual(len(pending),1)
        self.assertEqual(pending[0]['values'],{'gain':20,'mode':1})
        enqueue_effect(pending,{'op':'toggle'})
        enqueue_effect(pending,command)
        enqueue_effect(pending,{**command,'slot':3})
        self.assertEqual(len(pending),4)
        with self.assertRaises(ValueError):enqueue_effect(pending,{'op':'toggle'},limit=4)

    def test_float32_step_reaches_guitarix_threshold(self):
        from guitarix_control import wire_value
        parameter=dict(value=-6,step=.1,rpc_integer=False)
        wire=wire_value(parameter,-5.9)
        self.assertGreaterEqual(abs(wire+6),.1)
        self.assertAlmostEqual(wire,-5.9,places=5)
        self.assertEqual(wire_value(dict(rpc_integer=True),1),1)

    def test_stereo_pan_mapping_and_inverse(self):
        from controls import loop_pan_positions,loop_pan_value
        for value,positions in [(-100,(0,0)),(-50,(0,.5)),(0,(0,1)),(50,(.5,1)),(100,(1,1))]:
            self.assertEqual(loop_pan_positions(value),positions)
            self.assertEqual(loop_pan_value(dict(zip(('pan_1','pan_2'),positions))),value)
        for value in (True,None,float('nan'),101):
            with self.assertRaises(ValueError):loop_pan_positions(value)
