"""Identity and command selection for independent engines sharing one clock."""
import json,time

ACTIONS=('record_play','overdub','pause','next')


def instance(config, number):
    if not 1 <= number <= config.get('instances',1):raise ValueError('Istanza non valida')
    return dict(config=dict(jack_client=config['jack_client'] if number==1 and config.get('primary_client') else f'{config["jack_client"]}_{number}',
                            osc_port=config['osc_port']+number-1,
                            monitor_dry=1. if number==1 else 0.),
                socket=f'{config.get("instance_prefix","triple-looper")}-{number}.sock',
                status=f'{config.get("instance_prefix","triple-looper")}-{number}.status.json')


def pedal_action(raw):
    if len(raw)==3 and raw[0]&0xf0==0xb0 and 80<=raw[1]<=83 and raw[2]>0:
        return ACTIONS[raw[1]-80]


class Selection:
    def __init__(self,count=4):self.count=count;self.selected=1
    def dispatch(self,text):
        if text=='next':
            self.selected=self.selected%self.count+1
            return []
        if text.startswith('select:'):
            number=int(text.partition(':')[2])
            if 1<=number<=self.count:self.selected=number
            return []
        if text.startswith('{'):
            data=json.loads(text)
            if data.get('action')=='loop-volume':return [(self.selected,text)]
            if data.get('token'):
                # Tokens are unique to the requesting Kit; others ignore them.
                return [(i,text) for i in range(1,self.count+1)]
        if text in ('record','record_play','overdub','undo','pause','clear','save'):
            return [(self.selected,text)]
        return []


class PedalGestures:
    """B/C use release for short actions and one hold action without a false tap."""
    def __init__(self,hold_seconds=.8):
        self.hold_seconds=hold_seconds;self.reset()
    def reset(self):self.pressed={};self.fired=set();self.last_cc=None
    def feed(self,raw,now=None):
        now=time.monotonic() if now is None else now
        if len(raw)!=3 or raw[0]&0xf0!=0xb0 or not 80<=raw[1]<=83:return None
        cc=raw[1];self.last_cc=cc
        if cc not in (81,82):return pedal_action(raw)
        if raw[2]>0:
            if cc not in self.pressed:self.pressed[cc]=now;self.fired.discard(cc)
            return None
        if cc not in self.pressed:return None
        started=self.pressed.pop(cc)
        action=None if cc in self.fired else self.hold_action(cc) if now-started>=self.hold_seconds else ACTIONS[cc-80]
        self.fired.discard(cc);return action
    @staticmethod
    def hold_action(cc):return 'undo' if cc==81 else 'clear'
    def poll(self,now=None):
        now=time.monotonic() if now is None else now
        for cc,started in self.pressed.items():
            if cc not in self.fired and now-started>=self.hold_seconds:
                self.fired.add(cc);self.last_cc=cc;return self.hold_action(cc)


class LooperPedals:
    """One hardware gesture reader shared by the dual and quad hosts."""
    def __init__(self,selection,command,command_for,name):
        self.selection=selection;self.command=command;self.command_for=command_for;self.name=name
        self.seq=None;self.source=None;self.scan=0;self.gestures=PedalGestures();self.targets={81:1,82:1}
    def poll(self):
        from alsa_midi import Sequencer,devices
        if time.monotonic()>=self.scan:
            self.scan=time.monotonic()+1
            found=devices(names=('SINCO',));device=found[0] if found else None
            source=(device['client'],device['port']) if device else None
            if self.seq is None or source!=self.source:
                self.close();self.gestures.reset();self.seq=Sequencer(self.name);self.source=source
                if device:self.seq.connect(device)
        if self.seq is None:return
        for origin,raw in self.seq.pending():
            if origin!=self.source:continue
            if len(raw)==3 and raw[0]&0xf0==0xb0 and raw[1] in (81,82) and raw[2]>0 and raw[1] not in self.gestures.pressed:
                self.targets[raw[1]]=self.selection.selected
            action=self.gestures.feed(raw)
            if action:self.command_for(self.targets[self.gestures.last_cc],action) if action in ('overdub','undo','pause','clear') else self.command(action)
        action=self.gestures.poll()
        if action:self.command_for(self.targets[self.gestures.last_cc],action)
    def close(self):
        if self.seq:self.seq.close();self.seq=None


def mirrored_routes(graph,config):
    """Mirror the established primary signal path, with one dry monitor only."""
    clients=[instance(config,i)['config']['jack_client'] for i in range(1,config['instances']+1)]
    wanted=set();existing=set()
    for client in clients[1:]:
        for channel in (1,2):
            primary_in=f'{clients[0]}:common_in_{channel}';target=f'{client}:common_in_{channel}'
            source=f'{client}:common_out_{channel}';primary_out=f'{clients[0]}:common_out_{channel}'
            if target in graph:
                existing.update((p,target) for p in graph[target]['connections'])
                wanted.update((p,target) for p in graph.get(primary_in,{}).get('connections',[]) if p in graph and p.partition(':')[0] not in clients)
            if source in graph:
                existing.update((source,p) for p in graph[source]['connections'])
                wanted.update((source,p) for p in graph.get(primary_out,{}).get('connections',[]) if p in graph and p.partition(':')[0] not in clients)
    return wanted-existing,existing-wanted
