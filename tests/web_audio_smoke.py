"""Verify HTTP -> shared controllers -> real audio engines and scene readback."""
import json
import os
import re
import subprocess
from pathlib import Path
import runpy
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

errors=[]


def check_gfx_window(wait, command):
    from app_resources import application_root

    session = json.loads((application_root()/'state/native/gfx.json').read_text())
    display = dict(os.environ, DISPLAY=session['display'], XAUTHORITY=session['xauthority'])
    window = hex(session['window'])

    def size(target):
        result = subprocess.check_output(['xwininfo', target, *([] if target == '-root' else [window])],
                                         env=display, text=True)
        return tuple(int(re.search(rf'{field}: (\d+)', result)[1]) for field in ('Width','Height'))

    command('native-editor')
    wait(lambda _: '0, 0, 0, 0' in subprocess.check_output(
        ['xprop','-id',window,'_NET_FRAME_EXTENTS'],env=display,text=True)
        and size('-id')==size('-root'))
    outer = next(row.split()[0] for row in subprocess.check_output(['wmctrl','-l'],text=True).splitlines()
                 if 'FX-Kit · ToneLib GFX' in row)
    def no_shadow(_):
        hint=subprocess.check_output(['xprop','-id',outer,'_GTK_FRAME_EXTENTS'],text=True)
        return 'not found' in hint or 'no such atom' in hint or '0, 0, 0, 0' in hint
    wait(no_shadow, 5)
    allowed = subprocess.check_output(['xprop','-id',outer,'_NET_WM_ALLOWED_ACTIONS'],text=True)
    assert '_NET_WM_ACTION_MINIMIZE' in allowed and '_NET_WM_ACTION_RESIZE' in allowed, allowed
    # Openbox still advertises Close; the protected shell must handle the request
    # by minimizing, keeping the owned audio editor alive.
    original_pid = session['pid']
    subprocess.run(['wmctrl','-ic',outer],check=True)
    time.sleep(.2)
    os.kill(original_pid,0)
    command('native-editor')
    assert json.loads((application_root()/'state/native/gfx.json').read_text())['pid'] == original_pid
    print('PASS: protected Xephyr shell hides its Close control; close requests preserve the effect and allow reopening')
    initial = size('-root')
    subprocess.run(['wmctrl','-ir',outer,'-e','0,-1,-1,1250,800'],check=True)
    try:
        wait(lambda _: size('-root')!=initial and size('-id')==size('-root'), 5)
    except AssertionError as exc:
        outer_info=subprocess.check_output(['xwininfo','-id',outer],text=True)
        raise AssertionError(f'GFX resize: initial={initial}, root={size("-root")}, inner={size("-id")}\n{outer_info}') from exc


