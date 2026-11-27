"""Editor socket routing, desktop/mobile alignment and stable shared status."""
import os,sys,tempfile,time
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk
from effect_panel import EffectPanel
from section_style import ModuleFrame
from status_message import StatusMessage
from multi_loop import Selection,send_command
import json,socket
config=json.loads((ROOT/'apps/tlzoom-kit/config/kit.json').read_text())

class Backend:
 def __init__(self,config):self.actions=[];self.closed=False
 def execute(self,action=None):
  if action:self.actions.append(action)
  return dict(connected=True,patch_number=200,patch_count=200,patch_name='Patch molto lunga '*30,
              effect_number=3,effect_count=3,effect_name='Effetto molto lungo '*30,effect_slot=4,enabled=True)
 def close(self):self.closed=True

with tempfile.TemporaryDirectory() as directory,patch('effect_panel.BACKENDS',{'zoom-g-series':Backend}),patch('drums_config.RUNTIME',Path(directory)),patch.dict(os.environ,XDG_CONFIG_HOME=directory):
 s=Selection(3,config['chocolate_contexts'],config['chocolate_bindings'],config['chocolate_hold_bindings'])
 sender=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
 def command_for(context,action):
  s.selected=context
  for target,text in s.dispatch(action):send_command(sender,config,target,text)
 status=StatusMessage();panel=EffectPanel(config,Path(directory),command_for,status)
 window=Gtk.Window();box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4)
 frame=ModuleFrame('Effetto','editor',panel);box.pack_start(frame,False,False,0);box.pack_start(status,False,False,0)
 window.add(box);window.show_all()
 def pump():
  deadline=time.monotonic()+.25
  while time.monotonic()<deadline:
   panel.poll('editor')
   while Gtk.events_pending():Gtk.main_iteration_do(False)
   time.sleep(.005)
 try:
  pump()
  for width in (850,390):
   window.resize(width,200);pump()
   assert window.get_size().width==width,window.get_size()
   positions=[b.translate_coordinates(panel,0,0) for b in panel.buttons.values()]
   assert len({p[1] for p in positions})==1,positions
   heights=[b.get_allocated_height() for b in panel.buttons.values()]
   assert len(set(heights))==1,heights
   before=(status.get_allocated_width(),status.get_allocated_height(),panel.get_allocated_height())
   status.notify('Errore dettagliato '*300);pump()
   assert before==(status.get_allocated_width(),status.get_allocated_height(),panel.get_allocated_height())
   for action in panel.buttons:
    panel.buttons[action].clicked();pump()
   assert panel.backend.actions[-4:]==['patch-next','patch-previous','effect-next','toggle'],panel.backend.actions
   assert not hasattr(panel,'info')
   print('Effect controls:',width,'OK',flush=True)
 finally:
  panel.close();sender.close();window.destroy()
 assert panel.backend.closed
