"""Configured legends fit desktop/mobile and retain geometry across contexts."""
import json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk,Gdk
from context_legend import create_legend
from section_style import apply_section_style
apply_section_style()
config=json.loads((ROOT/'apps/tlzoom-kit/config/kit.json').read_text())
window=Gtk.Window();guide=create_legend(4,config,lambda:None);window.add(guide);window.show_all()
def pump():
 end=time.monotonic()+.15
 while time.monotonic()<end:
  while Gtk.events_pending():Gtk.main_iteration_do(False)
  time.sleep(.005)
try:
 for width in (1500,848,390):
  window.resize(width,1);pump();baseline=None
  for context in (1,0,'drums','routing','editor'):
   guide.render_context(context);pump()
   geometry=(guide.get_allocated_width(),guide.get_allocated_height())
   if baseline is None:baseline=geometry
   assert geometry==baseline,(width,context,geometry,baseline)
   assert geometry[0]<=width,(width,context,geometry)
   assert all('come breve' not in label.get_label() for label in guide.captions.values())
   if context==1:assert guide.captions['rec_hold'].get_label()=='A lungo · Loop Restart On/Off'
   if context=='drums':assert guide.captions['rec_hold'].get_label()=='A lungo · Post FX On/Off'
   if context=='editor':assert guide.captions['undo'].get_label()==guide.captions['clear'].get_label()==''
   assert len(guide.get_children())==1
   assert len({label.get_allocated_height() for label in guide.captions.values()})==1
   for short,long in zip(('rec','dub','transport','select'),('rec_hold','undo','clear','select_hold')):
    a,b=guide.captions[short],guide.captions[long]
    assert a.get_allocated_width()==b.get_allocated_width()
    assert a.translate_coordinates(guide,0,0)[0]==b.translate_coordinates(guide,0,0)[0]
   for label in guide.captions.values():
    x,y=label.translate_coordinates(guide,0,0)
    assert x>=0 and x+label.get_allocated_width()<=geometry[0],(width,context,x,label.get_allocated_width())
   native=window.get_window()
   Gdk.pixbuf_get_from_window(native,0,0,native.get_width(),native.get_height()).savev(str(ROOT/f'.cache-build/legend-{width}-{context}.png'),'png',[],[])
 print('Legend: all contexts, configured holds, fixed geometry, desktop/mobile OK')
finally:window.destroy()
