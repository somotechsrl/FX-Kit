"""Verify HTTP -> shared controllers -> real audio engines and scene readback."""
import json
from pathlib import Path
import runpy
import threading
import time
from urllib.request import Request, urlopen

errors=[]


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
        raise AssertionError('Engine state did not converge: '+str(state.get('status')))
    def command(kind,**values):return api('command',dict(kind=kind,**values))
    try:
        manifest=Path('/tmp/fx-kit-web-probe.json');deadline=time.monotonic()+30
        while not manifest.exists() and time.monotonic()<deadline:time.sleep(.1)
        session=json.loads(manifest.read_text())
        wait(lambda s:s['ready'] and s['effects']['state'].get('connected'))
        catalog=api('catalog');assert catalog['instances']==4 and catalog['kits']
        settings=dict(tempo=132,db=-19.25,stop_fade_seconds=0,intro=0,bars=1,quantized=False)
        command('drum-settings',settings=settings)
        wait(lambda s:all(s['drums']['settings'][k]==v for k,v in settings.items()))
        command('loop',loop=1,action='record_play');wait(lambda s:s['loops'][0]['state']==2)
        time.sleep(.45)
        command('loop',loop=1,action='record_play')
        saved=wait(lambda s:s['loops'][0]['state']==4 and s['loops'][0]['loop_seconds']>.35)
        length=saved['loops'][0]['loop_seconds']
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
        command('master',action='stop');wait(lambda s:all(l['state'] in (0,14) and not l.get('transport_busy') for l in s['loops']))
        command('scene',action='save',name='Web QA')
        wait(lambda s:not s['scenes_busy'] and any(e['name']=='Web QA' for e in s['scenes']),40)
        command('loop',loop=1,action='clear');wait(lambda s:s['loops'][0]['state']==0 and not s['loops'][0].get('transport_busy'))
        command('scene',action='load',name='Web QA')
        wait(lambda s:not s['scenes_busy'] and abs(s['loops'][0]['loop_seconds']-length)<.03,40)
        command('scene',action='delete',name='Web QA',confirmed=True)
        wait(lambda s:not s['scenes_busy'] and not s['scenes'])
        routes=api('routing');assert routes['layout']['nodes'] and isinstance(routes['bypass_sources'],list)
        command('tuner',enabled=True);time.sleep(.4);assert isinstance(api('state')['tuner'],dict)
        command('tuner',enabled=False)
        print('PASS: web HTTP, four live engines, REC/PLAY/DUB, gain precision, Guitarix parameter readback, scene save/load/delete, shared routings and tuner.',flush=True)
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
