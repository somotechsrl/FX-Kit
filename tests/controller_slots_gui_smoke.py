"""Declared controller capacity displays a free slot without inventing an effect."""
import json,os,sys,tempfile,time
from pathlib import Path
from unittest.mock import patch,Mock
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk
from effect_editor import EffectEditor
from status_message import StatusMessage
from section_style import ModuleFrame
class Backend:
 def __init__(self,*_):pass
 def close(self):pass
with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,XDG_CONFIG_HOME=directory,FX_KIT_ROOT=str(ROOT/'apps/tlzoom-kit'),FX_KIT_APP='tlzoom-kit'),patch('effect_panel.BACKENDS',{'tonelib-gfx':Backend}):
 config=json.loads((ROOT/'apps/tlzoom-kit/config/kit.json').read_text());config['effect_control']['default_device']='gfx'
 commands=[];panel=EffectEditor(config,Path(directory),lambda *args:commands.append(args),StatusMessage())
 state=dict(connected=True,patch_number=13,patch_count=128,patch_name='Test',patches=[dict(number=13,name='Test')],effects=[dict(slot=i,id=f'fx{i}',name=f'FX {i+1}',enabled=True) for i in range(7)],controller_slots=8,effect_count=7,effect_number=1,effect_slot=0,effect_name='FX 1',enabled=True)
 state['effects'][1]['name']='Dragonfly Room Reverb with Extended Stereo Controls'
 window=Gtk.Window();window.add(ModuleFrame('Effetti','editor',panel));window.set_default_size(1100,200)
 panel.render(state);window.show_all()
 def pump():
  end=time.monotonic()+.2
  while time.monotonic()<end:
   while Gtk.events_pending():Gtk.main_iteration_do(False)
   time.sleep(.005)
 try:
  pump();assert len(panel.cards)==7 and set(panel.empty_cards)=={7}
  assert len(panel.chain.get_children())==8
  assert not panel.empty_cards[7][1].get_sensitive()
  assert len({frame.get_allocated_height() for frame in panel.chain.get_children()})==1
  face=panel.cards[1][0].get_child().get_children()[0].get_child()
  layout=face.name_layout(face.get_allocated_width())
  width,height=layout.get_pixel_size()
  assert layout.get_line_count()>2 and not layout.is_ellipsized()
  assert width<=face.get_allocated_width()-24 and 21+height<=face.get_allocated_height()-6
  assert all(frame.get_child().get_children()[0].get_child().get_allocated_height()==face.get_allocated_height()
             for frame in panel.chain.get_children())
  panel.native_host=Mock();panel.empty_cards[7][0].get_child().get_children()[0].clicked()
  panel.native_host.open.assert_called_once();assert not commands
  state['effects'].append(dict(slot=7,id='new',name='FX 8',enabled=False));state['effect_count']=8
  panel.render(state);pump();assert len(panel.cards)==8 and not panel.empty_cards
  print('Eight controller slots: free slot aligned and inactive, opens native editor, actual effect count preserved OK')
 finally:panel.close();window.destroy()
