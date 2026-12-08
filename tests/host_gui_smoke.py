"""Exercise all shared kit windows from a checkout, without audio/MIDI access.

Run with /usr/bin/python3 tests/host_gui_smoke.py. Uses an isolated X server,
settings and runtime directory; does not require an installation in /opt.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

BASE = Path(__file__).resolve().parents[1]


def child(app, directory):
    root = Path(directory)
    sys.path[:0] = [str(BASE/'runtime'), str(BASE/'apps'/app/'bin')]
    os.environ.update(FX_KIT_APP=app, FX_KIT_ROOT=str(root))
    import gi
    gi.require_version('Gtk', '3.0')
    from gi.repository import Gtk, GLib
    from unittest.mock import patch
    import kit_gui

    wm=subprocess.Popen(['openbox'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    time.sleep(.2)

    # Isolate host service management while exercising the actual widgets.
    original_run = subprocess.run

    def run(args, **kwargs):
        if args[0] == 'systemctl':
            return subprocess.CompletedProcess(args, 0, '', '')
        return original_run(args, **kwargs)

    def descendants(widget):
        yield widget
        if isinstance(widget, Gtk.Container):
            for item in widget.get_children():
                yield from descendants(item)

    with patch('subprocess.run', run), patch.object(Gtk, 'main_quit'):
        window = kit_gui.Container()
        try:
            # Container.start opens the editor in a real Xephyr/Openbox viewport.
            deadline = GLib.get_monotonic_time() + 20_000_000
            while not window.ready and GLib.get_monotonic_time() < deadline:
                Gtk.main_iteration_do(False)
            assert window.ready, 'Nested displays did not start'
            assert not hasattr(window,'inputs_panel') and not hasattr(window,'mixer_frame')
            assert len(window.performance_panels.visible_panels())==2
            assert window.looper_bank.context_frames['routing'] is window.drums_bar.status.routings
            actions=window.scenes.get_children()[1].get_children()
            assert [button.get_label() for button in actions]==['Nuovo','Carica','Salva','Elimina','Importa','Esporta']
            window.scenes.loaded_scene='previous';window.scenes.name.set_text('Da salvare')
            with patch.object(window.scenes.engines,'save') as save,patch.object(window.scenes.engines,'load') as load:
                actions[0].clicked()
                assert window.scenes.loaded_scene is None and window.scenes.name.get_text()==''
                save.assert_not_called();load.assert_not_called()
            if window.custom_editor:
                assert window.editor_pane is None and window.effect_panel.__class__.__name__=='EffectEditor'
            else:assert window.editor_pane.alive()
            assert window.looper_bank.guide.get_visible()
            assert len(window.looper_bank.widgets)==4
            assert window.looper_bank.widgets[0].__class__ is window.looper_bank.widgets[1].__class__
            assert window.window.get_title() == kit_gui.INFO['name']
            assert not window.window.get_title().endswith('-kit')
            assert all(item.get_label() != 'Check' for item in descendants(window.window)
                       if isinstance(item, Gtk.Button))
            for width, height in ((1506, 920), (1180,1008), (1100, 800), (900, 700), (390,700)):
                window.window.resize(width, height)
                deadline=time.monotonic()+1.
                while time.monotonic()<deadline:
                    while Gtk.events_pending() and time.monotonic()<deadline:Gtk.main_iteration_do(False)
                    time.sleep(.01)
                assert window.window.get_size().width<=width,(width,window.window.get_size())
                def panel_geometry():
                    return [(frame.get_allocated_width(),frame.get_allocated_height())
                            for frame in (window.drums_frame,window.looper_bank.master)]
                initial=window.looper_bank.context_selected
                expected=panel_geometry()
                for context in ('drums',0,'editor',1,2,3,4,initial):
                    kit_gui.STATUS.write_text(json.dumps(dict(selected=context,updated=time.time())))
                    window.looper_bank.render_selection(context)
                    deadline=time.monotonic()+.2
                    while time.monotonic()<deadline:
                        while Gtk.events_pending() and time.monotonic()<deadline:Gtk.main_iteration_do(False)
                        time.sleep(.005)
                    assert panel_geometry()==expected,(width,context,panel_geometry(),expected)
                footer=window.drums_bar.status
                assert {control.get_allocated_height() for control in (footer.routings,footer.tuner,footer.activity,footer.beats,window.bank_display,window.chocolate_status)}=={56}
                cycles=[window.drums_bar.cycle,window.looper_bank.master_panel.cycle,*[panel.cycle for panel in window.looper_bank.widgets]]
                assert {(cycle.get_allocated_width(),cycle.get_allocated_height()) for cycle in cycles}=={(40,40)}
                assert {button.get_allocated_height() for button in actions}=={28}
                assert {button.get_allocated_height() for button in window.effect_panel.buttons.values()}=={28}
                volume=window.drums_bar.volume_header;heading=window.drums_frame.heading
                assert volume.get_parent() is heading
                vx,vy=volume.translate_coordinates(heading,0,0)
                tx,ty=window.drums_frame.title.translate_coordinates(heading,0,0)
                assert vx>=tx+window.drums_frame.title.get_allocated_width()
                assert vx+volume.get_allocated_width()==heading.get_allocated_width()
                assert vy>=0 and vy+volume.get_allocated_height()<=heading.get_allocated_height()
                if width==1180:
                    compact_height=window.window.get_size().height
                    extra=Gtk.Box();extra.set_size_request(-1,80)
                    window.body.pack_start(extra,False,False,0);extra.show()
                    deadline=time.monotonic()+.6
                    while time.monotonic()<deadline:
                        while Gtk.events_pending():Gtk.main_iteration_do(False)
                        time.sleep(.005)
                    assert window.window.get_size().height>=compact_height+80
                    window.body.remove(extra)
                    deadline=time.monotonic()+.6
                    while time.monotonic()<deadline:
                        while Gtk.events_pending():Gtk.main_iteration_do(False)
                        time.sleep(.005)
                    assert window.window.get_size().height<=compact_height+2
                positions=[frame.translate_coordinates(window.window,0,0)
                           for frame,_,_ in window.looper_bank.panels]
                if width>=1100:
                    guide=window.looper_bank.guide
                    gx,gy=guide.translate_coordinates(window.viewport,0,0)
                    assert window.viewport.get_allocated_height()-(gy+guide.get_allocated_height())<=10
                    frames=window.performance_panels.visible_panels()
                    rectangles=[(*frame.translate_coordinates(window.window,0,0),frame.get_allocated_width(),frame.get_allocated_height()) for frame in frames]
                    assert len({y for x,y,w,h in rectangles})==1,rectangles
                    assert len({h for x,y,w,h in rectangles})==1,rectangles
                    assert all(a[0]+a[2]<=b[0] for a,b in zip(rectangles,rectangles[1:])),rectangles
                    preferred=window.body.get_preferred_height_for_width(window.body.get_allocated_width())[1]
                    assert window.body.get_allocated_height()-preferred<=4,(window.body.get_allocated_height(),preferred)
                if width>=1500:
                    master=window.looper_bank.master
                    master_pos=master.translate_coordinates(window.window,0,0)
                    assert 'setlists' not in window.looper_bank.context_frames
                    frames=window.performance_panels.visible_panels()
                    assert len({frame.get_allocated_height() for frame in frames})==1
                    drums=window.drums_bar
                    dx,dy=drums.cycle.translate_coordinates(drums,0,0)
                    assert dx+drums.cycle.get_allocated_width()==drums.get_allocated_width()
                    positions_drums=[field.translate_coordinates(drums,0,0) for field in drums.field_boxes]
                    assert len({y for x,y in positions_drums[:3]})==1
                    assert len({y for x,y in positions_drums[3:]})==1
                    selector=window.scenes.selector
                    sx,sy=selector.translate_coordinates(window.scenes,0,0)
                    assert sx==0
                    assert window.effect_panel.control_row.is_ancestor(window.editor_frame)
                    assert not window.effect_panel.control_row.is_ancestor(window.drums_bar.status.bar)
                    controls=window.effect_panel.control_row
                    cx,cy=controls.translate_coordinates(window.effect_panel,0,0)
                    assert abs(cx+controls.get_allocated_width()-window.effect_panel.get_allocated_width())<=1
                    assert abs(cy+controls.get_allocated_height()-window.effect_panel.get_allocated_height())<=1
                    assert not any(item.get_style_context().has_class('info-circle') for item in descendants(window.effect_panel.control_row))
                    effect_pos=window.editor_row.translate_coordinates(window.window,0,0)
                    assert effect_pos[1]>=master_pos[1]+master.get_allocated_height()
                    footer=window.drums_bar.status.get_parent().get_parent().get_parent()
                    assert footer.get_style_context().has_class('global-status')
                    for indicator in (window.bank_display,window.chocolate_status):
                        assert indicator.is_ancestor(footer) and not indicator.is_ancestor(window.window.get_titlebar())
                    status=window.drums_bar.status
                    assert not status.is_ancestor(window.drums_frame)
                    bar=status.get_parent()
                    def status_geometry():
                        a=bar.get_allocation()
                        return (a.x,a.y,a.width,a.height,status.get_allocated_height())
                    expected=status_geometry()
                    for message in ('', 'Loop salvato', 'Errore loop: '+('dettagli completi e consultabili ' * 40)):
                        status.notice_until=0;status.set_text(message)
                        deadline=time.monotonic()+.15
                        while time.monotonic()<deadline:
                            while Gtk.events_pending() and time.monotonic()<deadline:Gtk.main_iteration_do(False)
                            time.sleep(.01)
                        assert status_geometry()==expected,(message,status_geometry(),expected)
                    status.notice_until=0;status.set_text('Pronto')
                    if os.environ.get('FX_KIT_CAPTURE'):
                        from gi.repository import Gdk
                        native=window.window.get_window()
                        pixbuf=Gdk.pixbuf_get_from_window(native,0,0,native.get_width(),native.get_height())
                        pixbuf.savev(os.environ['FX_KIT_CAPTURE'],'png',[],[])
                    flow=window.looper_bank.flow
                    required=max(child.get_preferred_width()[1] for child in flow.get_children())*len(flow.get_children())+flow.get_column_spacing()*(len(flow.get_children())-1)
                    if flow.get_allocated_width()>=required:
                        assert len({y for x,y in positions})==1,positions
                        assert [x for x,y in positions]==sorted({x for x,y in positions}),positions
                assert all(x+frame.get_allocated_width()<=window.window.get_allocated_width()
                           for (x,y),(frame,_,_) in zip(positions,window.looper_bank.panels)),positions
            # The shared footer must also fit a narrow screen and keep its height across connection states.
            from status_message import StatusMessage,with_status_bar,ConnectionIndicators
            status=StatusMessage();indicators=ConnectionIndicators()
            buttons=[kit_gui.connection_indicator(label) for label in ('FX · collegato','Chocolate · collegata')]
            for button in buttons:indicators.add(button)
            narrow=Gtk.Window();narrow.set_default_size(390,180)
            narrow.add(with_status_bar(Gtk.Box(),status,indicators));narrow.show_all()
            def settle():
                deadline=time.monotonic()+.2
                while time.monotonic()<deadline:
                    while Gtk.events_pending() and time.monotonic()<deadline:Gtk.main_iteration_do(False)
                    time.sleep(.01)
            try:
                settle();height=status.get_parent().get_parent().get_parent().get_allocated_height()
                for label in ('FX · collegato','Chocolate · non collegata','Connessione non disponibile: '+('dettagli ' * 30)):
                    for button in buttons:button.set_label(label)
                    status.set_text(label);settle()
                    assert narrow.get_size().width<=390,narrow.get_size()
                    assert status.get_parent().get_parent().get_parent().get_allocated_height()==height
                    for button in buttons:
                        x,y=button.translate_coordinates(narrow,0,0)
                        assert x>=0 and x+button.get_allocated_width()<=narrow.get_size().width
            finally:narrow.destroy()
            print(f'{app}: {window.window.get_title()}, no Check button, editor viewport ready', flush=True)
        finally:
            window.close()
            window.window.destroy()
            wm.terminate();wm.wait(timeout=5)


def main():
    apps = json.loads((BASE/'apps.json').read_text())
    with tempfile.TemporaryDirectory(prefix='fx-gui-') as directory:
        root = Path(directory)
        env = dict(os.environ)
        for key in ('GTK_PATH', 'GTK_EXE_PREFIX', 'GSETTINGS_SCHEMA_DIR',
                    'GTK_IM_MODULE_FILE', 'GDK_PIXBUF_MODULE_FILE',
                    'GDK_PIXBUF_MODULEDIR', 'GTK_MODULES', 'GIO_MODULE_DIR',
                    'GIO_EXTRA_MODULES', 'LD_LIBRARY_PATH'):
            env.pop(key, None)
        env.update(XDG_DATA_DIRS='/usr/local/share:/usr/share:/var/lib/snapd/desktop',
                   GDK_BACKEND='x11', XDG_CONFIG_HOME=str(root/'settings'),
                   XDG_RUNTIME_DIR=str(root/'run'), FX_KIT_ASOUND_ROOT=str(root/'no-alsa'))
        (root/'run').mkdir(mode=0o700)
        source_app=next(app for app in apps if app!='triple-looper-kit')
        (root/'config').symlink_to(BASE/'apps'/source_app/'config', target_is_directory=True)
        (root/'bin').mkdir()
        (root/'bin/keyboard_focus.py').symlink_to(BASE/'apps'/source_app/'bin/keyboard_focus.py')
        (root/'log').mkdir()
        for app in apps:
            if app=='triple-looper-kit':continue
            (root/'config').unlink()
            (root/'config').symlink_to(BASE/'apps'/app/'config',target_is_directory=True)
            subprocess.run(['xvfb-run', '-a', '-s', '-screen 0 1920x1080x24',
                            '/usr/bin/python3', str(Path(__file__).resolve()), app, directory],
                           env=env, check=True, timeout=45)
    print('All editor kit windows verified without hardware.')


if __name__ == '__main__':
    if len(sys.argv) == 3:
        child(*sys.argv[1:])
    else:
        main()
