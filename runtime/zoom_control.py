"""Live Zoom G-series controls, using the existing ALSA transport.

Wire format references (protocol facts; no upstream implementation dependency):
https://github.com/mungewell/zoom-zt2
https://github.com/cwoodard1121/zoom-g3xn-agent-skill/blob/main/g3xn/protocol.py
Only patch selection and parameter 0 (effect on/off) are written. Patch dumps,
firmware, effect installation and stored patch writes are outside this driver.
"""
import binascii
import struct
import time
import json
from pathlib import Path
from parameter_controls import parameter_state,validate_changes,verify_changes


from alsa_midi import MidiFrames,clients_present


def decode_patch(frame,max_slots):
    if len(frame)<15 or frame[4:7]!=b'\x64\x12\x01':raise ValueError('Risposta patch Zoom non valida')
    size=frame[7]+128*frame[8];packed=frame[9:-6];data=bytearray()
    if not 36<=size<=16383:raise ValueError('Dimensione patch Zoom non valida')
    if any(value>127 for value in packed):raise ValueError('Codifica patch Zoom non valida')
    for pos in range(0,len(packed),8):
        block=packed[pos:pos+8]
        for bit,value in enumerate(block[1:]):data.append(value|((block[0]>>(6-bit)&1)<<7))
    data=bytes(data[:size]);crc=sum(value<<(7*i) for i,value in enumerate(frame[-6:-1]))
    if len(data)!=size or binascii.crc32(data)!=(crc^0xffffffff):raise ValueError('Checksum patch Zoom non valido')
    if data[:4]!=b'PTCF' or struct.unpack_from('<I',data,8)[0]!=1:raise ValueError('Formato patch Zoom non supportato')
    length=struct.unpack_from('<I',data,4)[0];count=struct.unpack_from('<I',data,12)[0]
    if not 36<=length<=len(data) or not 0<=count<=max_slots:raise ValueError('Catena effetti Zoom non valida')
    offset=36+count*4;records=None
    while offset+8<=length:
        tag=data[offset:offset+4];n=struct.unpack_from('<I',data,offset+4)[0];offset+=8
        if offset+n>length:raise ValueError('Blocco patch Zoom incompleto')
        if tag==b'EDTB':records=data[offset:offset+n]
        offset+=n
    if records is None or len(records)!=24*count:raise ValueError('Effetti patch Zoom incompleti')
    effects=[]
    for slot in range(count):
        value=int.from_bytes(records[slot*24:slot*24+4],'little');identity=(value>>1)&0x1fffffff
        if identity not in (0,1):
            bits=int.from_bytes(records[slot*24:slot*24+24],'little')>>30;values=[]
            for width in (12,12,12,12,12,8,8,8,12,12,12,12):values.append(bits&((1<<width)-1));bits>>=width
            effects.append(dict(slot=slot,id=identity,enabled=bool(value&1),values=values))
    return dict(name=data[26:36].decode('ascii','replace').strip(),effects=effects)