def check_gfx_controls(api,wait,command):
    # Insert two unassigned native effects in the disposable profile; existing
    # controller assignments must keep addressing their original targets.
    import shutil
    from test_gfx_bindings import inserted_effect_preset
    seed=Path(os.environ['XDG_CONFIG_HOME'])/'Gadwin'
    if not seed.exists():shutil.copytree('/opt/fx-kit/native/gfx-profile/Gadwin',seed)
    (seed/'Shared/presets_4.0/patch_006.tlgfx').write_bytes(inserted_effect_preset())
    command('device',device='gfx')
    gfx=wait(lambda s:s['effects']['device']=='gfx' and s['effects']['state'].get('connected'))
    gfx_state=gfx['effects']['state']
    assert gfx_state['patch_count']==128 and len(gfx_state['effects'])>1
    slots=[item['slot'] for item in gfx_state['effects']]
    previous=slots[slots.index(gfx_state['effect_slot'])-1]
    command('effect',command={'op':'effect-previous'})
    gfx=wait(lambda s:s['effects']['state'].get('effect_slot')==previous)
    effect=next(item for item in gfx['effects']['state']['effects'] if item['toggle_available'])
    request=dict(op='toggle', patch=gfx['effects']['state']['patch_number'],
                 slot=effect['slot'], effect_id=effect['id'])
    command('effect',command=request)
    wait(lambda s:any(item['slot']==effect['slot'] and item['enabled']!=effect['enabled']
                      for item in s['effects']['state'].get('effects', ())))
    command('effect',command=dict(op='patch-select',number=7))
    shifted=wait(lambda s:s['effects']['state'].get('patch_number')==7
                 and s['effects']['state']['effects'][-1].get('controller')==4)['effects']['state']
    assert [item['controller'] for item in shifted['effects']]==[0,1,None,2,None,3,4]
    for slot in (0,1,6):
        before=wait(lambda s:s['effects']['state']['effects'][slot].get('toggle_available'))['effects']['state']
        request=dict(op='toggle',patch=7,slot=slot,effect_id=before['effects'][slot]['id'])
        for enabled in (not before['effects'][slot]['enabled'],before['effects'][slot]['enabled']):
            print('Verifying controller:',slot,enabled, before['effects'][slot].get('controller'),flush=True)
            command('effect',command=request)
            result=wait(lambda s:s['effects']['state']['effects'][slot]['enabled']==enabled)['effects']['state']
            assert all(effect['enabled']==before['effects'][i]['enabled'] for i,effect in enumerate(result['effects']) if i!=slot)
    print('PASS: original controller assignments still toggle only the requested effect after two inserted effects, including Spring Rvb')
    if os.environ.get('FX_KIT_TEST_DESKTOP'):
        check_gfx_window(wait, command)


