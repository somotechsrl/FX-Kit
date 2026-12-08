"""Zoom USB discovery, audio supervision and app-local JACK routing."""
import errno, json, os, re, signal, subprocess, sys, time
from pathlib import Path
from hardware import ASOUND_ROOT
from tonelib_inputs import ARDOUR_TRACK, graph, ardour_active, ARDOUR_NAME, tonelib_inputs, default_outputs,exclusive_ardour_inputs,available_outputs,output_routes
from alsa_midi import devices
import post_fx
from device_settings import bypassed_sources,monitor_enabled
from multi_loop import instance
from app_resources import DEVICE_CAPTURE_CLIENT,application_root
ROOT=application_root()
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


def plan(g,kit=True,track=ARDOUR_TRACK,ardour=False,capture=None,playback=None,input_source='zoom',controls=None,post_enabled=(),loop_config=None,owned_editors=()):
    """Route the live input and independent loop and drum returns."""
    from editor_chain import processor_ports
    processor_inputs,processor_outputs=processor_ports(owned_editors)
    wanted=[];owned=set(processor_inputs)
    bypassed=bypassed_sources()
    external_playback=bool(playback)
    capture,playback=audio_ports(capture,playback)
    inputs=tonelib_inputs(g) if input_source in ('jack','ardour') else [{p} for p in capture]
    def edge(source,dest,exclusive=False):
        if dest not in g:return
        if exclusive:owned.add(dest)
        if source in g:wanted.append((source,dest))
    daw_clients=sorted({p.partition(':')[0] for p in g if p.endswith(f':{track}/audio_in 1')})
    daw=daw_client(g,track)
    drums_client='TLZoom_Drums'
    drums=post_fx.drum_sources(g,drums_client)
    clients=[instance(loop_config,number)['config']['jack_client'] for number in
             range(1,loop_config['instances']+1)] if loop_config else ['TLZoom_Looper']
    loops=[[(f'{client}:common_out_{i}',i) for i in (1,2)] for client in clients]
    racks=[post_fx.Rack(number) for number in range(1,len(clients)+1)]
    drums_rack=post_fx.Rack(post_fx.DRUMS)
    sources=[source for pair in loops for source in pair]+drums
    direct_monitor=loop_config and loop_config.get('direct_pre_monitor')
    monitor=[(source,i) for i,ports in enumerate(inputs,1) for source in sorted(ports)] if direct_monitor and monitor_enabled() else []
    if kit:
        for i,input_sources in enumerate(inputs,1):
            dest=f'TLZoom_Looper:common_in_{i}'
            if dest in g:owned.add(dest)
            for source in sorted(input_sources):edge(source,dest)
        wanted.extend(sorted(output_routes(g,monitor)))
        if input_source in ('jack','ardour'):
            for rack,pair in zip(racks,loops):
                wanted.extend(sorted(rack.routes(g,pair,post_enabled)))
            if drums_client not in bypassed:wanted.extend(sorted(drums_rack.routes(g,drums,post_enabled)))
        else:
            for source,i in sources:
                if source.partition(':')[0]==drums_client and drums_client in bypassed:continue
                if daw:edge(source,f'{daw}:{track}/audio_in {i}')
                elif input_source=='zoom' or external_playback:edge(source,playback[i-1])
                if not (ardour or ardour_active(g)):edge(source,f'PipeWire:capture_{"FL" if i==1 else "FR"}')
    # Only our Zoom playback ports and looper inputs are exclusive. Never
    # disconnect another kit, the desktop mix, or unrelated Ardour sources.
    owned.update(p for p in g if p.startswith('Zoom_out:playback_'))
    racks.append(drums_rack)
    owned.update(port for rack in racks for port in rack.ports(post_enabled)[0] if port in g)
    remove=[]
    for dest in owned:
        expected={s for s,d in wanted if d==dest}
        remove.extend((s,dest) for s in g.get(dest,{}).get('connections',[]) if s not in expected)
    selectable_outputs={name for _,names in available_outputs(g,dict(ardour_track=track)) for name in names}
    from output_level import OUTPUT_CLIENT,bus_ports
    buses=bus_ports(g,OUTPUT_CLIENT,False)
    selectable_outputs.update(buses)
    selectable_outputs.update(port for rack in racks for port in rack.ports(post_enabled)[0])
    # The mixer input is shared by loops, drums and the live signal. Remove
    # stale live routes after an input or processor change.
    if direct_monitor:
        for dest in buses:
            remove.extend((source,dest) for source in g[dest]['connections']
                          if (source,dest) not in wanted)
    for source,_ in sources:
        for dest in g.get(source,{}).get('connections',[]):
            if (source,dest) not in wanted and (dest in selectable_outputs or dest in playback or dest.startswith(('Zoom_out:','PipeWire:capture_')) or any(dest==f'{c}:{track}/audio_in {i}' for c in daw_clients for i in (1,2))):remove.append((source,dest))
    for source in (port for rack in racks for port in rack.ports(post_enabled)[1]):
        remove.extend((source,dest) for dest in g.get(source,{}).get('connections',[]) if (source,dest) not in wanted)
    remove.extend((source,dest) for source in processor_outputs for dest in g.get(source,{}).get('connections',[]) if (source,dest) not in wanted)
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
                children.append(subprocess.Popen(['zita-a2j','-d',card['device'],'-r',str(card['rate']),'-p','256','-n','3','-c',str(card['channels']),'-j',DEVICE_CAPTURE_CLIENT],stdout=log,stderr=subprocess.STDOUT))
                retry=time.monotonic()+3
            audio=False;input_source='jack';capture=None;selected_name='Ingresso JACK'
            try:
                ports=graph()
                from processor_ownership import owned_editors
                processors=owned_editors(ROOT)
                post_enabled={number:state for number in (*range(1,CONFIG['instances']+1),post_fx.DRUMS)
                              if (state:=post_fx.Rack(number).current(ROOT))}
                if not ardour_active(ports) and not capture:selected_name='Ingresso diretto'
                audio=all(port in ports for port in capture) if capture else audio_ready(ports,track=CONFIG['ardour_track'],input_source='ardour')
                if profile.get('audio_mode')=='processor':
                    from editor_chain import apply_processor_routes, plan as processor_plan
                    owned=True
                    if profile.get('native_engine'):
                        try:
                            session=json.loads((ROOT/'state/native'/(device+'.json')).read_text())
                            owned=time.time()-session.get('updated',0)<3 and Path('/proc/'+str(session['pid'])).exists()
                        except (OSError,ValueError,KeyError):owned=False
                    editor=profile['audio_editor']
                    owned=owned and all(p in ports for p in editor['inputs']+editor['outputs'])
                    add,remove=processor_plan(ports,CONFIG,editor,'TLZoom_Drums',enabled=owned,post_enabled=post_enabled,owned_editors=processors)
                    audio=owned and bool(any(tonelib_inputs(ports)))
                    selected_name=profile['label']+(' · Ingresso JACK')
                else:
                    add,remove=plan(ports,playback=default_outputs(ports) or None,kit=(RUNTIME/'tlzoom-kit.active').exists(),track=CONFIG['ardour_track'],capture=capture,input_source=input_source,post_enabled=post_enabled,loop_config=CONFIG,owned_editors=processors)
                remove=set(remove)|exclusive_ardour_inputs(ports,CONFIG,'TLZoom_Drums')
                client=graph.client
                if profile.get('audio_mode')=='processor':
                    apply_processor_routes(client,add,remove,editor)
                else:
                    results=[client.lib.jack_connect(client.client,source.encode(),dest.encode()) for source,dest in add]
                    if all(result in (0,errno.EEXIST) for result in results):
                        for source,dest in remove:
                            client.lib.jack_disconnect(client.client,source.encode(),dest.encode())
                if audio:message='Ingresso audio: '+selected_name
                else:message='Seleziona un ingresso audio.'
            except (OSError,ValueError,subprocess.TimeoutExpired) as exc:message=str(exc)
            midi_enabled=CONFIG.get('midi_transport','alsa')=='alsa'
            midi=devices(names=tuple(profile.get('midi_names',[]))) if midi_enabled and profile.get('midi_names') else []
            selected=device_settings.load().get('direct_input',[])
            data={'audio_source':'usb' if capture and choice=='auto' else 'jack',
                  'audio_choice':choice,'audio_label':selected_name,
                  'usb_audio_enabled':bool(capture and choice=='auto'),'selected_input':selected,
                  'present':bool(midi),'midi_ports':midi,'chocolate_ports':devices(names=('SINCO',)) if midi_enabled else [],
                  'editor_connected':False,'audio_ready':audio,'chocolate_connected':midi_enabled and midi_connected(client_name='TlZoom Controls',source_names=('SINCO',)),
                  'device':card,'message':message,'updated':time.time()}
            tmp=STATUS.with_suffix('.tmp');tmp.write_text(json.dumps(data)+'\n');tmp.replace(STATUS)
            time.sleep(.5)
    finally:stop_audio();STATUS.unlink(missing_ok=True);log.close()

if __name__=='__main__':main()
