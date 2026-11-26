"""Real GTK frame callbacks animate the shared ring without moving controls."""
import sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk
from looper_panel import LooperPanel


def pump(seconds):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        while Gtk.events_pending():Gtk.main_iteration_do(False)
        time.sleep(.003)


window=Gtk.Window()
panel=LooperPanel(1,lambda _:None)
window.add(panel);window.show_all()
state=dict(ready=True,state=4,loop_seconds=8.,loop_pos=2.,wet=.5)
try:
    for width in (1000,390):
        panel.update(dict(state,state=14))
        window.resize(width,250);pump(.1)
        panel.update(state)
        before=panel.cycle.get_allocation()
        positions=[button.translate_coordinates(panel,0,0) for button in panel.buttons.values()]
        pump(.15)
        assert .25<panel.cycle.progress.value<.28,panel.cycle.progress.value
        assert panel.cycle.fraction==.25
        assert panel.cycle.animation is not None
        after=panel.cycle.get_allocation()
        assert (before.x,before.y,before.width,before.height)==(after.x,after.y,after.width,after.height)
        assert positions==[button.translate_coordinates(panel,0,0) for button in panel.buttons.values()]
        panel.update(dict(state,state=14,loop_pos=2.15));pump(.05)
        assert panel.cycle.animation is None
        assert panel.cycle.progress.value==2.15/8.
        panel.update(state);pump(.4)
        assert panel.cycle.animation is None
        stopped=panel.cycle.progress.value;pump(.1)
        assert panel.cycle.progress.value==stopped
        print('Loop animation:',width,'px, frames / pause / stale telemetry OK',flush=True)
finally:window.destroy()
