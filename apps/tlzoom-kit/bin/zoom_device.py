"""Zoom USB discovery, audio supervision and app-local JACK routing."""
import json, os, re, signal, subprocess, sys, time
from pathlib import Path
from hardware import ASOUND_ROOT
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'config/Jack/Drivers.d'))
from tonelib_inputs import ARDOUR_TRACK, graph, ardour_active, ARDOUR_NAME, tonelib_inputs, default_outputs,exclusive_ardour_inputs,output_routes,available_outputs
from alsa_midi import devices
ROOT=Path(__file__).resolve().parents[1]
CONFIG=json.loads((ROOT/'config/kit.json').read_text())
RUNTIME=Path(os.environ.get('XDG_RUNTIME_DIR','/tmp'))/f'jack-hooks-{os.getuid()}'
STATUS=RUNTIME/'tlzoom-device.json'


def discover_cards(base=ASOUND_ROOT,sysbase=Path('/sys/class/sound')):
    """Resolve ALSA IDs after hotplug; never rely on card or MIDI numbers."""
    result=[]
    for card in base.glob('card[0-9]*'):
        try:
            device=(sysbase/card.name/'device').resolve()
            usb=next(p for p in (device,*device.parents) if (p/'idVendor').exists())
            if (usb/'idVendor').read_text().strip()!='1686':continue
            stream=(card/'stream0').read_text()
            rates=re.findall(r'Rates:\s*(\d+)',stream)
            if len(rates)<2 or rates[0]!=rates[1]:continue
            result.append({'device':'hw:CARD='+ (card/'id').read_text().strip()+',DEV=0','rate':int(rates[0])})
        except (OSError,StopIteration):continue
    return result


def audio_ports(capture=None,playback=None):
    result=[]
    for value,prefix,port in ((capture,'Zoom_in','capture'),(playback,'Zoom_out','playback')):
        value=value or [f'{prefix}:{port}_{i}' for i in (1,2)]
        if not isinstance(value,list) or not 1<=len(value)<=2 or not all(isinstance(p,str) and ':' in p for p in value):
            raise ValueError('Le porte audio esterne devono essere elenchi di uno o due nomi JACK.')
        result.append((value+value)[:2])
    return result


def daw_client(g,track):
    clients=sorted({p.partition(':')[0] for p in g if p.endswith(f':{track}/audio_in 1') and re.fullmatch(ARDOUR_NAME,p.partition(':')[0],re.I)})
    return next((c for c in clients if all(f'{c}:{track}/audio_in {i}' in g for i in (1,2))),None)


def audio_ready(g,capture=None,playback=None,track=ARDOUR_TRACK,input_source='zoom',controls=None):
    if input_source in ('jack','ardour'):return all(tonelib_inputs(g))
    capture,playback=audio_ports(capture,playback)
    return all(p in g for p in capture) and (all(p in g for p in playback) or daw_client(g,track) is not None)


def plan(g,kit=True,track=ARDOUR_TRACK,ardour=False,capture=None,playback=None,input_source='zoom',controls=None):
    """Zoom wet USB audio enters the looper; drums join only its output."""
    wanted=[];owned=set()
    external_playback=bool(playback)
    capture,playback=audio_ports(capture,playback)
    inputs=tonelib_inputs(g) if input_source in ('jack','ardour') else [{p} for p in capture]
    def edge(source,dest,exclusive=False):
        if dest not in g:return
        if exclusive:owned.add(dest)
        if source in g:wanted.append((source,dest))
    daw_clients=sorted({p.partition(':')[0] for p in g if p.endswith(f':{track}/audio_in 1')})
    daw=daw_client(g,track)
    drums=[(p,2 if p.endswith(('_2','_FR')) else 1) for p,d in g.items() if p.startswith('TLZoom_Drums:') and d.get('output')]
    sources=[(f'TLZoom_Looper:common_out_{i}',i) for i in (1,2)]+drums
    if kit:
        for i,input_sources in enumerate(inputs,1):
            dest=f'TLZoom_Looper:common_in_{i}'
            if dest in g:owned.add(dest)
            for source in sorted(input_sources):edge(source,dest)
        for source,i in sources:
            if input_source in ('jack','ardour'):
                for a,b in output_routes(g,[(source,i)],dict(ardour_track=track)):edge(a,b)
            elif daw:edge(source,f'{daw}:{track}/audio_in {i}')
            elif input_source=='zoom' or external_playback:edge(source,playback[i-1])
            if input_source not in ('jack','ardour') and not (ardour or ardour_active(g)):edge(source,f'PipeWire:capture_{"FL" if i==1 else "FR"}')
    # Only our Zoom playback ports and looper inputs are exclusive. Never
    # disconnect another kit, the desktop mix, or unrelated Ardour sources.
    owned.update(p for p in g if p.startswith('Zoom_out:playback_'))
    remove=[]
    for dest in owned:
        expected={s for s,d in wanted if d==dest}
        remove.extend((s,dest) for s in g[dest]['connections'] if s not in expected)
    selectable_outputs={name for _,names in available_outputs(g,dict(ardour_track=track)) for name in names}
    for source,_ in sources:
        for dest in g.get(source,{}).get('connections',[]):
            if (source,dest) not in wanted and (dest in selectable_outputs or dest in playback or dest.startswith(('Zoom_out:','PipeWire:capture_')) or any(dest==f'{c}:{track}/audio_in {i}' for c in daw_clients for i in (1,2))):remove.append((source,dest))
    return [(s,d) for s,d in wanted if d not in g[s]['connections']],list(dict.fromkeys(remove))


