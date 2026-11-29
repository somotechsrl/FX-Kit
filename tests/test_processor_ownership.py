"""Parked engines must be owned by a live process with the same birth stamp."""
import json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from processor_ownership import register,owned_editors

class ProcessorOwnership(unittest.TestCase):
 def test_live_owner_and_reused_pid(self):
  editor=dict(inputs=['Owned:in'],outputs=['Owned:out'])
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);register(root,os.getpid(),editor)
   self.assertEqual(owned_editors(root),[editor])
   with patch('processor_ownership.birth',return_value='different process'):
    self.assertEqual(owned_editors(root),[])
 def test_invalid_and_unowned_records_are_ignored(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);folder=root/'state/native/owners';folder.mkdir(parents=True)
   for i,content in enumerate(('null','[]','{',json.dumps(dict(pid=os.getpid(),birth=None,editor={})))):
    (folder/f'{i}.json').write_text(content)
   self.assertEqual(owned_editors(root),[])
if __name__=='__main__':unittest.main()