def verify():
    session=None
    def api(path,value=None):
        request=Request(session['origin']+'/api/'+path,
                        data=json.dumps(value).encode() if value is not None else None,
                        headers={'Authorization':'Bearer '+session['token'],'Content-Type':'application/json'})
        with urlopen(request,timeout=8) as response:return json.load(response)
    def wait(check,seconds=25):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            state=api('state')
            if check(state):return state
            time.sleep(.08)
        raise AssertionError('Engine state did not converge: '+str(state.get('engine',{}).get('error') or state.get('effects',{}).get('error') or state.get('status')))
    def command(kind,**values):return api('command',dict(kind=kind,**values))
    try:
        manifest=Path('/tmp/fx-kit-web-probe.json');deadline=time.monotonic()+30
        while not manifest.exists() and time.monotonic()<deadline:time.sleep(.1)
        session=json.loads(manifest.read_text())
        with urlopen(session['origin']+'/',timeout=8) as response:
            from platform_info import application_title
            title=f"<title>{application_title("FX-Kit "+os.environ["FX_KIT_RUNTIME_VERSION"])}</title>".encode()
            assert title in response.read()
        wait(lambda s:s.get('ready') and s['effects']['state'].get('connected'))
        wait(lambda s:s['output_levels'].get('jack')=={'buffer_frames':256,'sample_rate':48000})
        if os.environ.get('FX_KIT_TEST_CONTROLLER_ONLY'):
            check_gfx_controls(api,wait,command)
            return
        catalog=api('catalog');assert catalog['instances']==4 and catalog['kits']
        settings=dict(tempo=132,db=-19.25,stop_fade_seconds=0,intro=0,bars=1,quantized=False)
        command('drum-settings',settings=settings)
        wait(lambda s:all(s['drums']['settings'][k]==v for k,v in settings.items()))
        command('drums', action='start')
        # The lightweight Web fixture starts the mixer without the desktop routing launcher.
        def wire_drums(_):
            ports = api('routing')['ports']
            outputs = sorted(name for name, info in ports.items()
                             if name.startswith('TLZoom_Drums:') and info['audio'] and info['output'])
            if len(outputs) != 2:
                return False
            for channel, source in enumerate(outputs, 1):
                target = f'FXKit_Output:input_{channel}'
                if target not in ports[source]['connections']:
                    subprocess.run(['jack_connect', source, target], check=True)
            return True

        wait(wire_drums, 4)
        audible = wait(lambda s: s['drums']['activity']=='playing' and s['drums']['output_db'] > -45)
        command('drum-settings', settings={'db': -36})
        wait(lambda s: s['drums']['activity']=='playing' and s['drums']['settings']['db'] == -36
             and -85 < s['drums']['output_db'] < audible['drums']['output_db'] - 9)
        command('drum-settings', settings={'db': 6})
        wait(lambda s: s['drums']['activity']=='playing' and s['drums']['settings']['db'] == 6
             and s['drums']['output_db'] > audible['drums']['output_db'] + 12)
        command('drums', action='stop')
        wait(lambda s: s['drums']['activity']=='stopped' and s['drums']['output_db'] <= -120)
        command('drum-settings', settings={'db': settings['db']})
        command('loop',loop=1,action='record_play');wait(lambda s:s['loops'][0]['state']==2)
        time.sleep(.45)
        command('loop',loop=1,action='record_play')
        saved=wait(lambda s:s['loops'][0]['state']==4 and s['loops'][0]['loop_seconds']>.35)
        assert isinstance(saved['loops'][0]['output_db'], (int, float))
        length=saved['loops'][0]['loop_seconds']
        command('master',action='pause')
        wait(lambda s:s['loops'][0]['state']==14 and s['loops'][0].get('paused') and s['master'].get('paused'))
        command('master',action='pause')
        wait(lambda s:s['loops'][0]['state']==4 and not s['loops'][0].get('paused') and not s['master'].get('paused'))
        try:
            command('loop-volume', loop=1, db=6)
        except HTTPError as error:
            assert error.code == 400
        else:
            raise AssertionError('SooperLooper accepted boost beyond unity')
        command('loop-volume',loop=1,db=-12.3456)
        expected=10**(-12.3456/20)
        wait(lambda s:abs(s['loops'][0].get('wet',1)-expected)<1e-5)
        command('loop-record-mode',loop=1,enabled=False)
        wait(lambda s:s['loops'][0].get('wait_loop') is False)
        command('loop',loop=1,action='overdub');wait(lambda s:s['loops'][0]['state']==5)
        command('loop',loop=1,action='overdub');wait(lambda s:s['loops'][0]['state']==4)
        fx=api('state')['effects']['state']
        command('effect',command=dict(op='parameters',patch=fx['patch_number'],slot=fx['effect_slot']))
        state=wait(lambda s:bool(s['effects']['state'].get('parameter_editor')))
        definition=state['effects']['state']['parameter_editor']
        assert definition['parameters']
        parameter=next(p for p in definition['parameters'] if not p.get('readonly') and not p.get('options') and p['max']>p['min'])
        value=parameter['min'] if parameter['value']!=parameter['min'] else min(parameter['max'],parameter['min']+parameter.get('step',1))
        command('effect',command=dict(op='set-parameters',patch=definition['patch'],slot=definition['slot'],effect_id=definition['effect_id'],values={str(parameter['id']):value}))
        wait(lambda s:any(p['id']==parameter['id'] and abs(p['value']-value)<.02 for p in s['effects']['state'].get('parameter_editor',{}).get('parameters',[])))
        command('master',action='stop');wait(lambda s:all(l['state'] in (0,14) and not l.get('transport_busy') and not l.get('paused') for l in s['loops']))
        command('scene',action='save',name='Web QA')
        scene_state=wait(lambda s:not s['scenes_busy'] and any(e['name']=='Web QA' for e in s['scenes']),40)
        request=Request(session['origin']+'/api/scene/export',data=json.dumps(dict(name='Web QA')).encode(),
                        headers={'Authorization':'Bearer '+session['token'],'Content-Type':'application/json'})
        with urlopen(request,timeout=60) as response:
            archive=response.read()
            assert response.headers['Content-Type']=='application/octet-stream'
        wait(lambda s:not s['scenes_busy'])
        request=Request(session['origin']+'/api/scene/import',data=archive,
                        headers={'Authorization':'Bearer '+session['token'],'Content-Type':'application/octet-stream'})
        with urlopen(request,timeout=60) as response:assert json.load(response)['ok']
        wait(lambda s:not s['scenes_busy'] and any(e['name']=='Web QA (2)' for e in s['scenes']),40)
        command('scene',action='load',name='Web QA (2)')
        wait(lambda s:not s['scenes_busy'] and abs(s['loops'][0]['loop_seconds']-length)<.03,40)
        command('scene',action='delete',name='Web QA (2)',confirmed=True)
        wait(lambda s:not s['scenes_busy'] and len(s['scenes'])==1)
        from device_settings import load as preferences, save as save_preferences, settings_path
        from isolated_routing import routing_settings
        from performance_scenes import write_json
        entry=next(e for e in scene_state['scenes'] if e['name']=='Web QA')
        folder=Path(os.environ['FX_KIT_ROOT'])/'state/performances'/entry['scene']
        scene_data=json.loads((folder/'scene.json').read_text())
        assert 'device' not in scene_data and not (folder/'kit.json').exists()
        # Smaller saves must load on four engines and clear the extra slots.
        scene_data['instances']=2
        write_json(folder/'scene.json',scene_data)
        command('loop',loop=4,action='record_play')
        wait(lambda s:s['loops'][3]['state']==2)
        time.sleep(.25)
        command('loop',loop=4,action='record_play')
        wait(lambda s:s['loops'][3]['state']==4 and s['loops'][3]['loop_seconds']>.1)
        command('master',action='stop')
        wait(lambda s:all(l['state'] in (0,14) and not l.get('transport_busy') for l in s['loops']))
        with routing_settings():
            previous_preferences=preferences()
            # Inject a legacy routing payload: loading old files must ignore it.
            scene_data['device']=dict(direct_input=['old:input'],direct_output=['old:output'],output_levels=[])
            write_json(folder/'scene.json',scene_data)
            save_preferences(direct_input=[], direct_output=['system:playback_1','system:playback_2'],
                             output_levels=[dict(ports=['system:playback_1','system:playback_2'],db=-18.25)])
            current_preferences=preferences()
        command('loop',loop=1,action='clear');wait(lambda s:s['loops'][0]['state']==0 and not s['loops'][0].get('transport_busy'))
        command('scene',action='load',name='Web QA')
        wait(lambda s:not s['scenes_busy'] and abs(s['loops'][0]['loop_seconds']-length)<.03,40)
        wait(lambda s:not s['scenes_busy'] and all(l['loop_seconds']==0 for l in s['loops'][2:]),40)
        # Larger legacy scenes load only available engines and retain extra audio.
        scene_data['instances']=6
        for number in (5,6):
            (folder/f'loop-{number}.slsess').write_bytes((folder/'loop-1.slsess').read_bytes())
        write_json(folder/'scene.json',scene_data)
        extra_before={p.name:p.read_bytes() for p in folder.iterdir() if p.is_file()}
        command('loop',loop=1,action='clear')
        wait(lambda s:s['loops'][0]['state']==0 and not s['loops'][0].get('transport_busy'))
        command('scene',action='load',name='Web QA')
        wait(lambda s:not s['scenes_busy'] and abs(s['loops'][0]['loop_seconds']-length)<.03,40)
        assert len(api('state')['loops'])==4
        assert all((folder/name).read_bytes()==content for name,content in extra_before.items())
        with routing_settings():
            assert preferences()==current_preferences, 'Master load changed current routing preferences'
            write_json(settings_path(),previous_preferences)
        command('scene',action='delete',name='Web QA',confirmed=True)
        wait(lambda s:not s['scenes_busy'] and not s['scenes'])
        routes=api('routing');assert routes['layout']['nodes'] and isinstance(routes['bypass_sources'],list)
        from contextlib import closing
        import ctypes as C
        from jack_graph import JackGraph

        source, target = 'JamulusProbe:send_1', 'system:playback_1'
        other_source, other_target = 'JamulusProbe:send_2', 'system:playback_2'
        pairs = [[source, target], [other_source, other_target]]
        returns = ['JamulusProbe:input_1', 'JamulusProbe:input_2']
        assert source not in routes['matrix']
        with closing(JackGraph('JamulusProbe')) as probe:
            assert set(routes['matrix']) == {name for name, port in probe.read().items()
                                              if port['audio'] and name.startswith('system:')}
            assert any(name.startswith('TLZoom_Looper:') for name in routes['ports'])
            assert routes['matrix'][target]['label']['detail'] == ['Canale ', '1']
            lib = probe.lib
            lib.jack_port_register.argtypes = [C.c_void_p, C.c_char_p, C.c_char_p, C.c_ulong, C.c_ulong]
            lib.jack_port_register.restype = C.c_void_p
            lib.jack_activate.argtypes = [C.c_void_p]
            buffers = []
            for name, direction in ((b'send_1', 2), (b'send_2', 2), (b'input_1', 1), (b'input_2', 1)):
                port = lib.jack_port_register(probe.client, name, b'32 bit float mono audio', direction, 0)
                assert port
                if direction == 2:
                    buffers.append(port)
            callback = C.CFUNCTYPE(C.c_int, C.c_uint, C.c_void_p)
            lib.jack_set_process_callback.argtypes = [C.c_void_p, callback, C.c_void_p]
            lib.jack_port_get_buffer.argtypes = [C.c_void_p, C.c_uint]
            lib.jack_port_get_buffer.restype = C.POINTER(C.c_float)

            @callback
            def signal(frames, _):
                for port in buffers:
                    samples = lib.jack_port_get_buffer(port, frames)
                    for index in range(frames):
                        samples[index] = .25
                return 0

            assert lib.jack_set_process_callback(probe.client, signal, None) == 0
            assert lib.jack_activate(probe.client) == 0
            wait(lambda _: source in api('routing')['matrix'])
            try:
                command('jack-connection', source=source, target='FXKit_Output:input_1', enabled=True)
            except HTTPError as error:
                assert error.code == 400
            else:
                raise AssertionError('The matrix accepted an internal FX-Kit port')
            wait(lambda _: any(node.get('ports') == returns and node['role'] == 'output'
                               for node in api('routing')['layout']['nodes']))
            command('routing', role='output', ports=returns, enabled=True)
            wait(lambda _: all(any(peer.startswith('FXKit_Output_') for peer in
                                   api('routing')['ports'][port]['connections']) for port in returns))
            for channel, send in enumerate((source, other_source), 1):
                subprocess.run(['jack_connect', send, f'FXKit_Output:input_{channel}'], check=True)
            command('output-volume', ports=returns, db=6)
            wait(lambda s: any(item['ports'] == returns and all(abs(peak + 6.04) < .4 for peak in item['peaks'])
                               for item in s['output_levels']['outputs']))
            command('output-volume', ports=returns, db=0)
            for channel, send in enumerate((source, other_source), 1):
                subprocess.run(['jack_disconnect', send, f'FXKit_Output:input_{channel}'], check=True)
            command('routing', role='output', ports=returns, enabled=False)
            try:
                command('jack-connection', pairs=[[source, target], [other_source, 'Missing:input']], enabled=True)
            except HTTPError as error:
                assert error.code == 400
            else:
                raise AssertionError('The matrix accepted an unavailable JACK port')
            assert target not in api('routing')['matrix'][source]['connections']
            command('jack-connection', pairs=pairs, enabled=True)
            wait(lambda _: all(receive in api('routing')['matrix'][send]['connections']
                               for send, receive in pairs))
            api('routing?matrix=1')
            wait(lambda state: abs(state['matrix_levels']['sources'].get(source, -121) + 12) < .3)
            command('matrix-volume', pairs=pairs, db=-12)
            wait(lambda state: len([item for item in state['matrix_levels'].get('routes', [])
                                    if item['pair'] in pairs and abs(item['peak'] + 24) < .3]) == 2)
            assert all(receive not in probe.read()[send]['connections'] for send, receive in pairs)
            assert all(receive in api('routing')['matrix'][send]['connections'] for send, receive in pairs)
            command('matrix-volume', pairs=pairs, db=6)
            wait(lambda state: len([item for item in state['matrix_levels'].get('routes', [])
                                    if item['pair'] in pairs and abs(item['peak'] + 6.04) < .4]) == 2)
            command('matrix-volume', pairs=pairs, db=0)
            wait(lambda _: all(receive in probe.read()[send]['connections'] for send, receive in pairs))
            command('jack-connection', pairs=pairs, enabled=False)
            wait(lambda _: all(receive not in api('routing')['matrix'][send]['connections']
                               for send, receive in pairs))
        wait(lambda _: source not in api('routing')['matrix'])
        wait(lambda _: not any(node.get('ports') == returns for node in api('routing')['layout']['nodes']))
        assert any(node.get('post_fx',{}).get('target')==1 and not node['post_fx']['enabled'] for node in routes['layout']['nodes'])
        assert any(node.get('label')=='Guitarix' for node in routes['layout']['nodes'])
        assert not any('effect' in node for node in routes['layout']['nodes'])
        command('post-fx',target=1,enabled=True)
        wait(lambda s:s['post_fx']['1']['effects'].get('connected'))
        wait(lambda _:any(name.startswith('FXKit_PostFX_1:') for name in api('routing')['ports']))
        assert not any(name.startswith('FXKit_PostFX_1:') for name in api('routing')['matrix'])
        command('post-fx',target=1,enabled=False)
        wait(lambda s:not s['post_fx']['1']['enabled'])
        wait(lambda _:not any(name.startswith('FXKit_PostFX_1:') for name in api('routing')['ports']))
        check_gfx_controls(api,wait,command)
        command('device',device='guitarix')
        guitarix=wait(lambda s:s['effects']['device']=='guitarix' and s['effects']['state'].get('connected'))
        patch=guitarix['effects']['state']
        effect=patch['effects'][0]
        request=dict(op='toggle', patch=patch['patch_number'],
                     slot=effect['slot'], effect_id=effect['id'])
        for enabled in (not effect['enabled'], effect['enabled']):
            command('effect',command=request)
            wait(lambda s:any(item['slot']==effect['slot'] and item['enabled']==enabled
                              for item in s['effects']['state'].get('effects', ())))
        command('tuner',client='desktop',enabled=True)
        command('tuner',client='browser',enabled=True)
        command('tuner',client='desktop',enabled=False)
        assert isinstance(api('state')['tuner'],dict)
        command('tuner',client='browser',enabled=False)
        command('engine-stop')
        wait(lambda s:s.get('engine',{}).get('phase')=='stopped')
        for path,body in [('routing',None),('command',{'kind':'master','action':'start'})]:
            try:
                api(path,body)
            except HTTPError as exc:
                assert exc.code==409
            else:
                raise AssertionError('Audio control accepted while stopped: '+path)
        command('engine-start')
        wait(lambda s:s.get('ready') and s['effects']['state'].get('connected'))
        assert api('state')['engine']['phase']=='running'
        print('PASS: web HTTP, four live engines, REC/PLAY/DUB, gain precision, Guitarix parameter readback, ToneLib GFX and Guitarix On/Off, scene save/load/delete and six-track compatibility, shared routings, Carla POST FX, tuner and audio restart on the same connection.',flush=True)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        errors.append(exc)
    finally:
        if session:
            try:command('shutdown')
            except Exception:pass


thread=threading.Thread(target=verify,name='Web audio assertions');thread.start()
runpy.run_path(str(Path(__file__).with_name('web_runtime_probe.py')),run_name='__main__')
thread.join(timeout=10)
if errors:raise errors[0]
if thread.is_alive():raise RuntimeError('Web assertions did not finish')
