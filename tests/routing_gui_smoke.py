"""Audio-only routing window: real GTK drawing, independent sizing and worker cleanup."""
import json,os,subprocess,sys,time,tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk,Gdk,GLib
from routing_popup import RoutingsButton
import device_settings
directory=tempfile.TemporaryDirectory()
os.environ['XDG_CONFIG_HOME']=directory.name
os.environ['XDG_RUNTIME_DIR']=directory.name
ports={}
for channel in (1,2):
    links=[('Guitar','FX'),('Drums','Speakers')]
    links += [('FX',f'Loop {n}') for n in range(1,5)]
    links += [(f'Loop {n}','Speakers') for n in range(1,5)]
    for source,target in links:
        source=f'{source}:out{channel}';target=f'{target}:in{channel}'
        ports.setdefault(source,dict(audio=True,output=True,connections=[]))['connections'].append(target)
        ports.setdefault(target,dict(audio=True,output=False,connections=[]))['connections'].append(source)
for channel in (1,2):
    ports[f'Guitar:out{channel}']['physical']=True
    ports[f'Speakers:in{channel}']['physical']=True
    ports[f'USB:capture_{channel}']=dict(audio=True,physical=True,output=True,connections=[])
    ports[f'USB:playback_{channel}']=dict(audio=True,physical=True,output=False,connections=[])
for channel in (3,4):
    ports[f'USB:capture_{channel}']=dict(audio=True,physical=True,output=True,connections=[])
device_settings.save(direct_input=['Guitar:out1','Guitar:out2'],direct_output=['Speakers:in1','Speakers:in2'])
script='import time\nfor _ in range(100):\n print('+repr(json.dumps(dict(ports=ports)))+',flush=True);time.sleep(.1)\n'
original=subprocess.Popen
errors=[]
button=RoutingsButton(SimpleNamespace(notify=errors.append))
contexts=[]
button.bind_context('routing',contexts.append)
button.map.internal={'FX':'Effetti','Drums':'Batteria',**{f'Loop {n}':f'Loop {n}' for n in range(1,5)}}
button.map.modules={name:dict(label=label,column=1 if name=='FX' else 2,order=99 if name=='Drums' else index,
                            heading='EFFETTI' if name=='FX' else 'LOOP / BATTERIA')
                    for index,(name,label) in enumerate(button.map.internal.items())}
button.map.sources=('Drums',)
for number in range(1,5):
    button.map.modules[f'Loop {number}']['loop_number']=number
window=Gtk.Window();window.add(button);window.show_all()
def pump(seconds=.3):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        while Gtk.events_pending():Gtk.main_iteration_do(False)
        time.sleep(.005)
def children(widget):
    yield widget
    if isinstance(widget,Gtk.Container):
        for child in widget.get_children():yield from children(child)
