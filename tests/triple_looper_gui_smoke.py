"""Real GTK layout at desktop and narrow widths; no audio hardware opened."""
import json,os,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'runtime'))
os.environ['FX_KIT_APP']=next(iter(json.loads((ROOT/'apps.json').read_text())))
with tempfile.TemporaryDirectory() as directory:
    root=Path(directory);(root/'config').mkdir();(root/'run').mkdir(mode=0o700)
    (root/'config/kit.json').write_bytes((ROOT/'apps/triple-looper-kit/config/kit.json').read_bytes())
    os.environ.update(FX_KIT_ROOT=str(root),XDG_RUNTIME_DIR=str(root/'run'),XDG_CONFIG_HOME=str(root/'settings'))
    settings=root/'settings'/os.environ['FX_KIT_APP'];settings.mkdir(parents=True)
    (settings/'drums.json').write_text(json.dumps(dict(quantized=True)))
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
    window=Window(workers=False)
    def pump():
        deadline=time.monotonic()+.3
        while time.monotonic()<deadline:
            while Gtk.events_pending():Gtk.main_iteration_do(False)
            time.sleep(.01)
    try:
        pump();time.sleep(.5);pump()
        for width in (1600,1100,390):
            window.window.resize(width,850);pump()
            window.window.resize(width,600);pump();pump()
            assert window.window.get_size().height==600,window.window.get_size()
            assert window.window.get_size().width<=width,(width,window.window.get_size())
            window.command('next');pump()
            assert window.drums.grid.get_allocated_width()<=window.drums.get_allocated_width(),(width,window.drums.grid.get_allocated_width(),window.drums.get_allocated_width())
            left=window.drums_frame.get_allocation();right=window.mixer_frame.get_allocation()
            left_pos=window.drums_frame.translate_coordinates(window.body,0,0);right_pos=window.mixer_frame.translate_coordinates(window.body,0,0)
            if width>=1100:
                assert left_pos[1]==right_pos[1] and left_pos[0]<right_pos[0],(left_pos,right_pos)
                assert left.height==right.height,(left.height,right.height)
                if width>=1400:assert left.width<right.width,(left.width,right.width)
                else:assert abs(left.width-right.width)<=1,(left.width,right.width)
                assert window.drums_frame.title.get_allocated_height()==window.mixer_frame.title.get_allocated_height()
            else:assert left_pos[0]==right_pos[0] and left_pos[1]<right_pos[1],(left_pos,right_pos)
            assert len(window.midimix.mutes)==len(window.midimix.boxes)
            for index,frame in enumerate(window.midimix.boxes):
                volume=window.midimix.volumes[index];vu=window.midimix.vus[index];solo=window.midimix.solos[index]
                assert volume.get_orientation()==vu.get_orientation()==Gtk.Orientation.HORIZONTAL
                assert abs(volume.get_allocated_height()-vu.get_allocated_height())<=1
                assert solo.translate_coordinates(frame,0,0)[1]<volume.translate_coordinates(frame,0,0)[1]<vu.translate_coordinates(frame,0,0)[1]
                assert window.midimix.labels[index].translate_coordinates(frame,0,0)[1]<solo.translate_coordinates(frame,0,0)[1]
            field_positions=[box.translate_coordinates(window.drums,0,0) for box in window.drums.field_boxes]
            fields=window.drums.field_flows[0]
            if all(fields.group_width(row)<=fields.get_allocated_width() for row in fields.groups):
                assert len({pos[1] for pos in field_positions[:3]})==1,field_positions[:3]
            for _,control,*_ in window.drums.fields:
                if control is not window.drums.status:
                    assert control.get_allocated_width()<=control.get_preferred_width()[1]+2,(width,control.get_allocated_width(),control.get_preferred_width())
            rectangles=[(*box.translate_coordinates(window.drums,0,0),box.get_allocated_width(),box.get_allocated_height()) for box in window.drums.field_boxes]
            for index,(x,y,w,h) in enumerate(rectangles):
                for a,b,c,d in rectangles[index+1:]:
                    assert not (x<a+c and a<x+w and y<b+d and b<y+h),(width,(x,y,w,h),(a,b,c,d))
            assert not hasattr(window.drums,'record_button')
            assert window.drums.play_button.get_label()=='A · Start'
            heights=[control.get_allocated_height() for _,control,*_ in window.drums.fields if control is not window.drums.status]
            assert max(heights)<=30,heights
            assert len(set(heights))==1,heights
            assert all(button.get_allocated_height()==heights[0] for button in (window.drums.play_button,))
            assert not window.drums.status.is_ancestor(window.drums_frame)
            before=window.drums.status.get_allocation()
            window.drums.status.set_text('Errore dettagliato ' * 100);pump()
            after=window.drums.status.get_allocation()
            assert (before.width,before.height)==(after.width,after.height),((before.width,before.height),(after.width,after.height))
            from multi_loop import context_name
            assert window.selected.get_text()=='Chocolate → '+context_name(window.selection.selected)
            for frame,title,info in window.panels:
                assert frame.get_allocation().width<=width
                assert title.get_allocation().height>0
            positions=[frame.translate_coordinates(window.body,0,0) for frame,_,_ in window.panels]
            assert len(positions)==4
            if width>=1400:assert len({pos[1] for pos in positions})==1,positions
            elif width>=700:assert len({pos[1] for pos in positions})==2,positions
            else:assert len({pos[0] for pos in positions})==1,positions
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
            positions=[button.translate_coordinates(panel,0,0) for action,button in panel.buttons.items() if action!='clear']
            assert len({position[1] for position in positions})==1,positions
            assert panel.position.get_fraction()==.25
            assert panel.cycle.fraction==.25 and panel.cycle.state==4
            assert panel.position.get_text()=='2.00 / 8.00 s'
            for action,button in panel.buttons.items():
                if action=='next':continue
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
            assert [b.get_label() for b in panel.buttons.values()]==['A · REC/PLAY','B · DUB/↶','C · STOP/↻','D · Switch','C · ×']
        finally:receiver.close()
        window.looper_bank.update([dict(ready=True,state=4,loop_seconds=8,wet=.5)]*3,1)
        assert window.compact_panels[0].buttons['record_play'].get_sensitive()
        assert not window.compact_panels[1].buttons['record_play'].get_sensitive()
        assert not window.looper_bank.master_buttons['record_play'].get_sensitive()
        assert all(panel.buttons['next'].get_sensitive() and panel.title.get_sensitive() for panel in window.compact_panels)
        window.looper_bank.render_selection('drums')
        assert all(button.get_sensitive() for button in window.drums.drum_buttons.values())
        assert not window.compact_panels[0].buttons['record_play'].get_sensitive()
        window.looper_bank.render_selection(1)
        assert not any(button.get_sensitive() for button in window.drums.drum_buttons.values())
        assert window.compact_panels[0].buttons['record_play'].get_sensitive()
        for context,frame in window.looper_bank.context_frames.items():
            window.command('select:'+context);pump()
            assert frame.get_style_context().has_class('looper-selected'),context
            assert not window.looper_bank.master.get_style_context().has_class('looper-selected')
            assert all(not f.get_style_context().has_class('looper-selected') for f,_,_ in window.panels)
        window.command('select:0');pump()
        assert set(window.looper_bank.master_buttons)=={'record_play','overdub','pause','next'}
        assert window.looper_bank.master.get_style_context().has_class('looper-selected')
        assert all(not frame.get_style_context().has_class('looper-selected') for frame,_,_ in window.panels)
        for kind,action in (('rec','record_play'),('dub','overdub'),('transport','pause'),('clear','clear')):
            button=window.compact_panels[0].buttons[action]
            caption=window.looper_bank.guide_captions[kind]
            a=button.get_style_context().get_background_color(Gtk.StateFlags.NORMAL)
            b=caption.get_style_context().get_background_color(Gtk.StateFlags.NORMAL)
            assert a.to_string()==b.to_string(),(kind,a.to_string(),b.to_string())
        loops=[dict(ready=True,state=4,loop_seconds=length,loop_pos=position,wet=.5) for length,position in ((4.,1.),(12.,5.),(8.,3.))]
        state=window.drums.transport_state(loops)
        window.looper_bank.update(loops,0,state)
        assert window.looper_bank.master_panel.position.get_text()=='5.00 / 12.00 s'
        assert window.looper_bank.master_panel.cycle.fraction==5./12.
        master=window.looper_bank.master_panel
        master.update(dict(ready=True,state=4))
        for drum_action,master_action in (('start','record_play'),('pause','overdub'),('stop','pause')):
            drum=window.drums.drum_buttons[drum_action];button=master.buttons[master_action]
            a=drum.get_style_context().get_background_color(Gtk.StateFlags.NORMAL)
            b=button.get_style_context().get_background_color(Gtk.StateFlags.NORMAL)
            assert a.to_string()==b.to_string(),(drum_action,a.to_string(),b.to_string())
        assert window.drums.player.quantized
        assert json.loads(window.drums.player.settings.read_text())['quantized']
        # Every REC request, including while drums play, restarts the full count-in.
        from types import SimpleNamespace
        from unittest.mock import patch
        drums=window.drums
        from unittest.mock import Mock
        from gi.repository import Gst
        pipeline=Mock()
        with patch.object(drums,'send_engine') as send, patch.object(drums,'refresh_sync'), patch.object(drums,'play') as play, patch.object(drums,'stop') as stop:
            drums.player.player=pipeline
            drums.drums_transport('pause')
            assert drums.drums_paused
            pipeline.set_state.assert_called_with(Gst.State.PAUSED)
            drums.drums_transport('start')
            assert not drums.drums_paused
            pipeline.set_state.assert_called_with(Gst.State.PLAYING)
            play.assert_not_called()
            assert all(call.args==('select:drums',) for call in send.call_args_list)
            drums.drums_transport('stop');stop.assert_called_once()
            drums.player.player=None
            drums.drums_transport('start');play.assert_called_once_with(local=True)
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
        # The editor kits share the same bank with four columns instead of two.
        from looper_panel import LooperBank
        editor=Gtk.Window();scroll=Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
        bank=LooperBank(3,lambda *args:None,columns=4)
        scroll.add(bank);editor.add(scroll);editor.show_all()
        try:
            for width in (1100,390):
                editor.resize(width,600);pump();pump()
                states=[dict(ready=True,state=5,loop_seconds=300.,loop_pos=100.,
                             in_peak_meter=.5,out_peak_meter=1.1,wet=.5)]*4
                bank.update(states,0);pump()
                cards=[bank.master,*[frame for frame,_,_ in bank.panels]]
                positions=[frame.translate_coordinates(bank,0,0) for frame in cards]
                if width==1100:assert len({y for x,y in positions})==2,positions
                else:assert len({x for x,y in positions})==1,positions
                assert editor.get_size().width==width,editor.get_size()
                assert all(x+frame.get_allocated_width()<=width
                           for (x,y),frame in zip(positions,cards))
                legend=bank.guide_captions['select'].get_parent().get_parent().get_parent()
                assert legend.translate_coordinates(bank,0,0)[1]>max(y+frame.get_allocated_height() for (x,y),frame in zip(positions,cards))
                heights=[button.get_allocated_height() for button in bank.master_buttons.values()]
                assert len(set(heights))==1 and min(heights)<=32,heights
                widths=[button.get_allocated_width() for button in bank.master_buttons.values()]
                assert abs(widths[0]-widths[1])<=1,widths
                assert bank.master_buttons['record_play'].get_sensitive()
                assert bank.master_buttons['overdub'].get_sensitive()
                assert bank.master_buttons['pause'].get_sensitive()
                assert bank.master_panel.cycle.fraction==100./300.
                if width==1100:assert len({frame.get_allocated_height() for frame in cards})==1
                print('Four-column shared bank:',width,'OK',flush=True)
        finally:editor.destroy()
    finally:window.window.destroy();pump()
