"""Identity and command selection for independent engines sharing one clock."""
import json,math,time

ACTIONS=('record_play','overdub','pause','next')
CONTEXT_NAMES={'drums':'Batteria','routing':'Routings','editor':'Ingresso'}

def context_name(context):
    return CONTEXT_NAMES.get(context, 'Master Loop Control' if context==0 else f'Loop {context}')


def master_state(loops,fallback=None):
    """Use audio telemetry from the longest valid recording as master reference."""
    available=[state for state in loops if state.get('ready') and
               isinstance(state.get('loop_seconds'),(int,float)) and
               math.isfinite(state['loop_seconds']) and state['loop_seconds']>0]
    source=max(available,key=lambda state:state['loop_seconds'],default=fallback or {})
    return dict(source,ready=bool(loops) and all(state.get('ready') for state in loops),
                state=4 if source.get('state') in (2,3,4,5) else 14)


def instance(config, number):
    if not 1 <= number <= config.get('instances',1):raise ValueError('Istanza non valida')
    return dict(config=dict(jack_client=config['jack_client'] if number==1 and config.get('primary_client') else f'{config["jack_client"]}_{number}',
                            osc_port=config['osc_port']+number-1,
                            monitor_dry=1. if number==1 and not config.get('direct_pre_monitor') else 0.),
                socket=f'{config.get("instance_prefix","triple-looper")}-{number}.sock',
                status=f'{config.get("instance_prefix","triple-looper")}-{number}.status.json')


def send_command(transport,config,number,action):
    """Master commands go to the drum coordinator; loop commands to their engine."""
    from drums_config import RUNTIME,DRUMS_SOCKET
    payload=json.dumps(dict(action=action)).encode() if number==0 else action.encode()
    destination=DRUMS_SOCKET if number==0 else RUNTIME/context_socket(config,number) if isinstance(number,str) else RUNTIME/instance(config,number)['socket']
    transport.sendto(payload,str(destination))


def context_socket(config,context):
    return f'{config.get("instance_prefix","triple-looper")}-{context}.sock'


def pedal_action(raw):
    if len(raw)==3 and raw[0]&0xf0==0xb0 and 80<=raw[1]<=83 and raw[2]>0:
        return ACTIONS[raw[1]-80]


class Selection:
    def __init__(self,count=4,contexts=(),bindings=None,hold_bindings=None,*,post_fx=False):
        self.count=count;self.selected=1;self.post_fx=post_fx;self.hold_bindings=hold_bindings or {}
        self.bindings={0:{'record_play':'master:start','overdub':'master:sync-toggle','pause':'master:pause'},**(bindings or {})}
        self.contexts=tuple(range(count+1))+tuple(contexts)
        if len(set(self.contexts))!=len(self.contexts) or any(c not in CONTEXT_NAMES for c in contexts):
            raise ValueError('Contesti Chocolate non validi')
        self.navigation=tuple(context for context in ('drums',0,'editor',*range(1,count+1))
                              if context in self.contexts)
    def post_fx_target(self):
        if self.post_fx and (self.selected=='drums' or isinstance(self.selected,int) and self.selected>0):
            return f'post-fx-{self.selected}'
    def dispatch(self,text):
        if text in ('next','previous'):
            step=1 if text=='next' else -1
            if self.selected in self.navigation:
                index=self.navigation.index(self.selected)+step
            else:
                index=0 if step==1 else -1
            self.selected=self.navigation[index%len(self.navigation)]
            return []
        if text.startswith('select:'):
            value=text.partition(':')[2]
            number=int(value) if value.isdigit() else value
            if number in self.contexts:self.selected=number
            return []
        if text=='post-fx-toggle':
            target=self.post_fx_target()
            return [(target,text)] if target else []
        if text in ('drums:toggle','drums:start','drums:stop','drums:pause','drums:fill','drums:sync-toggle'):return [(0,text)]
        if text.startswith('master:'):
            return [(0,text)] if text in ('master:start','master:stop','master:stop-now','master:sync-toggle','master:pause','master:toggle') else []
        if text in ('master-hold','master-pause','master-resume'):
            return [(i,text) for i in range(1,self.count+1)]
        if self.selected in self.bindings and text in ('record','record_play','overdub','pause','undo','clear','save','patch_previous','effect_previous','channel_mute'):
            action=self.bindings[self.selected].get(text)
            if not action:return []
            target=action.partition(':')[0]
            return [(target if target in self.contexts and target!='drums' else 0,action)]
        if text.startswith('{'):
            data=json.loads(text)
            if data.get('action')=='editor-control':return [('editor',text)] if self.selected=='editor' else []
            if data.get('action')=='master-stop':return [(i,text) for i in range(1,self.count+1)]
            if data.get('action') in ('loop-volume','loop-pan','loop-record-mode'):return [(self.selected,text)] if isinstance(self.selected,int) and self.selected>0 else []
            if data.get('token'):
                # Tokens are unique to the requesting Kit; others ignore them.
                return [(i,text) for i in range(1,self.count+1)]
        if text in ('record','record_play','record_in_place','loop-record-toggle','overdub','undo','pause','pause_toggle','stop','stop_fade','clear','save'):
            # On a loop, C short is Pause On/Off.
            return [(self.selected,'pause_toggle' if text=='pause' else text)] if isinstance(self.selected,int) and self.selected>0 else []
        return []


    def long_actions(self):
        is_loop=isinstance(self.selected,int) and self.selected>0
        configured=self.hold_bindings.get(self.selected)
        if configured is not None:actions={80+ACTIONS.index(key):value for key,value in configured.items()}
        elif is_loop:actions={80:'clear',81:'undo',82:'stop_fade'}  # A long Clear, C long stop with fade
        elif self.selected==0:actions={82:'master:stop'}
        elif self.selected=='drums':actions={81:'drums:fill',82:'drums:stop'}  # B long Fill, C long stop with fade
        else:actions={}
        if self.selected=='drums' and self.post_fx_target():actions[80]='post-fx-toggle'
        return actions