try:
    with patch('routing_popup.subprocess.Popen',lambda args,**kwargs:original([sys.executable,'-c',script],**kwargs)):
        for width in (1180,390):
            window.resize(width,80);pump();button.set_active(True);pump(.5)
            assert len(button.map.layout['edges'])==10
            monitor=window.get_display().get_monitor_at_window(window.get_window()).get_workarea()
            popup_width,popup_height=button.popup.get_size()
            assert popup_width==min(button.map.layout['width']+22,monitor.width-24)
            controls_height=button.chocolate_button.get_preferred_height()[1]+8
            assert popup_height==min(max(220,button.map.layout['height']+22+controls_height),monitor.height-48)
            assert all(('input',f'USB:capture_{n}') in button.map.buttons for n in range(1,5))
            nodes={node['label']:node for node in button.map.layout['nodes']}
            assert nodes['Batteria']['column']==nodes['Loop 4']['column']
            assert nodes['Batteria']['y']>nodes['Loop 4']['y']
            drums_id=nodes['Batteria']['id']
            output_ids={node['id'] for node in nodes.values() if node['role']=='output'}
            assert {target for source,target,_ in button.map.layout['edges'] if source==drums_id}<=output_ids
            assert not any(isinstance(child,(Gtk.ComboBox,Gtk.CheckButton)) for child in children(button.popup))
            def geometry():
                return ({node['id']:tuple(node[key] for key in ('x','y','width','height')) for node in button.map.layout['nodes']},
                        (button.map.layout['width'],button.map.layout['height']),
                        {ident:(control,tuple(control.translate_coordinates(button.map,0,0)),control.get_allocated_width(),control.get_allocated_height())
                         for ident,control in button.map.buttons.items()})
            stacks={}
            for node in button.map.layout['nodes']:
                stacks.setdefault(node['column'],[]).append(node)
            centres=[(min(node['y'] for node in stack)+
                      max(node['y']+node['height'] for node in stack))/2
                     for stack in stacks.values()]
            assert len(centres)==4 and max(centres)==min(centres),centres
            original_geometry=geometry()
            button.map.update_cycles(
                [dict(ready=True,state=state,loop_pos=position,loop_seconds=4.)
                 for state,position in ((2,.5),(4,1.),(5,2.),(14,3.))],(.25,4,True,2.))
            cycles=button.map.cycles
            assert set(cycles)=={'Loop 1','Loop 2','Loop 3','Loop 4','Drums'}
            assert cycles['Loop 1'].state==2
            assert cycles['Loop 3'].state==5
            pump(.12)
            assert cycles['Loop 2'].progress.value>.25
            assert cycles['Loop 3'].progress.value>.5
            assert cycles['Drums'].progress.value>.25
            assert cycles['Loop 4'].progress.value==.75
            assert geometry()==original_geometry
            button.map.update_cycles([], (0.,14,False,0.))
            assert all(not cycle.ready for cycle in cycles.values())
            channel_1=('input','USB:capture_1')
            channel_2=('input','USB:capture_2')
            stereo=('input','USB:capture_1\nUSB:capture_2')
            button.map.buttons[channel_2].clicked()
            assert not contexts
            button.map.pair_buttons[channel_2].clicked()
            assert stereo in button.map.buttons and channel_1 not in button.map.buttons
            assert button.map.buttons[stereo].get_active()
            assert device_settings.load()['direct_input']==['USB:capture_1','USB:capture_2']
            button.map.pair_buttons[stereo].clicked()
            assert channel_1 in button.map.buttons and channel_2 in button.map.buttons
            assert button.map.buttons[channel_1].get_active()
            assert ['USB:capture_1','USB:capture_2'] not in device_settings.load()['input_groups']
            button.map.buttons[('input','Guitar:out1\nGuitar:out2')].clicked()
            assert not contexts
            # Grouping replaces endpoint widgets, so compare geometry from here.
            pump()
            original_geometry=geometry()
            for role,selected in (('input',['USB:capture_1']),('output',['USB:playback_1','USB:playback_2'])):
                node=next(node for node in button.map.layout['nodes'] if node.get('ports')==selected)
                control=button.map.buttons[node['id']]
                control.grab_focus();control.activate();pump(.35)
                persisted=device_settings.load()['direct_'+role]
                if role=='input':assert persisted==selected
                else:assert selected in persisted
                active=[node for node in button.map.layout['nodes'] if node['role']==role and node.get('selected')]
                assert selected in [node['ports'] for node in active]
                assert len(active)==(1 if role=='input' else 2)
                assert geometry()==original_geometry,'Selection moved the nodes'
            if button.timer:GLib.source_remove(button.timer);button.timer=None
            import copy
            disconnected=copy.deepcopy(ports)
            for data in disconnected.values():data['connections']=[]
            button.map.update(disconnected);pump(.15)
            assert geometry()==original_geometry,'Disconnecting audio moved the nodes'
            assert not button.map.layout['edges']
            rewired=copy.deepcopy(disconnected)
            for source,target in (('USB:capture_1','FX:in1'),('Drums:out1','USB:playback_1'),('FX:out1','Loop 4:in1'),('Loop 4:out1','USB:playback_1')):
                rewired[source]['connections'].append(target);rewired[target]['connections'].append(source)
            button.map.update(rewired);pump(.15)
            assert geometry()==original_geometry,'Reconnecting audio moved the nodes'
            assert len(button.map.layout['edges'])==4
            assert all(b.get_can_focus() for b in button.map.buttons.values())
            from output_level import level_db
            cards=list(button.map.output_controls.values())
            assert len(cards)==2
            cards[0].slider.set_value(-3.);cards[1].slider.set_value(-12.)
            assert level_db(cards[0].names)==-3. and level_db(cards[1].names)==-12.
            assert geometry()==original_geometry,'Volume moved the nodes'
            state=dict(ready=True,outputs=[dict(ports=cards[1].names,peaks=[-20.,1.])])
            with patch('output_level.read_state',return_value=state):button.map.update_levels()
            assert cards[1].meters[0].get_fraction()>0 and cards[1].meters[1].get_style_context().has_class('clip')
            assert all(meter.get_fraction()==0 for meter in cards[0].meters)
            before=window.get_size();button.popup.resize(width,550);pump()
            assert button.popup.get_allocated_width()<=width
            assert window.get_size()==before
            for node in button.map.layout['nodes']:
                control=button.map.widgets.get(node['id'])
                if control is not None:
                    x,y=control.translate_coordinates(button.map,0,0)
                    dx=max(0,(button.map.get_allocated_width()-button.map.layout['width'])/2)
                    dy=max(0,(button.map.get_allocated_height()-button.map.layout['height'])/2)
                    assert abs(x-node['x']-dx)<=1 and abs(y-node['y']-dy)<=1,(node,x,y,dx,dy)
                    assert control.get_allocated_width()==node['width']
                    assert control.get_allocated_height()==node['height'],(node['id'],control.get_allocated_height(),node['height'])
            native=button.popup.get_window()
            Gdk.pixbuf_get_from_window(native,0,0,native.get_width(),native.get_height()).savev(str(ROOT/f'.cache-build/routing-audio-{width}.png'),'png',[],[])
            button.close();pump()
            assert button.process is None and not button.get_active()
            device_settings.save(direct_input=['Guitar:out1','Guitar:out2'],direct_output=['Speakers:in1','Speakers:in2'])
        button.chocolate_button.clicked()
        assert contexts==['routing']
        # A disappearing selected endpoint is removed without silently choosing another.
        device_settings.save(direct_output=['USB:playback_1','USB:playback_2'])
        button.map.update({name:data for name,data in ports.items() if name!='USB:playback_2'})
        assert not any(node.get('selected') for node in button.map.layout['nodes'] if node['role']=='output')
        button.map.config=dict(jack_client='Loop',osc_port=9951,instances=4,direct_pre_monitor=True)
        button.map.update(ports)
        nodes={node['label']:node for node in button.map.layout['nodes']}
        assert nodes['Monitor']['column']==nodes['Loop 1']['column']
        assert nodes['Monitor']['y']<nodes['Loop 1']['y']
        monitor_button=button.map.monitor_button
        assert monitor_button.get_active()
        monitor_button.clicked();assert not device_settings.monitor_enabled()
        monitor_button.clicked();assert device_settings.monitor_enabled()
        # Hotplug grows and shrinks the input column; a small viewport compacts
        # it without losing channels or allowing GTK controls to overlap.
        for count in (4,12,4):
            button.ports={f'USB:capture_{n}':dict(audio=True,physical=True,output=True,connections=[])
                          for n in range(1,count+1)}
            button.popup.show_all();button.render();pump()
            for width,height in ((1180,800),(390,550)):
                button.popup.resize(width,height);pump()
                inputs=sorted((node for node in button.map.layout['nodes'] if node['role']=='input'),key=lambda node:node['y'])
                assert len(inputs)==count
                for node in inputs:
                    control=button.map.widgets[node['id']]
                    assert control.get_allocated_height()==node['height'],(count,width,node,control.get_allocated_height(),control.get_preferred_height())
                    assert control.get_allocated_height()>=28
                for first,second in zip(inputs,inputs[1:]):
                    assert second['y']>=first['y']+first['height']+4
                native=button.popup.get_window()
                Gdk.pixbuf_get_from_window(native,0,0,native.get_width(),native.get_height()).savev(
                    str(ROOT/f'.cache-build/routing-inputs-{count}-{width}.png'),'png',[],[])
        button.close()
    assert not errors,errors
    print('Audio flows, drums, desktop/mobile window sizing and worker cleanup OK')
finally:window.destroy();pump(.05);directory.cleanup()