class ZoomControl:
    def __init__(self,config,sequencer=None,discover=None):
        from alsa_midi import Sequencer,devices
        self.config=config;self.create=sequencer or Sequencer;self.discover=discover or devices
        self.seq=None;self.target=None;self.frames=MidiFrames();self.selected=0;self.patch_number=None
        self.timeout=float(config.get('timeout_seconds',.8))
        self.prefix=bytes((0xf0,0x52,0,config['device_id']))
        self.state={};self.names={};self.page=None;self.effect_names={}
    def close(self):
        if self.seq:self.seq.close()
        self.seq=None;self.target=None;self.patch_number=None;self.state={};self.frames=MidiFrames();self.names={};self.page=None;self.effect_names={}
    def connect(self):
        if clients_present(self.config.get('exclusive_midi_clients',())):
            self.close()
            raise RuntimeError('Controllo Zoom affidato a ToneLib Zoom: chiudi l’editor desktop per riprendere i controlli diretti')
        ports=self.discover(names=tuple(self.config['midi_names']))
        if len(ports)!=1:self.close();raise OSError('Collega una sola pedaliera Zoom compatibile')
        target=ports[0]
        if self.target==target and self.seq:return
        self.close();self.seq=self.create('FX-Kit Effetti');self.target=target;self.seq.connect(target)
        # Current-program queries require an editor session, even though patch
        # storage information and edit-buffer reads also work outside it.
        self.send(b'\x50')
        reply=self.request(b'\x44',lambda raw:raw.startswith(self.prefix+b'\x43'))
        if len(reply)<13:raise ValueError('Informazioni patch Zoom incomplete')
        self.patch_count=reply[5]+128*reply[6];self.bank_size=reply[11]+128*reply[12]
        if not 1<=self.bank_size<=128 or not 1<=self.patch_count<=128*self.bank_size:
            raise ValueError('Organizzazione patch Zoom non supportata')
    def pending(self):
        for source,raw in self.seq.pending():
            if source==(self.target['client'],self.target['port']):yield from self.frames.feed(raw)
    def send(self,body):self.seq.send(self.target,self.prefix+body+b'\xf7')
    def request(self,body,match):
        self.seq.discard_pending();self.frames=MidiFrames();self.send(body);deadline=time.monotonic()+self.timeout
        while time.monotonic()<deadline:
            for raw in self.pending():
                if match(raw):return raw
            time.sleep(.004)
        raise TimeoutError('Zoom non risponde: controlla il collegamento USB')
    def current(self):
        bank=[0]
        def match(raw):
            if len(raw)==3 and raw[:2]==b'\xb0\x20':bank[0]=raw[2]
            return len(raw)==2 and raw[0]==0xc0
        raw=self.request(b'\x33',match);number=bank[0]*self.bank_size+raw[1]
        if not 0<=number<self.patch_count:raise ValueError('Numero patch Zoom non valido')
        return number
    def screen(self,slot):
        raw=self.request(bytes((0x64,2,slot,slot,0)),lambda raw:raw.startswith(self.prefix+bytes((0x64,1,slot))))
        cells={}
        for offset in range(6,len(raw)-14,14):
            param,kind=raw[offset+1:offset+3];text=raw[offset+4:offset+14].split(b'\0',1)[0].decode('ascii','replace').strip()
            cells.setdefault(param,{})['name' if kind else 'value']=text
        return cells
    def patch_page(self):
        size=self.config.get('page_size',12);start=self.page*size+1
        for number in range(start,min(start+size,self.patch_count+1)):
            if number in self.names:continue
            bank,index=divmod(number-1,self.bank_size)
            body=bytes((0x46,0,0,bank&127,bank>>7,index&127,index>>7))
            raw=self.request(body,lambda raw:len(raw)>13 and raw[:4]==self.prefix and raw[4] in (0x45,0x47) and raw[5:11]==body[1:])
            patch=decode_patch(self.prefix+b'\x64\x12\x01'+raw[11:],self.config['max_effect_slots'])
            self.names[number]=patch['name']
        return [dict(number=number,name=self.names[number]) for number in range(start,min(start+size,self.patch_count+1))]
    def snapshot(self,prefetch=True):
        self.connect();number=self.current()
        raw=self.request(b'\x64\x13',lambda raw:raw.startswith(self.prefix+b'\x64\x12\x01'))
        patch=decode_patch(raw,self.config['max_effect_slots'])
        if number!=self.patch_number:self.selected=0;self.page=number//self.config.get('page_size',12)
        self.patch_number=number;self.names[number+1]=patch['name'];self.effects=patch['effects']
        self.selected=min(self.selected,max(0,len(self.effects)-1))
        for effect in self.effects:
            if effect['id'] not in self.effect_names:
                cells=self.screen(effect['slot']);self.effect_names[effect['id']]=cells.get(1,{}).get('value') or f'Effetto {effect["slot"]+1}'
            effect['name']=self.effect_names[effect['id']]
        effect=self.effects[self.selected] if self.effects else None
        self.state=dict(connected=True,patch_number=number+1,patch_count=self.patch_count,patch_name=patch['name'],
                        effect_number=self.selected+1 if effect else 0,effect_count=len(self.effects),effect_name=effect['name'] if effect else 'Nessun effetto',
                        effect_slot=effect['slot'] if effect else None,enabled=effect['enabled'] if effect else False,
                        effects=self.effects)
        if self.config.get('page_size',0)>0:
            if prefetch and len(self.names)<self.patch_count:
                self.page=next(number for number in range(self.patch_count) if number+1 not in self.names)//self.config['page_size']
                self.patch_page()
            self.state['patches']=[dict(number=number,name=self.names.get(number,'')) for number in range(1,self.patch_count+1)]
        return dict(self.state)
    def parameters(self):
        effect=self.effects[self.selected]
        catalog=json.loads(Path(__file__).with_name('zoom_parameters.json').read_text())
        definition=catalog.get(str(effect['id']))
        if not definition:raise ValueError('Modello Zoom non ancora descritto: usa l’editor nativo')
        parameters=[]
        for index,desc in enumerate(definition.get('params',[])):
            if index>=len(effect['values']):break
            display=desc.get('display',{});offset=display.get('offset',0)
            item=dict(id=str(index),name=desc['name'],min=offset,max=desc['max']+offset,step=1,value=effect['values'][index]+offset,offset=offset)
            if 'options' in display:item['options']=[dict(value=i,label=name) for i,name in enumerate(display['options'])]
            parameters.append(item)
        return parameters
    def execute(self,action=None):
        previous=dict(self.state);state=self.snapshot(prefetch=not bool(action))
        if not action:return state
        request=action if isinstance(action,dict) else {}
        op=request.get('op',action)
        if request.get('patch',state['patch_number'])!=state['patch_number']:raise ValueError('Patch cambiata: ripeti il comando')
        if 'slot' in request:
            selected=next((i for i,effect in enumerate(self.effects) if effect['slot']==request['slot']),None)
            if selected is None:raise ValueError('Effetto non disponibile')
            if request.get('effect_id',self.effects[selected]['id'])!=self.effects[selected]['id']:raise ValueError('La catena effetti è cambiata')
            self.selected=selected;state=self.snapshot(prefetch=False)
        if op in ('patch-next','patch-previous','patch-select'):
            target=request.get('number',0)-1 if op=='patch-select' else self.patch_number+(1 if op=='patch-next' else -1)
            if type(target) is not int:raise ValueError('Patch non valida')
            if op=='patch-select' and not 0<=target<self.patch_count:raise ValueError('Patch fuori intervallo')
            if self.config.get('patch_wrap',False):target%=self.patch_count
            else:target=max(0,min(self.patch_count-1,target))
            self.seq.send_program(self.target,*divmod(target,self.bank_size));time.sleep(.08)
            if self.current()!=target:raise OSError('Cambio patch Zoom non confermato')
        elif op=='patch-page':
            page=request.get('page');maximum=(self.patch_count-1)//self.config.get('page_size',12)
            if type(page) is not int or not 0<=page<=maximum:raise ValueError('Pagina patch non valida')
            self.page=page
        elif op in ('effect-next','effect-previous'):
            if self.effects:self.selected=(self.selected+(1 if op=='effect-next' else -1))%len(self.effects)
        elif op in ('parameters','set-parameters'):
            parameters=self.parameters()
            if op=='set-parameters':
                changes=request.get('values');validated=validate_changes(parameters,changes)
                self.send(b'\x50')
                for parameter,value in validated:
                    raw=int(value-parameter.get('offset',0))
                    self.send(bytes((0x64,3,0,state['effect_slot'],int(parameter['id'])+2))+bytes((raw>>shift)&127 for shift in (0,7,14,21,28)))
                time.sleep(.06);state=self.snapshot(prefetch=False);parameters=self.parameters();verify_changes(parameters,changes)
            return parameter_state(state,parameters)
        elif op=='select-effect':pass
        elif op=='toggle':
            if not self.effects:raise ValueError('La patch non contiene effetti selezionabili')
            if not request and previous and any(previous.get(key)!=state[key] for key in ('patch_number','effect_slot','effect_name')):
                raise ValueError('Patch cambiata: seleziona nuovamente l’effetto')
            slot=state['effect_slot'];value=int(not state['enabled'])
            self.send(b'\x50');self.send(bytes((0x64,3,0,slot,0,value,0,0,0,0)))
            time.sleep(.04);confirmed=self.snapshot(prefetch=False)
            if int(confirmed['enabled'])!=value:raise OSError('Modifica non confermata dalla Zoom')
            return confirmed
        else:raise ValueError('Comando effetto non valido')
        return self.snapshot(prefetch=False)
