"""Changing device must not close a JACK client that may stall live peers."""
import ast,sys,unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
# Exercise the real manager class without starting GTK in the unit-test process.
source=Path(__file__).resolve().parents[1]/'runtime/native_editors.py'
node=next(node for node in ast.parse(source.read_text()).body if isinstance(node,ast.ClassDef) and node.name=='NativeEditors')
namespace={'GLib':Mock()}
exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),'exec'),namespace)
NativeEditors=namespace['NativeEditors']

class NativeEditorCache(unittest.TestCase):
 def test_switch_retains_and_reuses_each_engine_until_application_close(self):
  created=[]
  def factory(*args,**kwargs):
   editor=Mock();editor.device=None;editor.dialog=object()
   def select(device,profile,autostart=True):editor.device=device
   editor.select.side_effect=select;created.append(editor);return editor
  with patch.dict(namespace,NativeEditor=factory):
   owner=NativeEditors(None,None,None,None,None)
   owner.select('first',{'native_engine':True});first=owner.current
   owner.select('second',{'native_engine':True});second=owner.current
   first.park.assert_called_once();first.close.assert_not_called()
   owner.select('first',{'native_engine':True})
   self.assertIs(owner.current,first);self.assertEqual(len(created),2)
   second.park.assert_called_once();second.close.assert_not_called()
   owner.close()
   first.close.assert_called_once();second.close.assert_called_once()
if __name__=='__main__':unittest.main()
