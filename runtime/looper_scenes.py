"""Native SooperLooper scene slots, prepared silently before the audio clock starts."""
import time,uuid
from pathlib import Path
import xml.etree.ElementTree as ET
from osc import encode
from performance_scenes import session_audio


class SceneSlots:
    def __init__(self,owner,root,config):
        self.owner=owner;self.root=Path(root);self.config=config;self.reset()
    def reset(self):
        self.active=0;self.count=1;self.slots={};self.pending=None;self.exporting=None
    def send(self,slot,operation,*args):self.owner.raw_send(f'/sl/{slot}/{operation}',*args)
    def reply(self,url,path,*args):
        port=int(url.split(':')[-1].strip('/'))
        self.owner.udp.sendto(encode(path,*args),('127.0.0.1',port))
    def checked_path(self,text):
        path=Path(text).resolve()
        if not path.is_relative_to((self.root/'state/performances').resolve()):raise ValueError('Percorso scena non valido')
        return path
    def prepare(self,data,url):
        if self.pending:raise ValueError('Preparazione scena già in corso')
        slot=data['slot']
        if type(slot) is not int or slot<1 or slot>256 or slot==self.active:raise ValueError('Slot scena non valido')
        tree,audio=session_audio(self.checked_path(data['path']));loops=tree.findall('.//Looper')
        if len(loops)!=1:raise ValueError('La scena deve contenere un solo loop per motore')
        node=loops[0];controls={p.get('name'):float(p.get('value')) for p in node.findall('./Controls/Control')}
        globals_=dict(tree.find('./Globals').attrib) if tree.find('./Globals') is not None else {}
        self.slots.pop(slot,None)
        self.pending=dict(slot=slot,controls=controls,globals=globals_,audio=audio,url=url,phase='allocate',deadline=time.monotonic()+60,next_query=0,last_add=time.monotonic())
        if slot>=self.count:
            # Allocate the same recording capacity as the owner's explicit configuration.
            for _ in range(self.count,slot+1):self.owner.raw_send('/loop_add',int(self.config['channels']),float(self.config['loop_seconds']),0)
        self.owner.raw_send('/ping',self.owner.url,'/slots-count')
    def load_pending(self):
        job=self.pending;slot=job['slot'];job['phase']='load'
        self.send(slot,'set','wet',0.);self.send(slot,'set','dry',0.)
        self.send(slot,'set','mute_quantized',0.);self.send(slot,'set','quantize',0.)
        if not job['audio']:self.send(slot,'hit','undo_all')
        for name,value in job['controls'].items():
            if name not in ('wet','dry','quantize','mute_quantized','sync','playback_sync','delay_trigger'):self.send(slot,'set',name,value)
        for name,value in (('use_common_ins',1.),('use_common_outs',1.),('sync',0.),('playback_sync',0.)):self.send(slot,'set',name,value)
        if job['audio']:self.send(slot,'load_loop',str(job['audio'][0]),job['url'],'/scene-error')
        self.send(slot,'hit','pause_on')
    def receive(self,path,args):
        if path=='/slots-count' and self.pending and len(args)>=3:
            self.count=int(args[2])
            if self.pending['phase']=='allocate' and self.count>self.pending['slot']:self.load_pending()
            return True
        if path=='/slots-state' and self.pending and len(args)>=3:
            job=self.pending;slot=job['slot']
            if int(args[0])!=slot:return True
            if args[1]=='loop_len':job['length']=float(args[2])
            if args[1]=='state':
                state=int(args[2])
                if job['audio'] and job.get('length',0)>0 and state==4:self.send(slot,'hit','pause_on')
                if (state==14 and job.get('length',0)>0) if job['audio'] else state==0:
                    self.slots[slot]=job;self.pending=None
                    self.owner.raw_send('/set','selected_loop_num',float(self.active))
                    self.reply(job['url'],'/scene-ready',float(job.get('length',0.)));return True
            return True
        return False
    def poll(self):
        job=self.pending
        if job:
            now=time.monotonic()
            if now>job['deadline']:
                self.pending=None;self.reply(job['url'],'/scene-error','Preparazione tracce non confermata')
            elif job['phase']=='allocate' and now>=job['next_query']:
                if self.count<=job['slot'] and now-job['last_add']>.25:
                    self.owner.raw_send('/loop_add',int(self.config['channels']),float(self.config['loop_seconds']),0);job['last_add']=now
                self.owner.raw_send('/ping',self.owner.url,'/slots-count');job['next_query']=now+.05
            elif job['phase']=='load' and now>=job['next_query']:
                self.send(job['slot'],'get','loop_len',self.owner.url,'/slots-state')
                self.send(job['slot'],'get','state',self.owner.url,'/slots-state');job['next_query']=now+.03
        self.poll_export()
    def silence(self):
        self.send(self.active,'set','mute_quantized',0.);self.send(self.active,'hit','pause_on')
    def activate(self,data):
        slot=data['slot'];scene=self.slots.get(slot)
        if scene is None:raise ValueError('Scena non preparata')
        old=self.active
        self.send(old,'set','wet',0.);self.send(old,'set','mute_quantized',0.);self.send(old,'hit','pause_on')
        self.active=slot;self.owner.raw_send('/set','selected_loop_num',float(slot))
        # Global output settings are already in memory; no file operation at a boundary.
        for source,target in (('common_wet','wet'),('input_gain','input_gain')):
            if source in scene['globals']:self.owner.raw_send('/set',target,float(scene['globals'][source]))
        self.owner.raw_send('/set','tempo',float(data['tempo']))
        self.owner.raw_send('/set','eighth_per_cycle',float(data['meter']*2))
        self.send(slot,'set','quantize',0.);self.send(slot,'set','sync',0.)
        self.send(slot,'set','wet',scene['controls'].get('wet',1.))
        if scene['audio']:self.send(slot,'hit','trigger')
        for name in ('quantize','round','sync','playback_sync','mute_quantized'):self.send(slot,'set',name,1.)
        self.owner.output_wet=float(scene['globals'].get('common_wet',1.))
        self.owner.telemetry={};self.owner.length=scene.get('length',0);self.owner.state=4 if scene['audio'] else 0
        self.owner.dub_active=False;self.owner.dub_undo=False;self.owner.save_at=None
        self.owner.subscribe_loop()
    def export(self,target,url=None):
        if self.exporting:return False
        target=Path(target);target.parent.mkdir(parents=True,exist_ok=True)
        token=uuid.uuid4().hex;meta=target.parent/(target.name+'.'+token+'.tmp')
        audio=target.parent/(target.name+'.'+token+'.wav')
        self.exporting=dict(target=target,meta=meta,audio=audio,slot=self.active,url=url,empty=self.owner.length<=0,deadline=time.monotonic()+30,signature=None,stable=0)
        # Save only current audio; session metadata is saved without exporting all standby WAVs.
        if self.owner.length>0:self.send(self.active,'save_loop',str(audio),'float','little',self.owner.url,'/error')
        self.owner.raw_send('/save_session',str(meta),self.owner.url,'/error',0)
        return True
    def poll_export(self):
        job=self.exporting
        if not job:return
        try:
            tree=ET.parse(job['meta']);loops=tree.findall('.//Looper')
            chosen=next(n for n in loops if int(n.get('index','0'))==job['slot'])
            files=[job['meta']]+([] if job['empty'] else [job['audio']])
            signature=[(p.stat().st_size,p.stat().st_mtime_ns) for p in files]
            if signature!=job['signature']:job.update(signature=signature,stable=time.monotonic());return
            if time.monotonic()-job['stable']<.1:return
            container=tree.find('./Loopers')
            for node in list(container):
                if node is not chosen:container.remove(node)
            chosen.set('index','0')
            if job['empty']:chosen.attrib.pop('loop_audio',None)
            else:chosen.set('loop_audio',str(job['audio']))
            temporary=job['target'].with_name(job['target'].name+'.tmp')
            tree.write(temporary,encoding='utf-8',xml_declaration=True);temporary.replace(job['target'])
            job['meta'].unlink(missing_ok=True);self.exporting=None
            try:
                # Retain two generations of our own autosave audio; legacy and scene files are untouched.
                generated=[]
                for path in job['target'].parent.glob(job['target'].name+'.*.wav'):
                    token=path.name[len(job['target'].name)+1:-4]
                    if len(token)==32 and all(c in '0123456789abcdef' for c in token):generated.append(path)
                for path in sorted(generated,key=lambda p:p.stat().st_mtime,reverse=True)[2:]:path.unlink()
            except OSError:pass
            if job['url']:self.reply(job['url'],'/scene-ready')
        except (OSError,ET.ParseError,StopIteration,ValueError):
            if time.monotonic()>job['deadline']:
                self.exporting=None
                if job['url']:self.reply(job['url'],'/scene-error','Salvataggio scena non confermato')
