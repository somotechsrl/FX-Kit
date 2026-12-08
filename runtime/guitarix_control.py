"""Owned headless Guitarix engine and its local JSON-RPC controller.

Protocol: upstream guitarix trunk/src/gx_head/engine/jsonrpc.cpp.
Only advertised parameter IDs, banks and presets are sent back to the engine.
"""
import json,os,shutil,socket,subprocess,time,struct,math
from pathlib import Path
from app_resources import BASE,application_root
from parameter_controls import parameter_state,validate_changes,verify_changes,confirmed_parameters
from native_process import close_process


def wire_value(parameter,value):
    if parameter.get('rpc_integer'):return int(value)
    # Guitarix ignores changes smaller than its float32 step. An exact decimal
    # step can round just below that threshold; move one float32 ULP outward.
    current=parameter['value'];step=parameter.get('step',0)
    rounded=struct.unpack('f',struct.pack('f',value))[0]
    actual_step=struct.unpack('f',struct.pack('f',step))[0]
    if step>0 and abs(rounded-current)<actual_step and math.isclose(abs(value-current),step,rel_tol=1e-5):
        bits=struct.unpack('I',struct.pack('f',rounded))[0]
        if rounded==0:bits=1 if value>current else 0x80000001
        else:bits+=1 if (value>current)==(rounded>0) else -1
        rounded=struct.unpack('f',struct.pack('I',bits))[0]
    return rounded


