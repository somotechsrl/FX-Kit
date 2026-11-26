"""Audio-only routing window: real GTK drawing, independent sizing and worker cleanup."""
import json,subprocess,sys,time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk,Gdk
from routing_popup import RoutingsButton
ports={}
for channel in (1,2):
    links=[('Guitar','FX'),('Drums','Speakers')]
    links += [('FX',f'Loop {n}') for n in range(1,5)]
    links += [(f'Loop {n}','Speakers') for n in range(1,5)]
    for source,target in links:
        source=f'{source}:out{channel}';target=f'{target}:in{channel}'
        ports.setdefault(source,dict(audio=True,output=True,connections=[]))['connections'].append(target)
        ports.setdefault(target,dict(audio=True,output=False,connections=[]))['connections'].append(source)
script='import time\nfor _ in range(100):\n print('+repr(json.dumps(dict(ports=ports)))+',flush=True);time.sleep(.1)\n'
original=subprocess.Popen
errors=[]
button=RoutingsButton(SimpleNamespace(notify=errors.append))
button.map.internal={'FX':'Effetti','Drums':'Batteria',**{f'Loop {n}':f'Loop {n}' for n in range(1,5)}}
button.map.sources=('Drums',)
window=Gtk.Window();window.add(button);window.show_all()
def pump(seconds=.3):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        while Gtk.events_pending():Gtk.main_iteration_do(False)
        time.sleep(.005)
def children(widget):
    yield widget
    if isinstance(widget,Gtk.Container):
        for child in widget.get_children():yield from children(child)
try:
    with patch('routing_popup.subprocess.Popen',lambda args,**kwargs:original([sys.executable,'-c',script],**kwargs)):
        for width in (1180,390):
            window.resize(width,80);pump();button.set_active(True);pump(.5)
            assert len(button.map.layout['edges'])==10
            assert 'Batteria' in {node['label'] for node in button.map.layout['nodes']}
            assert not any(isinstance(child,(Gtk.ComboBox,Gtk.CheckButton)) for child in children(button.popup))
            before=window.get_size();button.popup.resize(width,550);pump()
            assert button.popup.get_allocated_width()<=width
            assert window.get_size()==before
            native=button.popup.get_window()
            Gdk.pixbuf_get_from_window(native,0,0,native.get_width(),native.get_height()).savev(str(ROOT/f'.cache-build/routing-audio-{width}.png'),'png',[],[])
            button.close();pump()
            assert button.process is None and not button.get_active()
    assert not errors,errors
    print('Audio flows, drums, desktop/mobile window sizing and worker cleanup OK')
finally:window.destroy();pump(.05)
