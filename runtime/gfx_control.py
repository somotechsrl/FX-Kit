"""ToneLib GFX selection through its configured MIDI mapping and native readback."""
import json,os,re,shutil,subprocess,time,select
import xml.etree.ElementTree as ET
from pathlib import Path
from app_resources import BASE,application_root
from alsa_midi import Sequencer
from gfx_bindings import CONTROLLER_COUNT,preset_bindings,midi_bindings



class GfxControl:
    scene_parameters=False
    def __init__(self,config):
        self.config=config;self.home=Path(config.get('settings_home',application_root()/'state/native/gfx'));self.session_file=Path(config.get('session_file',self.home.parent/'gfx.json'));self.root=self.home/'.config';self.root.mkdir(parents=True,exist_ok=True)
        seed=Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'Gadwin'
        if not seed.is_dir():seed=BASE/'native/gfx-profile/Gadwin'
        if not (self.root/'Gadwin').exists():shutil.copytree(seed,self.root/'Gadwin',ignore=shutil.ignore_patterns('AuditionFiles'))
        from native_profiles import apply_updates
        apply_updates(self.root,BASE/'native/gfx-profile',self.home/'profile-backups')
        self.port_name=config.get('midi_port','FXKit Controls');self.reader=None;self.reader_display=None;self.seq=Sequencer('FXKit GFX',port_name=self.port_name);self.selected=0;self.number=None;self.state={};self.binding_cache=None;self.controller_controls={}
        file=self.root/'Gadwin/ToneLib GFX/_app.cfg';tree=ET.parse(file)
        for key,value in [('gfx.check.updates.on.startup','0'),('release.audio.in.background','0'),('gfx.midi.assign.effects_chain','1'),('gfx.midi.assign.presets_navigation','1')]:
            node=tree.find("VALUE[@name='"+key+"']")
            if node is not None:node.set('val',value)
        setup=tree.find("VALUE[@name='audio.device.state']/DEVICESETUP")
        if setup is not None:
            setup.set('deviceType','JACK');setup.set('audioInputDeviceName','system');setup.set('audioOutputDeviceName','system')
            for node in list(setup):setup.remove(node)
            ET.SubElement(setup,'MIDIINPUT',name=self.port_name,identifier=f'{self.seq.client}-{self.seq.port}')

        tree.write(file,encoding='utf-8',xml_declaration=True)
        self.names={}
        for file in (self.root/'Gadwin/Shared/presets_4.0').glob('patch_*.tlgfx'):
            raw=file.read_bytes()
            if raw.startswith(b'GFX1'):self.names[int(file.stem.split('_')[-1])+1]=raw[44:108].split(b'\0')[0].decode('utf-8','replace')
    def assignments(self,number,name,entries):
        preset=self.root/'Gadwin/Shared/presets_4.0'/f'patch_{number-1:03}.tlgfx'
        config=self.root/'Gadwin/ToneLib GFX/_app.cfg'
        try:
            key=tuple((path.stat().st_mtime_ns,path.stat().st_size) for path in (preset,config))
            if self.binding_cache is None or self.binding_cache[0]!=key:
                self.binding_cache=(key,preset_bindings(preset),midi_bindings(config))
            _,native,controls=self.binding_cache
            if native['number']!=number or native['name']!=name or len(native['effects'])!=len(entries):
                return [None]*len(entries)
            self.controller_controls=controls
            return [item['controller'] if item['controller'] in controls else None for item in native['effects']]
        except (OSError,ValueError,ET.ParseError):
            return [None]*len(entries)

    def reset(self):
        if self.reader and self.reader.poll() is None:
            self.reader.stdin.close()
            try:self.reader.wait(timeout=2)
            except subprocess.TimeoutExpired:self.reader.terminate();self.reader.wait(timeout=2)
        self.reader=None
    def close(self):
        self.reset();self.seq.close()
    def snapshot(self,required=False,keys=None):
        try:session=json.loads(self.session_file.read_text())
        except (OSError,ValueError):raise RuntimeError('Avvio dell’editor ToneLib GFX…')
        env=dict(os.environ,DISPLAY=session['display'],XAUTHORITY=session['xauthority'])
        if self.reader is None or self.reader.poll() is not None or self.reader_display!=session['display']:
            if self.reader and self.reader.poll() is None:self.reader.terminate();self.reader.wait(timeout=2)
            self.reader=subprocess.Popen(['/usr/bin/python3',str(BASE/'runtime/native_clipboard.py'),'--worker'],env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
            self.reader_display=session['display']
        self.reader.stdin.write(json.dumps({'window':session['window'],'keys':keys,'force':not session.get('visible',True)})+'\n');self.reader.stdin.flush()
        if not select.select([self.reader.stdout],[],[],max(2,.15*len(keys or [])+2))[0]:raise TimeoutError('Lettura ToneLib GFX non riuscita')
        text=json.loads(self.reader.stdout.readline())
        if not text:
            if self.state and not required:return self.state
            raise ValueError('Editor ToneLib GFX impegnato: ripeti il comando')
        cell=re.search(r'Preset cell:\s*(\d+)([ABCD])',text);name=re.search(r'Preset name:\s*([^\r\n]+)',text)
        if not cell or not name:raise ValueError('Riepilogo ToneLib GFX incompleto')
        number=(int(cell[1])-1)*4+'ABCD'.index(cell[2])+1
        if number!=self.number:self.selected=0
        self.number=number;self.names[number]=name[1].strip()
        entries=re.findall(r'Effect:\s*"([^"\r\n]+)"[^\r\n]*active\s*-\s*"(yes|no)"',text)
        controllers=self.assignments(number,name[1].strip(),entries)
        effects=[dict(slot=i,id=effect,name=effect,enabled=active=='yes',controller=controllers[i],toggle_available=controllers[i] is not None) for i,(effect,active) in enumerate(entries)]
        self.selected=min(self.selected,max(0,len(effects)-1));effect=effects[self.selected] if effects else None
        self.state=dict(connected=True,patch_number=number,patch_count=128,patch_name=name[1].strip(),patches=[dict(number=i,name=self.names.get(i,f'Preset {i}')) for i in range(1,129)],effects=effects,controller_slots=CONTROLLER_COUNT,effect_count=len(effects),effect_number=self.selected+1 if effect else 0,effect_slot=effect['slot'] if effect else None,effect_name=effect['name'] if effect else 'Nessun effetto',enabled=effect['enabled'] if effect else False)
        return self.state
    def execute(self,action=None):
        state=self.snapshot(required=bool(action))
        if not action:return state
        request=action if isinstance(action,dict) else {};op=request.get('op',action)
        if request.get('patch',state['patch_number'])!=state['patch_number']:raise ValueError('Patch cambiata: ripeti il comando')
        if 'slot' in request:
            slot=request['slot']
            if type(slot) is not int or not 0<=slot<len(state['effects']) or request.get('effect_id',state['effects'][slot]['id'])!=state['effects'][slot]['id']:raise ValueError('Effetto cambiato')
            self.selected=slot
        if op in ('patch-next','patch-previous','patch-select'):
            number=request.get('number',0) if op=='patch-select' else state['patch_number']+(1 if op=='patch-next' else -1)
            if type(number) is not int or not 1<=number<=128:raise ValueError('Preset fuori intervallo')
            keys=[['Shift_L','Down' if number>state['patch_number'] else 'Up']]*abs(number-state['patch_number'])
            result=self.snapshot(required=True,keys=keys)
            if result['patch_number']!=number:raise ValueError('Selezione preset ToneLib GFX non confermata')
            return result
        elif op in ('effect-next','effect-previous'):self.selected=(self.selected+(1 if op=='effect-next' else -1))%max(1,state['effect_count'])
        elif op=='select-effect':pass
        elif op=='toggle':
            controller=state['effects'][self.selected].get('controller')
            if controller is None:raise ValueError('Assegnazione On/Off non disponibile: verifica i controller nell’editor ToneLib GFX')
            expected=not state['effects'][self.selected]['enabled']
            session=json.loads(self.session_file.read_text())
            target=self.seq.application_input(session['pid'],self.port_name)
            cc,channel=self.controller_controls[controller]
            for value in (127,0):self.seq.send_control(target,cc,value,channel=channel,subscribe=False)
            deadline=time.monotonic()+1
            while True:
                time.sleep(.06);result=self.snapshot(required=True)
                if result['effects'][self.selected]['enabled']==expected:break
                if time.monotonic()>=deadline:raise ValueError('On/Off ToneLib GFX non confermato')
            return result
        elif op in ('parameters','set-parameters'):raise ValueError('Per i parametri di ToneLib GFX apri Editor nativo')
        else:raise ValueError('Comando ToneLib GFX non valido')
        time.sleep(.08);return self.snapshot(required=True)
