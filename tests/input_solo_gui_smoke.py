"""Context-gated source switching and Chocolate B/C source controls.

Run: xvfb-run -a /usr/bin/python3 tests/input_solo_gui_smoke.py
Uses isolated settings, a synthetic JACK graph and no audio/MIDI worker.
"""
import os
import json
import socket
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / 'runtime'))
import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk
from midimix_panel import MidimixPanel
from section_style import ModuleFrame, highlight_context
from tonelib_inputs import load_controls, tonelib_inputs,update_controls
import device_settings


def settle():
    deadline = time.monotonic() + .1
    while time.monotonic() < deadline:
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        time.sleep(.005)


original_popen = subprocess.Popen


def quiet_worker(args, **kwargs):
    return original_popen([sys.executable, '-c', 'import sys; sys.stdin.buffer.read()'], **kwargs)


ports = {
    'Hardware:capture_1': dict(output=True, connections=[]),
    'Hardware:capture_2': dict(output=True, connections=[]),
    'USB:capture_1': dict(output=True, connections=[]),
    'ardour:Guitar/audio_in 1': dict(output=False, connections=['Hardware:capture_1']),
    'ardour:Mic/audio_in 1': dict(output=False, connections=['Hardware:capture_2']),
    'ardour:FX-Kit/audio_in 1': dict(output=False, connections=[]),
}

with tempfile.TemporaryDirectory(prefix='fx-solo-') as directory, patch.dict(os.environ, {
    'XDG_CONFIG_HOME': directory, 'FX_KIT_APP': 'tlzoom-kit',
    'FX_KIT_ROOT': str(BASE / 'apps/tlzoom-kit'),
}), patch('audio_inputs_panel.graph', return_value=ports), patch('midimix_panel.subprocess.Popen', quiet_worker):
    config=json.loads((BASE / 'apps/tlzoom-kit/config/kit.json').read_text())
    panel = MidimixPanel(config=config,runtime=directory)
    frame = ModuleFrame('Ingressi', 'mixer', panel)
    window = Gtk.Window()
    window.add(frame)
    window.show_all()
    try:
        panel.update(dict(active=True, names=['Guitar', 'Mic', 'FX-Kit'], mutes=[True,True,False]))
        update_controls({'muted_tracks':['Guitar','Mic']})
        assert all(button.get_label()=='PLAY' for button in panel.solos)
        for width in (1100, 390):
            window.resize(width, 200)
            settle()
            assert window.get_size().width == width, window.get_size()
            for selected_context in (True, False):
                highlight_context(frame, selected_context)
                assert frame.get_style_context().has_class('looper-selected') == selected_context
                assert panel.solos[0].get_sensitive() == selected_context
                assert panel.mutes[0].get_sensitive() == selected_context
                if not selected_context:
                    panel.input_action('input-next')
                    continue
                for index, name in enumerate(('Guitar', 'Mic')):
                    assert panel.solos[index].get_sensitive()
                    panel.solos[index].clicked()
                    assert load_controls()['solo'] == 'ardour:' + name
                    assert load_controls()['muted_tracks']==['Guitar','Mic']
                    assert all(button.get_active() for button in panel.mutes[:2])
                    assert sum(button.get_active() for button in panel.solos) == 1
                    expected = {'Hardware:capture_' + str(index+1)}
                    assert tonelib_inputs(ports) == [expected, expected]
                panel.solos[1].clicked()
                assert load_controls()['solo'] is None
                assert tonelib_inputs(ports) == [set(), set()]
                assert not panel.solos[2].get_sensitive()
                assert panel.mutes[0].get_sensitive() == selected_context
                panel.input_solo.refresh()
                assert panel.solos[0].get_sensitive()
            for button in panel.solos[:2]:
                assert button.get_allocation().height == panel.mutes[0].get_allocation().height
            highlight_context(frame, True)
            panel.mark_input('ardour:Guitar')
            settle()
            allocation=frame.title.get_allocation()
            title_size=(allocation.width,allocation.height)
            for active in (False,True):
                highlight_context(frame,active);settle()
                allocation=frame.title.get_allocation()
                assert (allocation.width,allocation.height)==title_size
            drawable=window.get_window()
            Gdk.pixbuf_get_from_window(drawable,0,0,drawable.get_width(),drawable.get_height()).savev(
                '/tmp/fx-kit-input-solo-'+str(width)+'.png','png',[],[])

        highlight_context(frame, True)
        panel.mark_input(None)
        panel.input_action('input-next')
        assert panel.input_candidate == 'ardour:Guitar'
        assert load_controls()['solo'] is None
        assert panel.boxes[0].get_style_context().has_class('input-candidate')
        panel.input_action('solo-toggle')
        assert load_controls()['solo'] == 'ardour:Guitar'
        panel.input_action('input-next')
        assert panel.input_candidate == 'ardour:Mic'
        assert load_controls()['solo'] == 'ardour:Guitar'
        with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as sender:
            sender.sendto(b'mixer:solo-toggle',str(panel.command_path))
        panel.poll()
        assert load_controls()['solo'] == 'ardour:Mic'
        panel.input_action('solo-toggle')
        assert load_controls()['solo'] is None
        panel.input_action('input-previous')
        assert panel.input_candidate == 'ardour:Guitar'
        panel.input_action('input-previous')
        assert panel.input_candidate == 'ardour:Mic'

        ports['ardour:Other/audio_in 1']=dict(output=False,connections=['Hardware:capture_1'])
        panel.input_solo.refresh()
        panel.state['tracks']=[dict(name=name) for name in ('Guitar','Mic','FX-Kit','—','—','—','—','—','Other')]
        with patch.object(panel,'change_bank') as change_bank:
            panel.input_action('input-next')
            assert panel.input_candidate == 'ardour:Other'
            change_bank.assert_called_once_with(1)
        assert load_controls()['solo'] is None

        highlight_context(frame, False)
        for name in list(ports):
            if name.startswith('ardour:'):
                del ports[name]
        panel.input_solo.refresh()
        assert panel.direct_controls.get_visible()
        assert all(not button.get_sensitive() for button, _ in panel.direct_buttons)
        highlight_context(frame, True)
        for button, names in panel.direct_buttons:
            assert button.get_sensitive()
            button.clicked()
            assert device_settings.load()['direct_input'] == names
            assert sum(other.get_active() for other, _ in panel.direct_buttons) == 1
            button.clicked()
            assert device_settings.load()['direct_input']==[]
            assert tonelib_inputs(ports)==[set(),set()]
            assert not any(other.get_active() for other,_ in panel.direct_buttons)
        ports['Other:capture_1'] = dict(output=True, connections=[])
        panel.input_solo.refresh()
        highlight_context(frame, False)
        assert all(not button.get_sensitive() for button, _ in panel.direct_buttons)
        print('Chocolate B/C, socket dispatch and highlighted candidate; SOLO: exclusive switching, routing, deselection, FX-Kit exclusion, context and direct inputs OK at 1100/390 px')
    finally:
        panel.close()
        window.destroy()
