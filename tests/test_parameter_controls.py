"""Parameter edits are bounded, typed and checked against real readback."""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from parameter_controls import validate_changes,verify_changes

class Parameters(unittest.TestCase):
    def setUp(self):self.params=[dict(id='gain',name='Gain',min=0,max=100,step=1,value=50),dict(id='mode',name='Mode',options=[dict(value=0,label='A'),dict(value=1,label='B')],value=0)]
    def test_invalid_changes_never_become_writes(self):
        for changes in ({'gain':101},{'gain':float('nan')},{'gain':1.5},{'unknown':1},{'mode':2},{'gain':True}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):validate_changes(self.params,changes)
        self.assertEqual(validate_changes(self.params,{'gain':0})[0][1],0)
    def test_readback_must_match_requested_value(self):
        verify_changes(self.params,{'gain':50})
        with self.assertRaises(OSError):verify_changes(self.params,{'gain':51})
