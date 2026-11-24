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


class MidiFrames:
    """ALSA may split SysEx at arbitrary byte boundaries."""
    def __init__(self):self.buffer=bytearray()
    def feed(self,raw):
        if raw and raw[0]==0xf0:self.buffer.clear()
        if not self.buffer and (not raw or raw[0]!=0xf0):return [raw]
        if raw and (0x80<=raw[0]<0xf0 or raw[0]>=0xf8):return [raw]
        self.buffer.extend(raw)
        if len(self.buffer)>65536:self.buffer.clear();raise ValueError('Risposta Zoom troppo lunga')
        if self.buffer and self.buffer[-1]==0xf7:
            frame=bytes(self.buffer);self.buffer.clear();return [frame]
        return []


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
        if identity not in (0,1):effects.append(dict(slot=slot,id=identity,enabled=bool(value&1)))
    return dict(name=data[26:36].decode('ascii','replace').strip(),effects=effects)


class ZoomControl:
    def __init__(self,config,sequencer=None,discover=None):
        from alsa_midi import Sequencer,devices
        self.config=config;self.create=sequencer or Sequencer;self.discover=discover or devices
        self.seq=None;self.target=None;self.frames=MidiFrames();self.selected=0;self.patch_number=None
        self.timeout=float(config.get('timeout_seconds',.8))
        self.prefix=bytes((0xf0,0x52,0,config['device_id']))
        self.state={}
    def close(self):
        if self.seq:self.seq.close()
        self.seq=None;self.target=None;self.patch_number=None;self.state={};self.frames=MidiFrames()
    def connect(self):
        ports=self.discover(names=tuple(self.config['midi_names']))
        if len(ports)!=1:self.close();raise OSError('Collega una sola pedaliera Zoom compatibile')
        target=ports[0]
        if self.target==target and self.seq:return
        self.close();self.seq=self.create('FX-Kit Effetti');self.target=target;self.seq.connect(target)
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
        list(self.pending());self.send(body);deadline=time.monotonic()+self.timeout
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
    def snapshot(self):
        self.connect();number=self.current()
        raw=self.request(b'\x64\x13',lambda raw:raw.startswith(self.prefix+b'\x64\x12\x01'))
        patch=decode_patch(raw,self.config['max_effect_slots'])
        if number!=self.patch_number:self.selected=0
        self.patch_number=number;self.effects=patch['effects']
        self.selected=min(self.selected,max(0,len(self.effects)-1))
        effect=self.effects[self.selected] if self.effects else None
        name='Nessun effetto'
        if effect:
            slot=effect['slot']
            raw=self.request(bytes((0x64,2,slot,slot,0)),lambda raw:raw.startswith(self.prefix+bytes((0x64,1,slot))))
            name=f'Effetto {slot+1}'
            for offset in range(6,len(raw)-14,14):
                if raw[offset+1:offset+3]==b'\x01\x00':name=raw[offset+4:offset+14].split(b'\0',1)[0].decode('ascii','replace').strip() or name
        self.state=dict(connected=True,patch_number=number+1,patch_count=self.patch_count,patch_name=patch['name'],
                        effect_number=self.selected+1 if effect else 0,effect_count=len(self.effects),effect_name=name,
                        effect_slot=effect['slot'] if effect else None,enabled=effect['enabled'] if effect else False)
        return dict(self.state)
    def execute(self,action=None):
        previous=dict(self.state);state=self.snapshot()
        if not action:return state
        if action in ('patch-next','patch-previous'):
            target=self.patch_number+(1 if action=='patch-next' else -1)
            if self.config.get('patch_wrap',False):target%=self.patch_count
            else:target=max(0,min(self.patch_count-1,target))
            self.seq.send_program(self.target,*divmod(target,self.bank_size))
            time.sleep(.08)
            if self.current()!=target:raise OSError('Cambio patch Zoom non confermato')
        elif action=='effect-next':
            if self.effects:self.selected=(self.selected+1)%len(self.effects)
        elif action=='toggle':
            if not self.effects:raise ValueError('La patch non contiene effetti selezionabili')
            if previous and any(previous.get(key)!=state[key] for key in ('patch_number','effect_slot','effect_name')):
                raise ValueError('Patch cambiata: seleziona nuovamente l’effetto')
            slot=state['effect_slot'];enabled=not state['enabled']
            self.send(b'\x50')
            self.send(bytes((0x64,3,0,slot,0,int(enabled),0,0,0,0)))
            time.sleep(.04)
            confirmed=self.snapshot()
            if confirmed['enabled']!=enabled:raise OSError('Stato effetto Zoom non confermato')
            return confirmed
        else:raise ValueError('Comando effetto non valido')
        return self.snapshot()
