"""Direct JACK source buttons: selection, context, sizing and output exclusion."""
import os,sys,tempfile,time,json
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk
from audio_inputs_panel import InputsPanel
from section_style import ModuleFrame
import device_settings
ports={f'USB:capture_{n}':dict(output=True,physical=True,connections=[]) for n in range(1,9)}
ports.update({'PipeWire:playback_FL':dict(output=True,connections=[]),'ardour:Guitar/audio_out 1':dict(output=True,connections=[])})
with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,XDG_CONFIG_HOME=directory,FX_KIT_APP='tlzoom-kit',FX_KIT_ROOT=str(ROOT/'apps/tlzoom-kit')),patch('audio_inputs_panel.graph',return_value=ports):
    panel=InputsPanel();window=Gtk.Window();window.add(ModuleFrame('Ingressi','mixer',panel));window.show_all()
    def pump():
        deadline=time.monotonic()+.2
        while time.monotonic()<deadline:
            while Gtk.events_pending():Gtk.main_iteration_do(False)
            time.sleep(.005)
    try:
        assert len(panel.buttons)==8
        panel.buttons[0].set_active(True);panel.buttons[1].set_active(True)
        assert sum(b.get_active() for b in panel.buttons)==1
        assert device_settings.load()['direct_input']==['USB:capture_2']
        panel.buttons[1].set_active(False);assert device_settings.load()['direct_input']==[]
        panel.input_action('input-next');panel.input_action('solo-toggle')
        assert device_settings.load()['direct_input']
        selected=device_settings.load()['direct_input'];panel.set_context_active(False);panel.input_action('solo-toggle')
        assert device_settings.load()['direct_input']==selected
        for width in (1100,700,390):
            window.resize(width,230);pump();assert window.get_size().width<=width
            assert {b.get_allocated_height() for b in panel.buttons}=={28}
            widths=[button.get_allocated_width() for button in panel.buttons]
            assert max(widths)-min(widths)<=1,widths
            for left,right in zip(panel.buttons[::2],panel.buttons[1::2]):
                lx,ly=left.translate_coordinates(panel.flow,0,0);rx,ry=right.translate_coordinates(panel.flow,0,0)
                assert lx==0 and ly==ry and rx+right.get_allocated_width()==panel.flow.get_allocated_width()

            for button in panel.buttons:
                x,y=button.translate_coordinates(window,0,0);assert x+button.get_allocated_width()<=width
        print('Direct capture names, exclusive toggle, context and desktop/mobile sizing OK')
    finally:panel.close();window.destroy()
