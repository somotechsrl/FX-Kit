"""Stable full-height transport/connection controls and a keyboard/touch tuner window."""
import json,sys,time,subprocess
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk,Gdk
from status_message import StatusMessage,ConnectionIndicators,with_status_bar
from section_style import ConnectionIndicator
from transport_clock import beat_clock
status=StatusMessage();indicators=ConnectionIndicators()
buttons=[ConnectionIndicator(text) for text in ('ToneLib GFX · pronto','Chocolate · collegata')]
for button in buttons:indicators.add(button)
window=Gtk.Window();window.add(with_status_bar(Gtk.Box(),status,indicators));window.show_all()
def pump(seconds=.15):
 end=time.monotonic()+seconds
 while time.monotonic()<end:
  while Gtk.events_pending() and time.monotonic()<end:Gtk.main_iteration_do(False)
  time.sleep(.005)
def capture(name,target=None):
 native=(target or window).get_window();Gdk.pixbuf_get_from_window(native,0,0,native.get_width(),native.get_height()).savev(str(ROOT/f'.cache-build/{name}.png'),'png',[],[])
try:
 for width in (1500,848,390):
  window.resize(width,1);pump();status.update_transport(beat_clock(4.49,7.5,160,4,True));pump()
  targets=[status,status.activity,status.beats,status.tuner,status.routings,*buttons]
  geometry=lambda:[(widget.translate_coordinates(window,0,0),widget.get_allocated_width(),widget.get_allocated_height()) for widget in targets]
  baseline=geometry()
  assert len({widget.get_allocated_height() for widget in [status.beats,status.activity,status.tuner,status.routings,*buttons]})==1,baseline
  assert status.beats.get_allocated_height()>=56
  positions=[widget.translate_coordinates(window,0,0)[::-1] for widget in (status.routings,status.tuner,status.activity,status.beats)]
  assert positions==sorted(positions),positions
  for message in ('','Pronto','Errore: '+('dettagli leggibili e completi '*100)):
   status.notice_until=0;status.set_text(message)
   for button in buttons:button.set_label('Connessione non disponibile · '+message)
   pump();assert geometry()==baseline,(width,geometry(),baseline)
  assert window.get_size().width<=width,(width,window.get_size())
  for widget in targets:
   x,y=widget.translate_coordinates(window,0,0)
   assert x>=0 and x+widget.get_allocated_width()<=width,(width,x,widget.get_allocated_width())
  status.notice_until=0;status.set_text('')
  for button,text in zip(buttons,('ToneLib GFX · pronto','Chocolate · collegata')):button.set_label(text)
  pump();capture(f'status-bar-{width}')
 original=subprocess.Popen
 data=dict(pitch=dict(note='A',octave=2,frequency=110.02,cents=.31,held=False),selected=True,input='ardour:Guitar')
 script='import time\nfor _ in range(50):\n print('+repr(json.dumps(data))+',flush=True);time.sleep(.1)\n'
 def fake_worker(args,**kwargs):return original([sys.executable,'-c',script],**kwargs)
 window.resize(390,600);pump()
 with patch('tuner_popup.subprocess.Popen',fake_worker):
  status.tuner.set_active(True);pump(.4)
  assert status.tuner.popup.get_visible() and status.tuner.process.poll() is None
  assert '110.02 Hz' in status.tuner.values.get_text()
  assert isinstance(status.tuner.popup,Gtk.Window) and status.tuner.popup.get_transient_for() is None
  assert not any(isinstance(child,Gtk.Label) and 'ardour:Guitar' in child.get_text()
                 for child in status.tuner.popup.get_child().get_children())
  capture('status-tuner-popup',status.tuner.popup)
  status.tuner.popup.close();pump(.3)
  assert status.tuner.process is None and not status.tuner.get_active()
  status.tuner.set_active(True);pump(.2);status.tuner.set_active(False);pump(.2)
  assert not status.tuner.popup.get_visible() and status.tuner.process is None
 window.resize(390,600);pump()
 routing_data={'ports':{'Guitar:out':{'audio':True,'output':True,'connections':['FX:in']},'FX:in':{'audio':True,'output':False,'connections':['Guitar:out']},'FX:out':{'audio':True,'output':True,'connections':['Speakers:in']},'Speakers:in':{'audio':True,'output':False,'connections':['FX:out']}}}
 routing_script='import time\nfor _ in range(30):\n print('+repr(json.dumps(routing_data))+',flush=True);time.sleep(.1)\n'
 def fake_routing(args,**kwargs):return original([sys.executable,'-c',routing_script],**kwargs)
 status.routings.map.internal={'FX':'Effetti'}
 with patch('routing_popup.subprocess.Popen',fake_routing):
  for width in (1500,390):
   window.resize(width,600);pump();status.routings.set_active(True);pump(.4)
   assert len(status.routings.map.layout['edges'])==2
   assert status.routings.popup.get_resizable() and status.routings.popup.get_transient_for() is None
   before=window.get_size();status.routings.popup.resize(min(1180,max(320,width-32)),550);pump()
   assert status.routings.popup.get_allocated_width()<=width
   assert window.get_size()==before
   capture(f'routings-{width}',status.routings.popup)
   status.routings.close();pump(.2)
   assert status.routings.process is None and not status.routings.get_active()
 print('Status bar: equal full-height controls, real-clock LEDs, stable long messages, desktop/mobile, tuner window and cleanup OK')
finally:window.destroy();pump(.05)
