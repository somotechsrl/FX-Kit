"""Centered exclusive input buttons and automatic Ardour panel switching."""
import os,sys,tempfile,time
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,'/opt/fx-kit/runtime')
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk,Gdk
from midimix_panel import MidimixPanel
from section_style import ModuleFrame
from status_message import StatusMessage
import device_settings
with tempfile.TemporaryDirectory(prefix='fx-inputs-') as directory:
    os.environ.update(XDG_CONFIG_HOME=directory,FX_KIT_ROOT='/opt/fx-kit/apps/tlzoom-kit')
    ports={name:dict(output=True,connections=[]) for name in ['system:capture_1','system:capture_2','USB:capture_1','USB:capture_2','USB:capture_3','USB:capture_4']}
    with patch('audio_inputs_panel.graph',return_value=ports):
        panel=MidimixPanel(responsive=True,status_message=StatusMessage());window=Gtk.Window();window.add(ModuleFrame('Ingressi','mixer',panel));window.show_all()
        def pump():
            until=time.monotonic()+.15
            while time.monotonic()<until:
                while Gtk.events_pending():Gtk.main_iteration_do(False)
                time.sleep(.005)
        try:
            assert not panel.ardour_controls.get_visible() and panel.direct_controls.get_visible()
            assert len(panel.direct_buttons)==3
            panel.direct_buttons[0][0].set_active(True);pump()
            panel.direct_buttons[1][0].set_active(True);pump()
            assert sum(button.get_active() for button,names in panel.direct_buttons)==1
            assert device_settings.load()['direct_input']==panel.direct_buttons[1][1]
            panel.direct_buttons[1][0].set_active(False);pump()
            assert panel.direct_buttons[1][0].get_active()
            for width in (1100,700,390):
                window.resize(width,200);pump()
                assert window.get_size().width==width,window.get_size()
                placements=panel.direct_controls.placements(panel.direct_controls.get_allocated_width())[0]
                rows={}
                for child,x,y,w,h in placements:rows.setdefault(y,[]).append((x,w,h))
                for row in rows.values():
                    assert abs(row[0][0]-(panel.direct_controls.get_allocated_width()-max(x+w for x,w,h in row)))<=1
                    assert len({h for x,w,h in row})==1
                win=window.get_window();Gdk.pixbuf_get_from_window(win,0,0,win.get_width(),win.get_height()).savev('/source/.cache-build/inputs-'+str(width)+'.png','png',[],[])
            ports['ardour:Guitar/audio_in 1']=dict(output=False,connections=['system:capture_1'])
            panel.input_solo.refresh();pump()
            assert panel.ardour_controls.get_visible() and not panel.direct_controls.get_visible()
            del ports['ardour:Guitar/audio_in 1'];panel.input_solo.refresh();pump()
            assert not panel.ardour_controls.get_visible() and panel.direct_controls.get_visible()
            assert sum(button.get_active() for button,names in panel.direct_buttons)==1
            print('Inputs: exclusive persistent buttons, centered rows at 1100/700/390, Ardour appearance/disappearance OK')
        finally:panel.close();window.destroy()
