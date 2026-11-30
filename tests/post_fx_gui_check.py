"""Exercise the actual opt-in Carla rack on the routing smoke test's JACK server."""
import shutil
import sys
import time
import subprocess
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk
from post_fx_controls import PostFxControls
from types import SimpleNamespace
from pathlib import Path
from post_fx import DRUMS,Rack
from routing_popup import RoutingMap
from routing_model import MONITOR_CLIENT
from device_settings import bypassed_sources


def check_post_fx(repo, temporary, config, graph, log, apply, check_audio):
    from output_level import OUTPUT_CLIENT, bus_ports
    root=temporary/'kit'
    (root/'config').mkdir(parents=True,exist_ok=True)
    shutil.copy2(repo/'apps/tlzoom-kit/config/openbox.xml',root/'config/openbox.xml')
    profile=config['effect_control']['devices']['carla']
    profile['native_editor']['command']=[sys.executable,str(repo/'runtime/carla_editor.py')]
    config['effect_control']['devices']['guitarix']['bind_library']='/opt/fx-kit/runtime/loopback-bind.so'
    import gfx_control
    gfx_control.BASE=Path('/opt/fx-kit')
    shim=Path('/opt/fx-kit/runtime/jack-client-name.so')
    if not shim.is_file():shim=repo/'.cache-build/jack-client-name.so'
    config['effect_control']['devices']['gfx']['jack_name_library']=str(shim)
    notices=[]
    window=Gtk.Window()
    racks={number:Rack(number) for number in (*range(1,5),DRUMS)}
    status=SimpleNamespace(notify=notices.append)
    controls={number:PostFxControls(window,root,temporary/'run',log,status,config,rack)
              for number,rack in racks.items()}
    diagram=RoutingMap();diagram.config=config;diagram.modules={
        'TLZoom_Looper'+(f'_{number}' if number>1 else ''):
        dict(label=f'Loop {number}',loop_number=number,column=2,heading='LOOP')
        for number in range(1,5)}
    loop_clients=list(diagram.modules)
    diagram.modules['TLZoom_Drums']=dict(label='Batteria',column=2,order=20,heading='LOOP')
    diagram.sources=('TLZoom_Drums',)
    diagram.attach_post_fx(controls)
    body=Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    for control in controls.values():body.pack_start(control,False,False,0)
    body.pack_start(diagram,True,True,0)
    window.add(body)

    def wait_for(predicate):
        deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            while Gtk.events_pending():Gtk.main_iteration_do(False)
            for control in controls.values():control.poll()
            if predicate():return
            time.sleep(.04)
        log.seek(0)
        diagnostics={}
        for number,control in controls.items():
            pane=control.editor.pane
            if pane:
                windows=subprocess.check_output(['wmctrl','-lpG'],env=pane.env,text=True)
                diagnostics[number]=(control.route,pane.window_id,windows)
        raise AssertionError((notices,diagnostics,log.read().decode(errors='replace')[-3000:]))

    try:
        window.show_all()
        diagram.update(graph.read())
        while Gtk.events_pending():Gtk.main_iteration_do(False)
        nodes={node.get('client'):node for node in diagram.layout['nodes'] if node.get('client')}
        rack_clients={**dict(enumerate(loop_clients,1)),DRUMS:'TLZoom_Drums'}
        for number,client in rack_clients.items():
            loop=nodes[client];post=nodes[racks[number].client]
            assert (loop['y'],loop['width'],loop['height'])==(post['y'],post['width'],post['height'])
            assert loop['x']+loop['width']==post['x']
            assert post['bypassed']
            row=diagram.post_controls[client]
            x,y=row.translate_coordinates(diagram.actions,0,0)
            assert x>post['x']+post['width']/2
            assert abs((y+row.get_allocated_height()/2)-(post['y']+post['height']/2))<=1
            assert not any(source==loop['id'] for source,_ in diagram.layout['draw_edges'])
            assert any(source==post['id'] for source,_ in diagram.layout['draw_edges'])
        assert len(diagram.post_controls)==5
        assert set(diagram.bypass_buttons)=={'TLZoom_Drums'}
        assert {node['client'] for node in diagram.layout['nodes'] if node.get('client','').startswith('FXKit_PostFX_')}=={r.client for r in racks.values()}
        assert all(control.editor.process is None and not racks[number].current(root) for number,control in controls.items())
        buttons={number:diagram.post_controls[client].get_children() for number,client in rack_clients.items()}
        assert buttons[DRUMS][0].get_label()=='POST FX' and not buttons[DRUMS][1].get_sensitive()
        for number in (1,3):
            buttons[number][0].set_active(True)
            rack=racks[number];editor=controls[number].editor
            controls[number].poll()
            assert editor.dialog.get_opacity()==0 and not editor.dialog.get_focus_on_map()
            assert not editor.dialog.get_decorated()
            wait_for(lambda:rack.current(root) and editor.pane.window_id
                     and all(port in graph.read() for port in rack.inputs+rack.outputs))
            assert controls[number].power.get_active() and buttons[number][1].get_sensitive()
            assert not editor.visible()
        assert not buttons[2][0].get_active() and not buttons[4][0].get_active()
        editor=controls[3].editor
        buttons[3][1].clicked()
        assert controls[3].popup.get_visible() and not editor.visible()
        assert set(controls[3].panel.profiles)=={'carla','gfx','guitarix'}
        controls[3].panel.native_button.clicked()
        assert editor.visible() and editor.dialog.get_opacity()==1
        assert editor.dialog.get_decorated()
        editor.hide()
        controls[3].hide_panel()
        assert not controls[3].popup.get_visible() and racks[3].current(root)

        for direct in (True,False):
            ports=apply({1,3},direct=direct)
            diagram.update(ports)
            assert [node['bypassed'] for node in sorted(
                (node for node in diagram.layout['nodes'] if 'bypassed' in node),
                key=lambda node:node['label'])]==[True,False,True,False,True]
            monitor=next(node for node in diagram.layout['nodes'] if node.get('client')==MONITOR_CLIENT)
            monitor_routes=[(source,target) for source,target in diagram.layout['draw_edges'] if source==monitor['id']]
            assert monitor_routes
            assert all(diagram.layout['bypasses'][edge]==monitor['y']+monitor['height']/2 for edge in monitor_routes)
            assert not any(source[1].startswith('TLZoom_Looper') for source,_ in diagram.layout['draw_edges'])
            for channel,output in enumerate(bus_ports(ports,OUTPUT_CLIENT,False),1):
                assert set(ports[output]['connections'])=={
                    f'TLZoom_Drums:out_{channel}',racks[1].outputs[channel-1],
                    racks[3].outputs[channel-1],f'TLZoom_Looper_2:common_out_{channel}',
                    f'TLZoom_Looper_4:common_out_{channel}',
                    'DeviceIn:capture_2' if direct else profile['audio_editor']['outputs'][channel-1]}
                assert ports[racks[1].inputs[channel-1]]['connections']==[f'TLZoom_Looper:common_out_{channel}']
                assert ports[racks[3].inputs[channel-1]]['connections']==[f'TLZoom_Looper_3:common_out_{channel}']
            check_audio()
            diagram.bypass_buttons['TLZoom_Drums'].clicked()
            assert bypassed_sources()=={'TLZoom_Drums','TLZoom_Looper'}
            muted=apply({1,3},direct=direct)
            for channel,output in enumerate(bus_ports(muted,OUTPUT_CLIENT,False),1):
                assert f'TLZoom_Drums:out_{channel}' not in muted[output]['connections']
                assert racks[1].outputs[channel-1] in muted[output]['connections']
                assert racks[3].outputs[channel-1] in muted[output]['connections']
                assert muted[racks[1].inputs[channel-1]]['connections']==[f'TLZoom_Looper:common_out_{channel}']
            diagram.bypass_buttons['TLZoom_Drums'].clicked()
            assert bypassed_sources()=={'TLZoom_Looper'}
            apply({1,3},direct=direct)
            check_audio()

        process=controls[1].editor.process
        buttons[1][0].set_active(False)
        assert process.poll() is None and not racks[1].current(root)
        apply({3},direct=True)
        wait_for(lambda:process.poll() is not None)
        assert not controls[1].power.get_active() and not buttons[1][1].get_sensitive()
        assert racks[3].current(root) and buttons[3][0].get_active()
        ports=apply({3},direct=True)
        assert not any(port.startswith(racks[1].client+':') for port in ports)
        for channel,output in enumerate(bus_ports(ports,OUTPUT_CLIENT,False),1):
            assert f'TLZoom_Looper:common_out_{channel}' in ports[output]['connections']
        assert (root/'state/native'/racks[1].device/'session.carxp').is_file()
        check_audio()
        import socket
        with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as sender:
            sender.sendto(b'post-fx-toggle',str(controls[1].path))
        wait_for(lambda:racks[1].current(root) and buttons[1][1].get_sensitive())
        buttons[1][1].clicked()
        controls[1].panel.device_selector.set_active_id('guitarix')
        wait_for(lambda:controls[1].device=='guitarix')
        wait_for(lambda:racks[1].current(root) and controls[1].panel.state)
        available={number:rack.current(root) for number,rack in racks.items() if rack.current(root)}
        ports=apply(available,direct=True)
        gx_inputs=available[1]['inputs']
        assert gx_inputs[0]==gx_inputs[1]
        assert set(ports[gx_inputs[0]]['connections'])=={'TLZoom_Looper:common_out_1','TLZoom_Looper:common_out_2'}
        buttons[1][0].set_active(False)
        apply({3},direct=True)
        wait_for(lambda:controls[1].panel is None)
        assert racks[1].current(root) is None and racks[3].current(root)
        for number in (2,4):
            assert not buttons[number][1].get_sensitive()
            buttons[number][0].set_active(True)
            wait_for(lambda:racks[number].current(root))
            buttons[number][1].clicked()
            controls[number].panel.device_selector.set_active_id('gfx')
            wait_for(lambda:controls[number].device=='gfx')
            wait_for(lambda:racks[number].current(root) and controls[number].panel.state)
        first=racks[2].current(root);second=racks[4].current(root)
        assert first['pid']!=second['pid'] and set(first['outputs']).isdisjoint(second['outputs'])
        panel=controls[2].panel
        effect=next(item for item in panel.state['effects'] if item['toggle_available'])
        panel.cards[effect['slot']][1].clicked()
        wait_for(lambda:any(item['slot']==effect['slot'] and item['enabled']!=effect['enabled']
                            for item in panel.state.get('effects',[])))
        assert racks[4].current(root)==second
        drum_rack=racks[DRUMS]
        with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as sender:
            sender.sendto(b'post-fx-toggle',str(controls[DRUMS].path))
        wait_for(lambda:drum_rack.current(root) and controls[DRUMS].panel.state)
        available={number:state for number,rack in racks.items() if (state:=rack.current(root))}
        for direct in (True,False):
            ports=apply(available,direct=direct)
            diagram.update(ports)
            assert not next(node['bypassed'] for node in diagram.layout['nodes']
                            if node.get('post_loop')=='TLZoom_Drums')
            for channel,output in enumerate(bus_ports(ports,OUTPUT_CLIENT,False),1):
                assert ports[drum_rack.inputs[channel-1]]['connections']==[f'TLZoom_Drums:out_{channel}']
                assert drum_rack.outputs[channel-1] in ports[output]['connections']
                assert f'TLZoom_Drums:out_{channel}' not in ports[output]['connections']
        process=controls[DRUMS].editor.process
        buttons[DRUMS][0].set_active(False)
        assert process.poll() is None
        del available[DRUMS]
        apply(available,direct=True)
        wait_for(lambda:process.poll() is not None)
        assert not buttons[DRUMS][1].get_sensitive()
        assert racks[4].current(root)==second
        print('Post FX: Carla, Guitarix and concurrent ToneLib GFX; per-loop routing, effect controls and bypass OK')
    finally:
        for control in controls.values():control.close()
        window.destroy()
