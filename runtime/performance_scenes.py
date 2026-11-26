"""Portable, immutable performance scenes and an ordered set list (ordinary files)."""
import json
from pathlib import Path
import shutil
import socket
import time
import uuid
import xml.etree.ElementTree as ET
from multi_loop import instance
from osc import decode


def write_json(path, value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.tmp')
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    temporary.replace(path)


def session_audio(path):
    """Validate every audio dependency before touching the currently loaded scene."""
    path=Path(path);tree=ET.parse(path)
    loops=tree.findall('.//Looper')
    if not loops:raise ValueError('Sessione SooperLooper senza loop')
    audio=[]
    for loop in loops:
        name=loop.get('loop_audio')
        if name:
            file=Path(name)
            if not file.is_absolute():file=path.parent/file
            if not file.is_file() or not file.stat().st_size:raise ValueError('Audio della scena mancante: '+file.name)
            audio.append(file)
    return tree,audio


class SceneStore:
    def __init__(self,root):
        self.root=Path(root)/'state/performances';self.index=self.root/'scenes.json'
        self.root.mkdir(parents=True,exist_ok=True)
    def entries(self):
        if not self.index.exists():return []
        data=json.loads(self.index.read_text())
        if data.get('version')!=1 or not isinstance(data.get('entries'),list):raise ValueError('Scaletta non valida')
        for row in data['entries']:
            self.folder(row['scene'])
            if not isinstance(row.get('name'),str) or type(row.get('intro')) is not bool or type(row.get('repeats')) is not int or not 1<=row['repeats']<=999:raise ValueError('Voce della scaletta non valida')
        return data['entries']
    def folder(self,ident):
        if not isinstance(ident,str) or len(ident)!=32 or any(c not in '0123456789abcdef' for c in ident):raise ValueError('Identificativo scena non valido')
        return self.root/ident
    def save_entries(self,entries):write_json(self.index,dict(version=1,entries=entries))
    def lists(self):
        directory=self.root/'setlists'
        if not directory.exists():return []
        return sorted([(p.stem,json.loads(p.read_text())['name']) for p in directory.glob('*.json')],key=lambda row:row[1].casefold())
    def load_list(self,ident):
        self.folder(ident)  # same opaque identifier validation
        data=json.loads((self.root/'setlists'/f'{ident}.json').read_text())
        if data.get('version')!=1:raise ValueError('Scaletta incompatibile')
        if type(data.get('loop',False)) is not bool:raise ValueError('Loop scaletta non valido')
        data.setdefault('loop',False)
        for row in data['entries']:
            self.folder(row['scene'])
            if type(row.get('repeats')) is not int or not 1<=row['repeats']<=999 or type(row.get('intro')) is not bool:raise ValueError('Voce non valida')
        return data
    def save_list(self,name,entries,loop=False):
        name=name.strip()
        if not name:raise ValueError('Inserisci il nome della scaletta')
        if not entries:raise ValueError('Aggiungi almeno una scena')
        ident=next((key for key,title in self.lists() if title==name),uuid.uuid4().hex)
        write_json(self.root/'setlists'/f'{ident}.json',dict(version=1,name=name,entries=entries,loop=bool(loop)))
        return ident
    def set_list_loop(self,ident,enabled):
        data=self.load_list(ident);data['loop']=bool(enabled)
        write_json(self.root/'setlists'/f'{ident}.json',data)

    def scene_references(self,ident):
        self.folder(ident)
        return [(key,title) for key,title in self.lists() if any(row['scene']==ident for row in self.load_list(key)['entries'])]
    def delete_list(self,ident):
        self.load_list(ident)
        (self.root/'setlists'/f'{ident}.json').unlink()
        last=self.root/'last-setlist.json'
        if last.exists() and json.loads(last.read_text()).get('id')==ident:last.unlink()
    def delete_scene(self,ident,remove_references=False):
        folder=self.folder(ident);entries=self.entries()
        if not any(row['scene']==ident for row in entries):raise ValueError('Scena non trovata')
        references=self.scene_references(ident)
        if references and not remove_references:raise ValueError('Scena utilizzata da altre scalette')
        originals={self.index:json.loads(self.index.read_text())}
        for key,_ in references:
            path=self.root/'setlists'/f'{key}.json';originals[path]=json.loads(path.read_text())
        trash=self.root/'.trash'/uuid.uuid4().hex;trash.parent.mkdir(exist_ok=True)
        folder.rename(trash)
        try:
            self.save_entries([row for row in entries if row['scene']!=ident])
            for path,data in originals.items():
                if path==self.index:continue
                write_json(path,dict(data,entries=[row for row in data['entries'] if row['scene']!=ident]))
        except Exception:
            trash.rename(folder)
            for path,data in originals.items():write_json(path,data)
            raise
        cleanup_error=''
        try:shutil.rmtree(trash)
        except OSError as exc:cleanup_error=str(exc)
        return dict(references=len(references),cleanup_error=cleanup_error)

    def create(self,name,capture):
        name=name.strip()
        if not name:raise ValueError('Inserisci il nome della scena')
        ident=uuid.uuid4().hex;folder=self.folder(ident);folder.mkdir()
        try:
            capture(folder)
            entries=self.entries();entries.append(dict(scene=ident,name=name,intro=True,repeats=1))
            self.save_entries(entries)
        except Exception:
            shutil.rmtree(folder);raise
        return ident
    @staticmethod
    def relocate_audio(folder,source,destination):
        for session in folder.glob('loop-*.slsess'):
            tree=ET.parse(session)
            for loop in tree.findall('.//Looper'):
                audio=loop.get('loop_audio')
                if not audio:continue
                original=Path(audio)
                if not original.is_absolute():original=source/original
                local=folder/original.name
                if not local.exists():shutil.copy2(original,local)
                loop.set('loop_audio',str((destination/local.name).resolve()))
            tree.write(session,encoding='utf-8',xml_declaration=True)

    def update(self,ident,capture):
        if not any(row['scene']==ident for row in self.entries()):raise ValueError('Scena non trovata')
        folder=self.folder(ident);staging=self.root/uuid.uuid4().hex;staging.mkdir()
        backup=self.root/'.recovery'/uuid.uuid4().hex;backup.parent.mkdir(exist_ok=True)
        moved=False
        try:
            capture(staging);self.relocate_audio(staging,staging,folder)
            folder.rename(backup);moved=True;staging.rename(folder)
            for session in folder.glob('loop-*.slsess'):session_audio(session)
        except Exception:
            if moved:
                if folder.exists():shutil.rmtree(folder)
                backup.rename(folder)
            if staging.exists():shutil.rmtree(staging)
            raise
        shutil.rmtree(backup,ignore_errors=True)
        return ident

    def duplicate(self,ident,name):
        source=self.folder(ident)
        def capture(target):
            shutil.copytree(source,target,dirs_exist_ok=True)
            self.relocate_audio(target,source,target)
            for session in target.glob('loop-*.slsess'):session_audio(session)
        return self.create(name,capture)

    def validate(self,ident,count):
        folder=self.folder(ident);data=json.loads((folder/'scene.json').read_text())
        if data.get('version')!=1 or data.get('instances')!=count:raise ValueError('Scena incompatibile con questo kit')
        for number in range(1,count+1):session_audio(folder/f'loop-{number}.slsess')
        return folder,data


class EngineScenes:
    def __init__(self,config,runtime):self.config=config;self.runtime=Path(runtime)
    def states(self,stopped=False):
        states=[]
        for number in range(1,self.config['instances']+1):
            state=json.loads((self.runtime/instance(self.config,number)['status']).read_text())
            if time.time()-state.get('updated',0)>3 or not state.get('ready'):raise ValueError('SooperLooper non pronto')
            if state.get('transport_busy') or state.get('state') in (1,2,3,5):raise ValueError('Attendi la fine di REC, DUB o sfumatura')
            if stopped and state.get('state') not in (0,14):raise ValueError('Ferma il Master prima di caricare la scena')
            states.append(state)
        return states
    def operation(self,number,action,path,**options):
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as reply, socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as command:
            reply.bind(('127.0.0.1',0));reply.settimeout(.1)
            command.sendto(json.dumps(dict(action=action,path=str(Path(path).resolve()),reply_port=reply.getsockname()[1],**options)).encode(),str(self.runtime/instance(self.config,number)['socket']))
            deadline=time.monotonic()+30;ready=False;stable=None;signature=None
            while time.monotonic()<deadline:
                try:
                    address,args=decode(reply.recv(65536))
                    if address=='/scene-error':raise RuntimeError(str(args[-1]))
                    if address=='/scene-ready':ready=True
                except socket.timeout:pass
                if not ready:continue
                if action=='scene-prepare':
                    if not args or not isinstance(args[0],(int,float)):raise RuntimeError('Durata della scena non confermata dal motore')
                    return float(args[0])
                if action=='scene-load':return
                try:
                    _,audio=session_audio(path)
                    current=[(p.stat().st_size,p.stat().st_mtime_ns) for p in [Path(path),*audio]]
                except (OSError,ET.ParseError,ValueError):continue
                if current!=signature:signature=current;stable=time.monotonic()
                elif stable is not None and time.monotonic()-stable>=.3:return
            raise TimeoutError('SooperLooper: operazione scena non confermata')
    def prepare(self,folder,slot):
        self.states(stopped=True)
        return [self.operation(n,'scene-prepare',folder/f'loop-{n}.slsess',slot=slot) for n in range(1,self.config['instances']+1)]
    def activate(self,slot,tempo,meter):
        self.broadcast(dict(action='scene-activate',slot=slot,tempo=tempo,meter=meter))
    def silence(self):self.broadcast(dict(action='scene-silence'))
    def broadcast(self,data):
        with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as command:
            payload=json.dumps(data).encode()
            for n in range(1,self.config['instances']+1):command.sendto(payload,str(self.runtime/instance(self.config,n)['socket']))
    def save(self,folder):
        self.states()
        for n in range(1,self.config['instances']+1):self.operation(n,'scene-save',folder/f'loop-{n}.slsess')
    def load(self,folder):
        self.states(stopped=True)
        for n in range(1,self.config['instances']+1):session_audio(folder/f'loop-{n}.slsess')
        for n in range(1,self.config['instances']+1):self.operation(n,'scene-load',folder/f'loop-{n}.slsess')
        deadline=time.monotonic()+2
        while True:
            try:self.states(stopped=True);break
            except (OSError,ValueError):
                if time.monotonic()>=deadline:raise
                time.sleep(.02)


def capture_effects(backend,folder):
    """Use the existing shared backend commands for all parameter-capable devices."""
    state=backend.execute()
    if not state:return None
    if getattr(backend,'scene_format','parameters')=='project':
        backend.execute(dict(op='scene-save',path=str(folder/'effects.carxp')))
        return dict(kind='carla')
    result=dict(kind='parameters',patch=state['patch_number'],name=state['patch_name'],effects=[])
    for effect in state.get('effects',[]):
        row=dict(effect)
        if not getattr(backend,'scene_parameters',True):
            row['parameters']=None
        else:
            selected=backend.execute(dict(op='parameters',slot=effect['slot'],effect_id=effect['id']))
            row['parameters']={str(p['id']):p['value'] for p in selected['parameter_editor']['parameters'] if not p.get('readonly')}
        result['effects'].append(row)
    if state.get('effect_slot') is not None:backend.execute(dict(op='select-effect',slot=state['effect_slot']))
    return result


def restore_effects(backend,folder,data):
    if not data:return
    if data['kind']=='carla':backend.execute(dict(op='scene-load',path=str(folder/'effects.carxp')));return
    state=backend.execute(dict(op='patch-select',number=data['patch']))
    current={e['slot']:e for e in state.get('effects',[])}
    if len(current)!=len(data['effects']) or any(current.get(e['slot'],{}).get('id')!=e['id'] for e in data['effects']):raise ValueError('La catena effetti del preset è cambiata: ripristina i modelli originali')
    for effect in data['effects']:
        args=dict(slot=effect['slot'],effect_id=effect['id'])
        state=backend.execute(dict(op='select-effect',**args))
        if effect.get('parameters'):backend.execute(dict(op='set-parameters',values=effect['parameters'],**args))
        if state['enabled']!=effect['enabled']:
            if not effect.get('toggle_available',True):raise ValueError('Effetto da ripristinare nell’editor nativo')
            backend.execute(dict(op='toggle',**args))
