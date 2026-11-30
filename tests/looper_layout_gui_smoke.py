"""Measure real looper cards at desktop and narrow widths without audio."""
import sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk,Gdk
from looper_panel import LooperBank
from section_style import apply_section_style

apply_section_style()
window=Gtk.Window()
bank=LooperBank(4,lambda *args:None,columns=4,include_master=False)
# Include the optional Post FX controls used by the installed app.
from button_size import compact_button
for panel in bank.widgets:
    effects=Gtk.Box(spacing=3)
    for label in ('POST FX','⋯'):effects.pack_start(compact_button(Gtk.Button(label=label)),False,False,0)
    panel.mouse_actions.pack_start(effects,False,False,0)
    panel.mouse_actions.reorder_child(effects,0)
window.add(bank);window.show_all()
try:
    for panel in bank.widgets:
        assert panel.wait_loop.get_active()
        assert panel.mouse_actions.get_children()[-3:]==[panel.wait_loop,panel.undo,panel.buttons['clear']]
        assert panel.wait_loop.get_label()=='A · Loop'
        assert panel.wait_loop not in panel.control_row.get_children()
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
            controls=[panel.buttons[key] for key in ('record_play','overdub','pause','next')]
            assert len({button.get_allocated_height() for button in controls})==1
            assert len({button.translate_coordinates(panel,0,0)[1] for button in controls})==1
            x,y=panel.wait_loop.translate_coordinates(panel.header,0,0)
            last=panel.buttons['clear'];last_x,_=last.translate_coordinates(panel.header,0,0)
            assert last_x+last.get_allocated_width()==panel.header.get_allocated_width(),(width,last_x,last.get_allocated_width(),panel.header.get_allocated_width(),panel.mouse_actions.get_allocated_width())
        if '--capture' in sys.argv:
            shot=Gdk.pixbuf_get_from_window(window.get_window(),0,0,*window.get_size())
            shot.savev(str(Path(__file__).resolve().parents[1]/'.cache-build'/f'loop-header-{width}.png'),'png',[],[])
        print('Looper layout:',width,'px,',expected,'rows OK',flush=True)
finally:window.destroy()
