"""Pocket Master adapter for the common patch/effect controller; live edits only."""
from alsa_midi import devices
from parameter_controls import parameter_state,validate_changes,verify_changes


class PocketControl:
    def __init__(self,config,client_factory=None):
        from pocket_bank import Pocket,P,EFFECTS,COMMANDS,code_for
        self.config=config;self.factory=client_factory or Pocket;self.protocol=P;self.client=None
        self.selected=0;self.number=None;self.names={};self.state={};self.model_names={(0,0x1b):'Gate'};self.models={(0,0x1b):EFFECTS['1']}
        for module,models in COMMANDS['effectTypes'].items():
            for effect in models:
                self.model_names[(int(module),code_for(int(module),int(effect)))]=EFFECTS[effect]['name']
                self.models[(int(module),code_for(int(module),int(effect)))]=EFFECTS[effect]
    def close(self):
        if self.client:self.client.close()
        self.client=None;self.number=None;self.state={};self.names={}
    def connect(self):
        ports=devices(names=tuple(self.config['midi_names']))
        if len(ports)!=1:self.close();raise OSError('Collega una sola Pocket Master USB')
        if self.client and self.client.target!=ports[0]:self.close()
        if not self.client:self.client=self.factory(midi_names=tuple(self.config['midi_names']),timeout=self.config.get('timeout_seconds',1))
    def snapshot(self):
        self.connect();P=self.protocol;number=self.client.current();fields=P.dump_fields(self.client.dump());self.fields=fields
        if not all(key in fields for key in ('codes','mask','chain')):raise ValueError('Stato Pocket Master incompleto')
        if not self.names:self.names=self.client.names()
        if number!=self.number:self.selected=0
        self.number=number;effects=[]
        for slot in fields['chain']:
            if slot>=len(P.MODULES):continue
            code=fields['codes'][slot];name=self.model_names.get((slot,code),P.MODULES[slot])
            effects.append(dict(slot=slot,id=code,name=name,enabled=bool(fields['mask']&(1<<slot))))
        self.selected=min(self.selected,max(0,len(effects)-1));effect=effects[self.selected] if effects else None
        self.state=dict(connected=True,patch_number=number+1,patch_count=P.PRESET_COUNT,patch_name=self.names.get(number,''),
                        effects=effects,effect_count=len(effects),effect_number=self.selected+1 if effect else 0,
                        effect_name=effect['name'] if effect else 'Nessun effetto',effect_slot=effect['slot'] if effect else None,
                        enabled=effect['enabled'] if effect else False,patches=[dict(number=i+1,name=self.names.get(i,'')) for i in range(P.PRESET_COUNT)])
        return self.state
    def parameters(self):
        effect=self.state['effects'][self.selected]
        definition=self.models.get((effect['slot'],effect['id']))
        if definition is None:raise ValueError('Modello Pocket Master non ancora descritto: usa SonicMaster')
        parameters=[]
        for desc in definition.get('alg',[]):
            value=self.protocol.param_from_block(self.fields['params'],effect['slot'],desc['algId'])
            if value is None:continue
            item=dict(id=str(desc['algId']),name=desc['name'],min=desc.get('min',0),max=desc.get('max',1),step=desc.get('step',1),value=value)
            if desc.get('widgetType')==1:item['options']=[dict(value=0,label='Off'),dict(value=1,label='On')]
            if desc.get('options'):item['options']=[dict(value=i,label=name) for i,name in enumerate(desc['options'])]
            parameters.append(item)
        return parameters
    def execute(self,action=None):
        state=self.snapshot()
        if not action:return state
        request=action if isinstance(action,dict) else {};op=request.get('op',action)
        if request.get('patch',state['patch_number'])!=state['patch_number']:raise ValueError('Patch cambiata: ripeti il comando')
        if 'slot' in request:
            index=next((i for i,effect in enumerate(state['effects']) if effect['slot']==request['slot']),None)
            if index is None:raise ValueError('Modulo non disponibile')
            if request.get('effect_id',state['effects'][index]['id'])!=state['effects'][index]['id']:raise ValueError('Il modello dell’effetto è cambiato')
            self.selected=index;state=self.snapshot()
        if op in ('patch-next','patch-previous','patch-select'):
            target=request.get('number',0)-1 if op=='patch-select' else self.number+(1 if op=='patch-next' else -1)
            if type(target) is not int:raise ValueError('Patch non valida')
            target=max(0,min(self.protocol.PRESET_COUNT-1,target));self.client.select(target)
        elif op in ('effect-next','effect-previous'):self.selected=(self.selected+(1 if op=='effect-next' else -1))%max(1,state['effect_count'])
        elif op in ('parameters','set-parameters'):
            parameters=self.parameters()
            if op=='set-parameters':
                changes=request.get('values');validated=validate_changes(parameters,changes)
                for parameter,value in validated:self.client.send(self.protocol.set_param(state['effect_slot'],int(parameter['id']),value))
                state=self.snapshot();parameters=self.parameters();verify_changes(parameters,changes)
            return parameter_state(state,parameters)
        elif op=='select-effect':pass
        elif op=='toggle':
            if state['effect_slot'] is None:raise ValueError('Nessun effetto selezionato')
            expected=not state['enabled'];self.client.send(self.protocol.module_state(state['effect_slot'],expected))
            confirmed=self.snapshot()
            if confirmed['enabled']!=expected:raise OSError('Pocket Master non ha confermato On/Off')
            return confirmed
        else:raise ValueError('Comando Pocket Master non valido')
        return self.snapshot()
