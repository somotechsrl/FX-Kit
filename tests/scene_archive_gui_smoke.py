"""Measure Master library actions at desktop and mobile widths without audio."""
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import Mock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk
from scene_panel import ScenePanel
from looper_panel import LooperPanel
from section_style import apply_section_style

apply_section_style()
with tempfile.TemporaryDirectory() as root:
    panel=ScenePanel(root,dict(instances=4),root,Mock())
    master=LooperPanel(0,lambda _:None)
    master.set_header_content(panel)
    window=Gtk.Window();window.add(master);window.show_all()
    try:
        actions=panel.get_children()[1].get_children()
        assert [b.get_label() for b in actions]==['Nuovo','Carica','Salva','Elimina','Importa','Esporta']
        for width in (1000,600,390,320):
            window.resize(width,300)
            deadline=time.monotonic()+.2
            while time.monotonic()<deadline:
                while Gtk.events_pending():Gtk.main_iteration_do(False)
                time.sleep(.005)
            assert window.get_size().width<=width,(width,window.get_size())
            assert len({b.get_allocated_height() for b in actions})==1
            for button in actions:
                x,y=button.translate_coordinates(window,0,0)
                assert x>=0 and x+button.get_allocated_width()<=width
                assert button.get_allocated_width()>=button.get_child().get_preferred_width()[0]
            print('PASS Master library:',width,'px, six uniform actions, no horizontal overflow')
        with patch.object(panel,'archive_dialog') as dialog:
            actions[4].clicked();dialog.assert_called_once_with(False)
        panel.name.set_text('A')
        with patch.object(panel,'archive_dialog') as dialog:
            actions[5].clicked();dialog.assert_called_once_with(True)
    finally:
        panel.close();window.destroy()
