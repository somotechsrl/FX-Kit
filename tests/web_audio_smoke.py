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
    initial = size('-root')
    subprocess.run(['wmctrl','-ir',outer,'-e','0,-1,-1,1250,800'],check=True)
    try:
        wait(lambda _: size('-root')!=initial and size('-id')==size('-root'), 5)
    except AssertionError as exc:
        outer_info=subprocess.check_output(['xwininfo','-id',outer],text=True)
        raise AssertionError(f'GFX resize: initial={initial}, root={size("-root")}, inner={size("-id")}\n{outer_info}') from exc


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
            title=f"<title>FX-Kit {os.environ['FX_KIT_RUNTIME_VERSION']}</title>".encode()
            assert title in response.read()
        wait(lambda s:s.get('ready') and s['effects']['state'].get('connected'))
        wait(lambda s:s['output_levels'].get('jack')=={'buffer_frames':256,'sample_rate':48000})
        catalog=api('catalog');assert catalog['instances']==4 and catalog['kits']
        settings=dict(tempo=132,db=-19.25,stop_fade_seconds=0,intro=0,bars=1,quantized=False)
        command('drum-settings',settings=settings)
        wait(lambda s:all(s['drums']['settings'][k]==v for k,v in settings.items()))
        command('loop',loop=1,action='record_play');wait(lambda s:s['loops'][0]['state']==2)
        time.sleep(.45)
        command('loop',loop=1,action='record_play')
        saved=wait(lambda s:s['loops'][0]['state']==4 and s['loops'][0]['loop_seconds']>.35)
        length=saved['loops'][0]['loop_seconds']
        command('master',action='pause')
        wait(lambda s:s['loops'][0]['state']==14 and s['loops'][0].get('paused') and s['master'].get('paused'))
        command('master',action='pause')
        wait(lambda s:s['loops'][0]['state']==4 and not s['loops'][0].get('paused') and not s['master'].get('paused'))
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
        wait(lambda s:not s['scenes_busy'] and any(e['name']=='Web QA' for e in s['scenes']),40)
        command('loop',loop=1,action='clear');wait(lambda s:s['loops'][0]['state']==0 and not s['loops'][0].get('transport_busy'))
        command('scene',action='load',name='Web QA')
        wait(lambda s:not s['scenes_busy'] and abs(s['loops'][0]['loop_seconds']-length)<.03,40)
        command('scene',action='delete',name='Web QA',confirmed=True)
        wait(lambda s:not s['scenes_busy'] and not s['scenes'])
        routes=api('routing');assert routes['layout']['nodes'] and isinstance(routes['bypass_sources'],list)
        assert any(node.get('post_fx',{}).get('target')==1 and not node['post_fx']['enabled'] for node in routes['layout']['nodes'])
        assert any(node.get('label')=='Guitarix' for node in routes['layout']['nodes'])
        assert not any('effect' in node for node in routes['layout']['nodes'])
        command('post-fx',target=1,enabled=True)
        wait(lambda s:s['post_fx']['1']['effects'].get('connected'))
        wait(lambda _:any(name.startswith('FXKit_PostFX_1:') for name in api('routing')['ports']))
        command('post-fx',target=1,enabled=False)
        wait(lambda s:not s['post_fx']['1']['enabled'])
        wait(lambda _:not any(name.startswith('FXKit_PostFX_1:') for name in api('routing')['ports']))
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
        if os.environ.get('FX_KIT_TEST_DESKTOP'):
            check_gfx_window(wait, command)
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
        print('PASS: web HTTP, four live engines, REC/PLAY/DUB, gain precision, Guitarix parameter readback, ToneLib GFX and Guitarix On/Off, scene save/load/delete, shared routings, Carla POST FX, tuner and audio restart on the same connection.',flush=True)
    except Exception as exc:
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