class PedalGestures:
    """Resolve short/long gestures once, keeping context navigation global."""
    def __init__(self,hold_seconds=.8):
        self.hold_seconds=hold_seconds;self.reset()
    def reset(self):self.pressed={};self.fired=set();self.last_cc=None;self.holds={}
    def feed(self,raw,now=None,hold=True,hold_actions=None):
        now=time.monotonic() if now is None else now
        if len(raw)!=3 or raw[0]&0xf0!=0xb0 or not 80<=raw[1]<=83:return None
        cc=raw[1];self.last_cc=cc
        actions=dict(({81:'undo',82:'clear'} if hold else {}) if hold_actions is None else hold_actions)
        actions[83]='previous'
        if cc not in (81,82) and cc not in actions and cc not in self.pressed:return pedal_action(raw)
        if raw[2]>0:
            if cc not in self.pressed:self.pressed[cc]=now;self.holds[cc]=actions.get(cc);self.fired.discard(cc)
            return None
        if cc not in self.pressed:return None
        started=self.pressed.pop(cc)
        action=None if cc in self.fired else self.holds[cc] if self.holds.get(cc) and now-started>=self.hold_seconds else ACTIONS[cc-80]
        self.fired.discard(cc);self.holds.pop(cc,None);return action
    @staticmethod
    def hold_action(cc):return 'undo' if cc==81 else 'clear'
    def poll(self,now=None):
        now=time.monotonic() if now is None else now
        for cc,started in self.pressed.items():
            if self.holds.get(cc) and cc not in self.fired and now-started>=self.hold_seconds:
                self.fired.add(cc);self.last_cc=cc;return self.holds[cc]


class LooperPedals:
    """One hardware gesture reader shared by the dual and quad hosts."""
    def __init__(self,selection,command,command_for,name):
        self.selection=selection;self.command=command;self.command_for=command_for;self.name=name
        self.seq=None;self.source=None;self.scan=0;self.gestures=PedalGestures();self.targets={80:1,81:1,82:1}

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
            if len(raw)==3 and raw[0]&0xf0==0xb0 and raw[1] in (80,81,82) and raw[2]>0 and raw[1] not in self.gestures.pressed:
                self.targets[raw[1]]=self.selection.selected
            action=self.gestures.feed(raw,hold_actions=self.selection.long_actions())
            self.dispatch_gesture(action)
        action=self.gestures.poll()
        self.dispatch_gesture(action)
    def dispatch_gesture(self,action):
        if action:
            if self.gestures.last_cc==83:self.command(action)
            else:self.command_for(self.targets[self.gestures.last_cc],action)
    def close(self):
        if self.seq:self.seq.close();self.seq=None


def mirrored_routes(graph,config,*,mirror_outputs=True):
    """Mirror the primary looper connections."""
    clients=[instance(config,i)['config']['jack_client'] for i in range(1,config['instances']+1)]
    wanted=set();existing=set()
    for client in clients[1:]:
        for channel in (1,2):
            primary_in=f'{clients[0]}:common_in_{channel}';target=f'{client}:common_in_{channel}'
            source=f'{client}:common_out_{channel}';primary_out=f'{clients[0]}:common_out_{channel}'
            if target in graph:
                existing.update((p,target) for p in graph[target]['connections'])
                wanted.update((p,target) for p in graph.get(primary_in,{}).get('connections',[]) if p in graph and p.partition(':')[0] not in clients)
            if mirror_outputs and source in graph:
                existing.update((source,p) for p in graph[source]['connections'])
                wanted.update((source,p) for p in graph.get(primary_out,{}).get('connections',[]) if p in graph and p.partition(':')[0] not in clients)
    return wanted-existing,existing-wanted