class GuitarixControl:
    def __init__(self,config):
        self.config=config;self.process=None;self.socket=None;self.buffer=b'';self.counter=0
        self.selected=0;self.identity=None;self.controlled_slots=set();self.state={};self.schemas={};self.plugins={};self.presets=[];self.log=None;self.ui_ids={}
    def close(self):
        if self.socket:self.socket.close()
        self.socket=None;self.buffer=b''
        close_process(self.process,timeout=5)
        self.process=None
        if self.log:self.log.close()
        self.log=None;self.ui_ids={};self.schemas={};self.plugins={};self.presets=[];self.state={};self.identity=None
    def connect(self):
        if self.socket and self.process and self.process.poll() is None:return
        self.close();root=Path(self.config.get('settings_root',application_root()/'state/guitarix'))
        root.mkdir(parents=True,exist_ok=True)
        original=Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'guitarix'
        if not (root/'guitarix').exists() and original.is_dir():shutil.copytree(original,root/'guitarix',symlinks=True)
        self.log=(root/'engine.log').open('a')
        library=Path(self.config.get('bind_library',BASE/'runtime/loopback-bind.so'))
        if not library.is_file():raise OSError('Runtime locale Guitarix incompleto')
        port=int(self.config['rpc_port'])
        with socket.socket() as reserve:reserve.bind(('127.0.0.1',port))
        env=dict(os.environ,XDG_CONFIG_HOME=str(root),LD_PRELOAD=str(library),LANG='C.UTF-8')
        self.process=subprocess.Popen(['guitarix','-N','-J','-D','-n',self.config['client_name'],'-p',str(port)],env=env,stdout=self.log,stderr=self.log)
        from processor_ownership import register
        register(application_root(),self.process.pid,self.config.get('audio_editor',{}))
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            if self.process.poll() is not None:raise OSError('Motore Guitarix non avviato: consulta engine.log')
            try:self.socket=socket.create_connection(('127.0.0.1',port),.2);break
            except OSError:time.sleep(.05)
        if self.socket is None:raise TimeoutError('Guitarix non risponde')
        self.socket.settimeout(float(self.config.get('timeout_seconds',1)))
        raw=self.rpc('parameterlist',[])
        for tag,item in zip(raw[::2],raw[1::2]):
            node=item;bounds=item
            while 'Parameter' not in node:
                key=next((k for k in node if k.endswith('Parameter')),None)
                if key is None:break
                node=node[key];bounds=node
            definition=node.get('Parameter')
            if definition:self.schemas[definition['id']]=(tag,definition,bounds,item)
        self.plugins={p['id']:p for p in self.rpc('pluginlist',[])}
        self.presets=[(bank['name'],name) for bank in self.rpc('banks',[]) for name in bank.get('presets',[])]
    def send(self,method,params,ident=None):
        request=dict(jsonrpc='2.0',method=method,params=params)
        if ident is not None:request['id']=str(ident)
        self.socket.sendall((json.dumps(request,ensure_ascii=True)+'\n').encode())
    def rpc(self,method,params):
        self.counter+=1;ident=str(self.counter);self.send(method,params,ident)
        while True:
            while b'\n' not in self.buffer:
                chunk=self.socket.recv(65536)
                if not chunk:raise OSError('Guitarix ha chiuso la connessione')
                self.buffer+=chunk
                if len(self.buffer)>4*1024*1024:raise ValueError('Risposta Guitarix eccessiva')
            line,_,self.buffer=self.buffer.partition(b'\n');reply=json.loads(line)
            if str(reply.get('id'))!=ident:continue
            if 'error' in reply:raise ValueError('Guitarix: '+str(reply['error']))
            return reply.get('result')
    def snapshot(self):
        self.connect();data=self.rpc('get',['system.current_bank','system.current_preset','sys.visible_mono_plugins','sys.visible_stereo_plugins'])
        identity=(data['system.current_bank'],data['system.current_preset'])
        if identity!=self.identity:
            self.selected=0;self.identity=identity;self.controlled_slots.clear()
        presets=list(self.presets)
        if identity not in presets:presets.insert(0,identity)
        self.current_presets=presets;number=presets.index(identity)+1
        units=data['sys.visible_mono_plugins']+data['sys.visible_stereo_plugins']
        # Guitarix still reports bypassed units but can clear their box visibility.
        selectable=set(self.config.get('core_units',())) | self.controlled_slots
        effects=[dict(slot=u['id'],id=u['id'],name=u.get('name') or self.plugins[u['id']].get('name',u['id']),enabled=bool(u['on_off']))
                 for u in units if u['id'] in self.plugins and (u.get('box_visible') or u['on_off'] or u['id'] in selectable)
                 and u['id']+'.on_off' in self.schemas]
        self.selected=min(self.selected,max(0,len(effects)-1));effect=effects[self.selected] if effects else None
        self.state=dict(connected=True,patch_number=number,patch_count=len(presets),patch_name=identity[1] or 'Modifiche correnti',
                        patches=[dict(number=i+1,name=(bank+' · ' if bank else '')+(preset or 'Modifiche correnti')) for i,(bank,preset) in enumerate(presets)],
                        effects=effects,effect_count=len(effects),effect_number=self.selected+1 if effect else 0,
                        effect_name=effect['name'] if effect else 'Nessun modulo',effect_slot=effect['slot'] if effect else None,enabled=effect['enabled'] if effect else False)
        return self.state
    def parameters(self):
        slot=self.state['effect_slot'];definitions=[]
        if slot not in self.ui_ids:
            tree=self.rpc('plugin_load_ui',[slot,0]);used=set()
            def scan(value):
                if isinstance(value,str) and value in self.schemas:used.add(value)
                elif isinstance(value,list):
                    for item in value:scan(item)
                elif isinstance(value,dict):
                    for item in value.values():scan(item)
            scan(tree);self.ui_ids[slot]=used
        used=self.ui_ids[slot]
        groups=self.plugins[slot].get('groups',[])
        prefixes=[slot+'.']+[name[1:]+'.' for name in groups[::2] if name.startswith('.')]
        for ident,(tag,info,bounds,outer) in self.schemas.items():
            if not (ident in used if used else any(ident.startswith(prefix) for prefix in prefixes)) or not info.get('name') or info.get('do_not_save') or info.get('non_controllable'):continue
            if tag not in ('Bool','Int','Float','Enum') or ident.endswith(('.position','.pp')):continue
            item=dict(id=ident,rpc_integer=tag in ('Bool','Int','Enum'),name=info['name'],min=bounds.get('lower',0),max=bounds.get('upper',1),step=bounds.get('step',1 if tag!='Float' else .01))
            if tag=='Bool' or info.get('c_type')==2:item['options']=[dict(value=0,label='Off'),dict(value=1,label='On')]
            if tag=='Enum':
                names=outer.get('value_names',[]);item['options']=[dict(value=i//2,label=names[i+1]) for i in range(0,len(names)-1,2)];item['wire_names']=names[::2]
            definitions.append(item)
        values=self.rpc('get',[p['id'] for p in definitions]) if definitions else {}
        for p in definitions:
            value=values.get(p['id'])
            if p.get('wire_names') and isinstance(value,str):value=p['wire_names'].index(value)
            p['value']=value
        return definitions
    def execute(self,action=None):
        state=self.snapshot()
        if not action:return state
        request=action if isinstance(action,dict) else {};op=request.get('op',action)
        if request.get('patch',state['patch_number'])!=state['patch_number']:raise ValueError('Preset cambiato: ripeti il comando')
        if 'slot' in request:
            index=next((i for i,e in enumerate(state['effects']) if e['slot']==request['slot']),None)
            if index is None or request.get('effect_id',state['effects'][index]['id'])!=state['effects'][index]['id']:raise ValueError('Modulo Guitarix cambiato')
            self.selected=index;state=self.snapshot()
        if op in ('patch-next','patch-previous','patch-select'):
            number=request.get('number',0)-1 if op=='patch-select' else max(0,min(len(self.current_presets)-1,state['patch_number']-1+(1 if op=='patch-next' else -1)))
            if type(number) is not int or not 0<=number<len(self.current_presets):raise ValueError('Preset Guitarix fuori intervallo')
            bank,preset=self.current_presets[number]
            if (bank,preset) not in self.presets:return self.snapshot()
            if not (bank+preset).isascii():raise ValueError('Questo motore Guitarix richiede nomi preset ASCII')
            self.send('setpreset',[bank,preset]);time.sleep(.08)
        elif op in ('effect-next','effect-previous'):self.selected=(self.selected+(1 if op=='effect-next' else -1))%max(1,state['effect_count'])
        elif op=='select-effect':pass
        elif op=='toggle':
            slot=state['effect_slot']
            if slot is None:raise ValueError('Nessun modulo selezionato')
            enabled=not state['enabled']
            self.send('set',[slot+'.on_off',int(enabled)])
            self.controlled_slots.add(slot)
            result=self.snapshot()
            effect=next((item for item in result['effects'] if item['slot']==slot),None)
            if effect is None or effect['enabled']!=enabled:
                raise ValueError('Guitarix non ha confermato On/Off')
            return result
        elif op in ('parameters','set-parameters'):
            if state['effect_slot'] is None:raise ValueError('Nessun modulo selezionato')
            parameters=self.parameters()
            if op=='set-parameters':
                changes=request.get('values');validated=validate_changes(parameters,changes)
                for parameter,value in validated:self.send('set',[parameter['id'],wire_value(parameter,value)])
                parameters=confirmed_parameters(self.parameters,changes)
            return parameter_state(self.snapshot(),parameters)
        else:raise ValueError('Comando Guitarix non valido')
        return self.snapshot()