def zoom_ports(text=None):
    text=(ASOUND_ROOT/'seq/clients').read_text() if text is None else text
    names=tuple(name for name in re.findall(r'Client\s+\d+\s+: "([^"]+)" \[Kernel',text) if name.upper().startswith('ZOOM'))
    return devices(text,names=names)


def midi_connected(text=None,client_name='ToneLib Zoom',source_names=None):
    text=(ASOUND_ROOT/'seq/clients').read_text() if text is None else text
    ports=zoom_ports(text) if source_names is None else devices(text,names=source_names)
    sources={f'{p["client"]}:{p["port"]}' for p in ports}
    target=False
    for line in text.splitlines():
        if line.startswith('Client'):
            match=re.search(r': "([^"]+)" \[User',line)
            target=bool(match and match[1]==client_name)
        if target and 'Connected From:' in line:
            if sources.intersection(re.findall(r'\b\d+:\d+\b',line)):return True
    return False


def main():
    import device_settings
    profiles=CONFIG.get('effect_control',{}).get('devices',{})
    running=[True];children=[];current=None;retry=0
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:running.__setitem__(0,False))
    def stop_audio():
        for child in children:
            if child.poll() is None:child.terminate()
        for child in children:
            try:child.wait(timeout=3)
            except subprocess.TimeoutExpired:child.kill();child.wait()
        children.clear()
    log=(ROOT/'log/device-audio.log').open('a')
    try:
        while running[0]:
            prefs=device_settings.load();device=prefs.get('device',CONFIG.get('effect_control',{}).get('default_device','zoom'))
            profile=profiles.get(device,{})
            choice='auto' if profile.get('audio_mode')=='usb' else 'mixer'
            card=device_settings.capture_device(profile) if choice=='auto' else None
            if card!=current:
                stop_audio();current=card;retry=0
            elif any(child.poll() is not None for child in children):
                stop_audio();retry=time.monotonic()+3
            if card and not children and time.monotonic()>=retry:
                children.append(subprocess.Popen(['zita-a2j','-d',card['device'],'-r',str(card['rate']),'-p','256','-n','3','-c',str(card['channels']),'-j','FXKit_Device_in'],stdout=log,stderr=subprocess.STDOUT))
                retry=time.monotonic()+3
            audio=False;input_source='jack';capture=None;selected_name='Ingresso JACK'
            try:
                ports=graph()
                if not ardour_active(ports) and not capture:selected_name='Ingresso diretto'
                audio=all(port in ports for port in capture) if capture else audio_ready(ports,track=CONFIG['ardour_track'],input_source='ardour')
                if profile.get('audio_mode')=='processor':
                    from editor_chain import plan as processor_plan
                    owned=True
                    if profile.get('native_engine'):
                        try:
                            session=json.loads((ROOT/'state/native'/(device+'.json')).read_text())
                            owned=time.time()-session.get('updated',0)<3 and Path('/proc/'+str(session['pid'])).exists()
                        except (OSError,ValueError,KeyError):owned=False
                    add,remove=processor_plan(ports,CONFIG,profile['audio_editor'],'TLZoom_Drums',enabled=owned)
                    audio=owned and bool(any(tonelib_inputs(ports))) and all(p in ports for p in profile['audio_editor']['inputs']+profile['audio_editor']['outputs'])
                    selected_name=profile['label']+(' · Ingresso JACK')
                else:
                    add,remove=plan(ports,playback=default_outputs(ports) or None,kit=(RUNTIME/'tlzoom-kit.active').exists(),track=CONFIG['ardour_track'],capture=capture,input_source=input_source)
                remove=set(remove)|exclusive_ardour_inputs(ports,CONFIG,'TLZoom_Drums')
                for command,edges in (('jack_disconnect',remove),('jack_connect',add)):
                    for source,dest in edges:subprocess.run([command,source,dest],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=2)
                if audio:message='Ingresso audio: '+selected_name
                else:message='Seleziona un ingresso audio.'
            except (OSError,ValueError,subprocess.TimeoutExpired) as exc:message=str(exc)
            midi=devices(names=tuple(profile.get('midi_names',[]))) if profile.get('midi_names') else []
            selected=device_settings.load().get('direct_input',[])
            data={'audio_source':'usb' if capture and choice=='auto' else 'jack',
                  'audio_choice':choice,'audio_label':selected_name,
                  'usb_audio_enabled':bool(capture and choice=='auto'),'selected_input':selected,
                  'present':bool(midi),'midi_ports':midi,'chocolate_ports':devices(names=('SINCO',)),
                  'editor_connected':False,'audio_ready':audio,'chocolate_connected':midi_connected(client_name='TlZoom Controls',source_names=('SINCO',)),
                  'device':card,'message':message,'updated':time.time()}
            tmp=STATUS.with_suffix('.tmp');tmp.write_text(json.dumps(data)+'\n');tmp.replace(STATUS)
            time.sleep(.5)
    finally:stop_audio();STATUS.unlink(missing_ok=True);log.close()

if __name__=='__main__':main()
