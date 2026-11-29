"""Measure real looper cards at desktop and narrow widths without audio."""
import sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk
from looper_panel import LooperBank
from section_style import apply_section_style

apply_section_style()
window=Gtk.Window()
bank=LooperBank(4,lambda *args:None,columns=4,include_master=False)
window.add(bank);window.show_all()
try:
    for panel in bank.widgets:
        assert panel.wait_loop.get_active()
        assert panel.control_row.get_children()[0] is panel.wait_loop
    cards=[frame for frame,_,_ in bank.panels]
    natural=max(card.get_preferred_width()[1] for card in cards)
    chrome=bank.get_preferred_width()[1]-bank.flow.get_preferred_width()[1]
    for width,expected in ((4*natural+18+chrome,1),(3*natural+12+chrome,2),(2*natural+6+chrome,2),(natural+chrome,4),(390,4)):
        window.resize(width,800)
        deadline=time.monotonic()+.25
        while time.monotonic()<deadline:
            while Gtk.events_pending():Gtk.main_iteration_do(False)
            time.sleep(.005)
        positions=[card.translate_coordinates(bank,0,0) for card in cards]
        assert len({y for x,y in positions})==expected,(width,expected,positions)
        assert window.get_size().width<=width,(width,window.get_size())
        assert len({card.get_allocated_width() for card in cards})==1
        assert len({card.get_allocated_height() for card in cards})==1
        for card,(x,y) in zip(cards,positions):
            assert x+card.get_allocated_width()<=width
        for panel in bank.widgets:
            controls=[panel.wait_loop,*[panel.buttons[key] for key in ('record_play','overdub','pause','next')]]
            assert len({button.get_allocated_height() for button in controls})==1
            assert len({button.translate_coordinates(panel,0,0)[1] for button in controls})==1
        print('Looper layout:',width,'px,',expected,'rows OK',flush=True)
finally:window.destroy()
