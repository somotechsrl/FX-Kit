"""Named loop snapshots with atomic replacement and validated audio dependencies."""
import json
from pathlib import Path
import shutil
import socket
import time
import tempfile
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
        if data.get('version')!=1 or not isinstance(data.get('entries'),list):raise ValueError('Archivio loop non valido')
        for row in data['entries']:
            self.folder(row['scene'])
            if not isinstance(row.get('name'),str):raise ValueError('Voce dell’archivio loop non valida')
        return data['entries']
    def folder(self,ident):
        if not isinstance(ident,str) or len(ident)!=32 or any(c not in '0123456789abcdef' for c in ident):raise ValueError('Identificativo scena non valido')
        return self.root/ident
    def save_entries(self,entries):write_json(self.index,dict(version=1,entries=entries))

    def delete_scene(self,ident):
        folder=self.folder(ident);entries=self.entries()
        if not any(row['scene']==ident for row in entries):raise ValueError('Loop non trovato')
        trash=self.root/'.trash'/uuid.uuid4().hex;trash.parent.mkdir(exist_ok=True);folder.rename(trash)
        try:self.save_entries([row for row in entries if row['scene']!=ident])
        except Exception:trash.rename(folder);raise
        error=''
        try:shutil.rmtree(trash)
        except OSError as exc:error=str(exc)
        return dict(cleanup_error=error)

    def find_name(self,name):
        name=name.strip()
        matches=[row for row in self.entries() if row['name'].strip()==name]
        if len(matches)>1:raise ValueError('Più scene hanno questo nome: ripulisci le voci duplicate')
        return matches[0] if matches else None

    def create(self,name,capture):
        name=name.strip()
        if not name:raise ValueError('Inserisci il nome della scena')
        existing=self.find_name(name)
        if existing:return self.update(existing['scene'],capture)
        ident=uuid.uuid4().hex;folder=self.folder(ident);folder.mkdir()
        try:
            capture(folder)
            entries=self.entries();entries.append(dict(scene=ident,name=name))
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


    def validate(self,ident,count):
        folder=self.folder(ident);data=json.loads((folder/'scene.json').read_text())
        if data.get('version')!=1 or type(data.get('instances')) is not int or data['instances']<1 or type(count) is not int or count<1:raise ValueError('Scena incompatibile con questo kit')
        for number in range(1,data['instances']+1):session_audio(folder/f'loop-{number}.slsess')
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
                if action=='scene-load':return
                try:
                    _,audio=session_audio(path)
                    current=[(p.stat().st_size,p.stat().st_mtime_ns) for p in [Path(path),*audio]]
                except (OSError,ET.ParseError,ValueError):continue
                if current!=signature:signature=current;stable=time.monotonic()
                elif stable is not None and time.monotonic()-stable>=.3:return
            raise TimeoutError('SooperLooper: operazione scena non confermata')
    def save(self,folder):
        self.states()
        for n in range(1,self.config['instances']+1):self.operation(n,'scene-save',folder/f'loop-{n}.slsess')
    def load(self,folder):
        self.states(stopped=True)
        data=json.loads((folder/'scene.json').read_text());count=data['instances']
        if type(count) is not int or count<1:raise ValueError('Scena incompatibile con questo kit')
        count=min(count,self.config['instances'])
        for n in range(1,count+1):session_audio(folder/f'loop-{n}.slsess')
        with tempfile.TemporaryDirectory(prefix='.empty-scene-',dir=folder.parent) as temporary:
            empty=Path(temporary)/'empty.slsess'
            tree=ET.parse(folder/'loop-1.slsess')
            for loop in tree.findall('.//Looper'):loop.attrib.pop('loop_audio',None)
            tree.write(empty,encoding='utf-8',xml_declaration=True)
            for n in range(1,self.config['instances']+1):self.operation(n,'scene-load',folder/f'loop-{n}.slsess' if n<=count else empty)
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
    for effect in data['effects']:
        # Restore only matching models; another rig may have a different chain.
        if current.get(effect['slot'],{}).get('id')!=effect['id']:continue
        args=dict(slot=effect['slot'],effect_id=effect['id'])
        state=backend.execute(dict(op='select-effect',**args))
        if effect.get('parameters'):backend.execute(dict(op='set-parameters',values=effect['parameters'],**args))
        if state['enabled']!=effect['enabled']:
            if not effect.get('toggle_available',True):continue
            backend.execute(dict(op='toggle',**args))
