"""Live GTK/JACK/Ardour smoke: SOLO selection, MUTE gating and state restoration.

Run from the checkout with xvfb-run -a /usr/bin/python3 tests/mixer_live_smoke.py.
Temporarily uses an HDMI strip; always restores its original Ardour mute.
"""
import os,sys,tempfile,time
sys.path.insert(0,'runtime')
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk
from unittest.mock import patch
from tonelib_inputs import load_controls,tonelib_inputs,graph
from midimix_panel import MidimixPanel
from midimix import Names
from section_style import ModuleFrame

def wait(check,seconds=5):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        while Gtk.events_pending():Gtk.main_iteration_do(False)
        if check():return
        time.sleep(.02)
    raise AssertionError(('Timed out',panel.state,load_controls()))
with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,{'XDG_CONFIG_HOME':directory,'FX_KIT_APP':'tlzoom-kit'}):
    panel=MidimixPanel();window=Gtk.Window();window.add(ModuleFrame('Mixer','mixer',panel));window.show_all()
    original=None;index=None
    try:
        wait(lambda:panel.state.get('active') and any(n.startswith('HDMI') for n in panel.state.get('names',[])))
        index=next(i for i,n in enumerate(panel.state['names']) if n.startswith('HDMI'))
        name=panel.state['names'][index];original=panel.state['mutes'][index]
        wait(lambda:panel.solos[index].get_sensitive())
        panel.solos[index].set_active(True)
        wait(lambda:load_controls().get('solo')=='ardour:'+name)
        print('GTK SOLO selects real JACK route:',name,flush=True)
        for muted in (True,False):
            panel.mutes[index].set_active(muted)
            wait(lambda: panel.state['mutes'][index]==muted and (name in load_controls().get('muted_tracks',[]))==muted)
            if muted:assert tonelib_inputs(graph(),controls=load_controls())==[set(),set()]
        print('GTK MUTE gates selected looper input and preserves SOLO',flush=True)
        panel.mutes[index].set_active(original)
        wait(lambda:panel.state['mutes'][index]==original)
        panel.solos[index].set_active(False)
        wait(lambda:load_controls().get('solo') is None)
    finally:
        panel.close();window.destroy()
        if original is not None and index is not None:
            native=Names()
            try:native.send('/strip/mute',index+1,int(original))
            finally:native.close()
