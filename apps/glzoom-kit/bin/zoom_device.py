"""Zoom USB discovery, audio supervision and app-local JACK routing."""
import json, os, re, signal, subprocess, sys, time
from pathlib import Path
from hardware import ASOUND_ROOT
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'config/Jack/Drivers.d'))
from tonelib_inputs import ARDOUR_TRACK, graph, ardour_active, ARDOUR_NAME, tonelib_inputs, load_controls
from alsa_midi import devices
ROOT=Path(__file__).resolve().parents[1]
CONFIG=json.loads((ROOT/'config/kit.json').read_text())
RUNTIME=Path(os.environ.get('XDG_RUNTIME_DIR','/tmp'))/f'jack-hooks-{os.getuid()}'
STATUS=RUNTIME/'glzoom-device.json'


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
    if input_source=='ardour':return all(tonelib_inputs(g,track,controls))
    capture,playback=audio_ports(capture,playback)
    return all(p in g for p in capture) and (all(p in g for p in playback) or daw_client(g,track) is not None)


def plan(g,kit=True,track=ARDOUR_TRACK,ardour=False,capture=None,playback=None,input_source='zoom',controls=None):
    """Zoom wet USB audio enters the looper; drums join only its output."""
    wanted=[];owned=set()
    external_playback=bool(playback)
    capture,playback=audio_ports(capture,playback)
    inputs=tonelib_inputs(g,track,controls) if input_source=='ardour' else [{p} for p in capture]
    def edge(source,dest,exclusive=False):
        if dest not in g:return
        if exclusive:owned.add(dest)
        if source in g:wanted.append((source,dest))
    daw_clients=sorted({p.partition(':')[0] for p in g if p.endswith(f':{track}/audio_in 1')})
    daw=daw_client(g,track)
    drums=[(p,2 if p.endswith(('_2','_FR')) else 1) for p,d in g.items() if p.startswith('GLZoom_Drums:') and d.get('output')]
    sources=[(f'GLZoom_Looper:common_out_{i}',i) for i in (1,2)]+drums
    if kit:
        for i,input_sources in enumerate(inputs,1):
            dest=f'GLZoom_Looper:common_in_{i}'
            if dest in g:owned.add(dest)
            for source in sorted(input_sources):edge(source,dest)
        for source,i in sources:
            if daw:edge(source,f'{daw}:{track}/audio_in {i}')
            elif input_source=='zoom' or external_playback:edge(source,playback[i-1])
            if not (ardour or ardour_active(g)):edge(source,f'PipeWire:capture_{"FL" if i==1 else "FR"}')
    # Only our Zoom playback ports and looper inputs are exclusive. Never
    # disconnect another kit, the desktop mix, or unrelated Ardour sources.
    owned.update(p for p in g if p.startswith('Zoom_out:playback_'))
    remove=[]
    for dest in owned:
        expected={s for s,d in wanted if d==dest}
        remove.extend((s,dest) for s in g[dest]['connections'] if s not in expected)
    for source,_ in sources:
        for dest in g.get(source,{}).get('connections',[]):
            if (source,dest) not in wanted and (dest in playback or dest.startswith(('Zoom_out:','PipeWire:capture_')) or any(dest==f'{c}:{track}/audio_in {i}' for c in daw_clients for i in (1,2))):remove.append((source,dest))
    return [(s,d) for s,d in wanted if d not in g[s]['connections']],list(dict.fromkeys(remove))


def zoom_ports(text=None):
    text=(ASOUND_ROOT/'seq/clients').read_text() if text is None else text
    names=tuple(name for name in re.findall(r'Client\s+\d+\s+: "([^"]+)" \[Kernel',text) if name.upper().startswith('ZOOM'))
    return devices(text,names=names)


def midi_connected(text=None,client_name='WINE midi driver',source_names=None):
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
    input_source=CONFIG.get('audio_source','ardour')
    running=[True];children=[];current=None;retry=0;message='In attesa del mixer Ardour'
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:running.__setitem__(0,False))
    def stop_audio():
        for p in children:
            if p.poll() is None:p.terminate()
        for p in children:
            try:p.wait(timeout=3)
            except subprocess.TimeoutExpired:p.kill();p.wait()
        children.clear()
    log=(ROOT/'log/g5n-audio.log').open('a')
    try:
        while running[0]:
            cards=discover_cards() if input_source=='zoom' else [];card=cards[0] if len(cards)==1 else None
            if card!=current or any(p.poll() is not None for p in children):
                stop_audio();current=card;retry=time.monotonic()+1
            if card and not children and time.monotonic()>=retry:
                for command,client in (('zita-a2j','Zoom_in'),('zita-j2a','Zoom_out')):
                    children.append(subprocess.Popen([command,'-d',card['device'],'-r',str(card['rate']),'-p','256','-n','3','-c','2','-j',client],stdout=log,stderr=subprocess.STDOUT))
                retry=time.monotonic()+5
            audio=False
            try:
                ports=graph()
                capture=CONFIG.get('external_capture') if not card else None
                playback=CONFIG.get('external_playback') if not card else None
                audio=audio_ready(ports,capture,playback,CONFIG['ardour_track'],input_source=input_source)
                add,remove=plan(ports,kit=(RUNTIME/'glzoom-kit.active').exists(),track=CONFIG['ardour_track'],capture=capture,playback=playback,input_source=input_source)
                for command,edges in (('jack_disconnect',remove),('jack_connect',add)):
                    for source,dest in edges:subprocess.run([command,source,dest],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=2)
                if input_source=='ardour':message='Ingresso dal mixer Ardour pronto' if audio else 'Seleziona un ingresso con SOLO nel mixer Ardour integrato.'
                else:message='Audio USB pronto' if audio else 'Audio USB non disponibile.'
            except (OSError,ValueError,subprocess.TimeoutExpired) as exc:message=str(exc)
            midi=zoom_ports()
            try:selected=load_controls()['solo']
            except (OSError,ValueError):selected=None
            data={'audio_source':input_source,'usb_audio_enabled':input_source=='zoom','selected_input':selected,'present':bool(midi),'midi_ports':midi,'chocolate_ports':devices(names=('SINCO',)),'editor_connected':midi_connected(),'audio_ready':audio,'chocolate_connected':midi_connected(client_name='GLZoom Controls',source_names=('SINCO',)),'device':card,'message':message,'updated':time.time()}
            tmp=STATUS.with_suffix('.tmp');tmp.write_text(json.dumps(data)+'\n');tmp.replace(STATUS)
            time.sleep(.5)
    finally:stop_audio();STATUS.unlink(missing_ok=True);log.close()

if __name__=='__main__':main()
