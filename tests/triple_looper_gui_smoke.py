"""Real GTK layout at desktop and narrow widths; no audio hardware opened."""
import json,os,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'runtime'))
os.environ['FX_KIT_APP']='triple-looper-kit'
with tempfile.TemporaryDirectory() as directory:
    root=Path(directory);(root/'config').mkdir();(root/'run').mkdir(mode=0o700)
    (root/'config/kit.json').write_bytes((ROOT/'apps/triple-looper-kit/config/kit.json').read_bytes())
    os.environ.update(FX_KIT_ROOT=str(root),XDG_RUNTIME_DIR=str(root/'run'),XDG_CONFIG_HOME=str(root/'settings'))
    import gi
    gi.require_version('Gtk','3.0')
    from gi.repository import Gtk
    import subprocess
    from unittest.mock import patch
    original_popen=subprocess.Popen
    def popen(args,**kwargs):
        if len(args)>1 and Path(args[1]).name=='midimix.py':args=[sys.executable,'-c','import sys;sys.stdin.buffer.read()']
        return original_popen(args,**kwargs)
    midi_patch=patch('subprocess.Popen',popen);midi_patch.start()
    from triple_looper import Window
    window=Window(workers=False,native=False)
    def pump():
        deadline=time.monotonic()+.3
        while time.monotonic()<deadline:
            while Gtk.events_pending():Gtk.main_iteration_do(False)
            time.sleep(.01)
    try:
        pump();time.sleep(.5);pump()
        for width in (1100,390):
            window.window.resize(width,850);pump()
            window.window.resize(width,600);pump();pump()
            assert window.window.get_size().height==600,window.window.get_size()
            assert window.window.get_size().width<=width,(width,window.window.get_size())
            window.command('next');pump()
            assert window.drums.grid.get_allocated_width()<=window.drums.get_allocated_width(),(width,window.drums.grid.get_allocated_width(),window.drums.get_allocated_width())
            heights=[control.get_allocated_height() for _,control,*_ in window.drums.fields if control is not window.drums.status]
            assert max(heights)<=30,heights
            assert len(set(heights))==1,heights
            assert all(button.get_allocated_height()==heights[0] for button in (window.drums.record_button,window.drums.play_button,window.drums.stop_button))
            before=window.drums.status.get_allocation()
            window.drums.status.set_text('Errore dettagliato ' * 100);pump()
            after=window.drums.status.get_allocation()
            assert (before.width,before.height)==(after.width,after.height),((before.width,before.height),(after.width,after.height))
            assert str(window.selection.selected) in window.selected.get_text()
            for frame,title,info in window.panels:
                assert frame.get_allocation().width<=width
                assert title.get_allocation().height>0
            a,b,c,d=[frame.translate_coordinates(window.body,0,0) for frame,_,_ in window.panels]
            if width>700:assert a[1]==b[1] and c[1]==d[1] and a[0]<b[0] and a[1]<c[1],(a,b,c,d)
            else:assert a[0]==b[0]==c[0]==d[0] and a[1]<b[1]<c[1]<d[1],(a,b,c,d)
            print('Quad Looper layout:',width,'OK',flush=True)
        import socket
        from multi_loop import instance
        from drums_config import RUNTIME
        receiver=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
        receiver.bind(str(RUNTIME/instance(json.loads((root/'config/kit.json').read_text()),2)['socket']))
        receiver.settimeout(1)
        try:
            panel=window.compact_panels[1]
            state=dict(ready=True,state=4,loop_seconds=8.,loop_pos=2.,in_peak_meter=.5,out_peak_meter=1.1,wet=.5)
            panel.update(state)
            assert panel.position.get_fraction()==.25
            assert panel.cycle.fraction==.25 and panel.cycle.state==4
            assert panel.position.get_text()=='2.00 / 8.00 s'
            for action,button in panel.buttons.items():
                button.clicked()
                assert receiver.recv(4096).decode()==action
                assert window.selection.selected==2
            panel.update(dict(state,state=5))
            assert panel.buttons['overdub'].get_active()
            receiver.settimeout(.05)
            try:receiver.recv(4096);raise AssertionError('Telemetry generated an unwanted command')
            except socket.timeout:pass
            receiver.settimeout(1)
            panel.volume.set_value(-12.)
            message=json.loads(receiver.recv(4096))
            assert message==dict(action='loop-volume',db=-12.)
            assert panel.volume_value.get_text()=='-12.00 dB'
            assert panel.meters['out_peak_meter'][0].get_style_context().has_class('clip')
            assert [b.get_label() for b in panel.buttons.values()]==['REC/PLAY','DUB','Pause/Restart','Clear']
        finally:receiver.close()
        for kind,action in (('rec','record_play'),('dub','overdub'),('transport','pause'),('clear','clear')):
            button=window.compact_panels[0].buttons[action]
            caption=window.looper_bank.guide_captions[kind]
            a=button.get_style_context().get_background_color(Gtk.StateFlags.NORMAL)
            b=caption.get_style_context().get_background_color(Gtk.StateFlags.NORMAL)
            assert a.to_string()==b.to_string(),(kind,a.to_string(),b.to_string())
        assert window.drums.player.quantized
        assert json.loads(window.drums.player.settings.read_text())['quantized']
        # Every REC request, including while drums play, restarts the full count-in.
        from types import SimpleNamespace
        from unittest.mock import patch
        drums=window.drums
        transport=drums.commands;pipeline=object();drums.player.player=pipeline
        replies=[]
        try:
            with patch.object(drums,'send_engine',lambda *args:replies.append(args)), patch.object(drums.player,'stop',side_effect=lambda:setattr(drums.player,'player',None)) as stop, patch.object(drums,'play') as play:
                drums.commands=SimpleNamespace(recv=lambda _:b'{"action":"record-intro","token":"request"}')
                drums.receive_command()
                assert replies==[]
                play.assert_called_once_with(record=True)
                stop.assert_not_called()
                assert not drums.quantize.get_sensitive()
                drums.commands=SimpleNamespace(recv=lambda _:b'{"action":"cancel-intro","token":"request"}')
                drums.receive_command()
                stop.assert_called_once()
                assert drums.quantize.get_sensitive()
        finally:
            drums.commands=transport;drums.player.player=None
        assert window.drums.sync.ports==[20010,20011,20012,20013]
        print('Shared sync targets:',window.drums.sync.client,flush=True)
    finally:window.window.destroy();pump()
