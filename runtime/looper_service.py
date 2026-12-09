#!/usr/bin/python3
"""Own the dedicated SooperLooper engine and translate the four looper pedals."""
import fcntl,json,os,secrets,selectors,signal,socket,subprocess,time
import xml.etree.ElementTree as ET
from pathlib import Path
from osc import encode,decode
from controls import transition,loop_gain,loop_pan_positions
from stop_fade import StopFade, fade_seconds, DEFAULT_SECONDS
from drums_config import SETTINGS as DRUM_SETTINGS, DRUMS_SOCKET as DRUMS
from app_resources import application_root, application_id
from drums_config import RUNTIME, STATUS, LOOPER_SOCKET
APP=application_id()
ROOT=application_root()
CONFIG=json.loads((ROOT/'config/kit.json').read_text())
SESSION=ROOT/'state/looper.slsess'
RECORD_LATE_WINDOW_MS=500.
OPTIONS=ROOT/f'state/looper-options-{os.environ.get("FX_KIT_LOOPER_INSTANCE","0")}.json'
SOCKET=LOOPER_SOCKET
FLAG=RUNTIME/('kit.active' if APP=='sonicmaster-kit' else APP+'.active')
INSTANCE=int(os.environ.get('FX_KIT_LOOPER_INSTANCE','0'))
if INSTANCE:
 from multi_loop import instance
 spec=instance(CONFIG,INSTANCE)
 CONFIG={**CONFIG,**spec['config']}
 if INSTANCE!=1 or not CONFIG.get('primary_client'):SESSION=ROOT/f'state/looper-{INSTANCE}.slsess'
 SOCKET=RUNTIME/spec['socket'];STATUS=RUNTIME/spec['status']
 if INSTANCE!=1 or not CONFIG.get('primary_client'):FLAG=RUNTIME/f'{APP}-{INSTANCE}.active'

class Kit:
 def __init__(self):
  self.running=True;self.engine=None;self.ready=False;self.state=-1;self.length=0.;self.next_start=0;self.save_at=None
  self.telemetry={};self.scene_pending=None
  try:self.wait_loop=json.loads(OPTIONS.read_text()).get('wait_loop',True) is True
  except (OSError,ValueError,AttributeError):self.wait_loop=True
  self.dub_active=False;self.dub_undo=False;self.undo_pending=False;self.undo_pause=None;self.after_undo_action=None
  self.stop_fade=None;self.output_wet=1.;self.restoring_wet=False
  self.fade_completion=None;self.after_fade_action=None
  self.pending_restart=None;self.restart_deadline=0
  self.pending_intro=None;self.intro_armed=False;self.intro_deadline=0
  self.canceling_intro=False;self.cancel_check_at=0;self.direct_record_pending=False
  self.udp=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);self.udp.bind(('127.0.0.1',0));self.udp.setblocking(False)
  self.url=f'osc.udp://127.0.0.1:{self.udp.getsockname()[1]}/'
  self.control=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
  SOCKET.unlink(missing_ok=True);self.control.bind(str(SOCKET));os.chmod(SOCKET,0o600);self.control.setblocking(False)
  self.selector=selectors.DefaultSelector();self.selector.register(self.udp,selectors.EVENT_READ,'osc');self.selector.register(self.control,selectors.EVENT_READ,'pedal')
  self.log=(ROOT/'log/engine.log').open('a')
 def raw_send(self,path,*args):self.udp.sendto(encode(path,*args),('127.0.0.1',CONFIG['osc_port']))
 def send(self,path,*args):
  self.raw_send(path,*args)
 def hit(self,name):self.send('/sl/0/hit',name)
 def start_engine(self):
  probe=CONFIG.get('jack_probe') or (['jack_lsp'] if os.environ.get('FX_KIT_RASPBERRY')=='1' else ['jack_control','status'])
  if subprocess.run(probe,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=3).returncode:return
  # Saved sessions contain absolute audio paths. Rebase only audio files that
  # actually travel alongside this session when the kit folder is moved.
  if SESSION.is_file():
   tree=ET.parse(SESSION);changed=False
   for loop in tree.findall('.//Looper'):
    audio=loop.get('loop_audio')
    if audio:
     local=SESSION.parent/Path(audio).name
     if local.is_file() and str(local)!=audio:loop.set('loop_audio',str(local));changed=True
   if changed:tree.write(SESSION,encoding='utf-8',xml_declaration=True)
  args=['sooperlooper','-j',CONFIG['jack_client'],'-p',str(CONFIG['osc_port']),'-l','1','-c',str(CONFIG['channels']),'-t',str(CONFIG['loop_seconds']),'-D','no']
  if SESSION.is_file():args+=['-L',str(SESSION)]
  self.engine=subprocess.Popen(args,stdout=self.log,stderr=subprocess.STDOUT)
  self.telemetry={};self.direct_record_pending=False
  self.dub_active=False;self.dub_undo=False;self.undo_pending=False;self.undo_pause=None;self.after_undo_action=None
  self.stop_fade=None;self.output_wet=1.;self.restoring_wet=False
  self.fade_completion=None;self.after_fade_action=None
  self.ready=False;self.state=-1;self.length=0.;self.started=time.monotonic();self.setup_at=0
 def setup(self):
  self.raw_send('/set','selected_loop_num',0.)
  self.send('/set','dry',float(CONFIG.get('monitor_dry',1.)));self.send('/set','wet',1.);self.send('/set','input_gain',1.)
  self.send('/set','auto_disable_latency',1.)
  self.send('/set','late_hit_window_ms',RECORD_LATE_WINDOW_MS)
  for name,value in {'dry':0.,'wet':1.,'input_gain':1.,'feedback':1.,'rec_thresh':0.,'quantize':0.,'round':0.,'sync':0.,'playback_sync':0.,'use_common_ins':1.,'use_common_outs':1.,'fade_samples':64.}.items():
   if name!='wet' or not SESSION.is_file():self.send('/sl/0/set',name,value)
  self.send('/register_auto_update','wet',20,self.url,'/global-update')
  self.send('/get','wet',self.url,'/global-update')
  self.subscribe_loop()
  self.hit('pause_on') if SESSION.is_file() else None
  self.ready=True;FLAG.write_text(str(ROOT)+'\n')
  # Compatibility for an already-running central driver from the previous name.
  legacy=RUNTIME/'tsma-kit.active'
  if APP in ('tsmega-kit','tonelib-kit') and not legacy.exists():
   legacy.unlink(missing_ok=True);legacy.symlink_to(FLAG.name)
  print('SooperLooper pronto',flush=True)
 def subscribe_loop(self):
  controls=('state','loop_len','loop_pos','in_peak_meter','out_peak_meter','wet','pan_1','pan_2')
  previous=getattr(self,'subscription',None)
  if previous:
   slot,path=previous
   for name in controls:self.raw_send(f'/sl/{slot}/unregister_auto_update',name,self.url,path)
  # Returning to a native slot must not accept callbacks from its previous activation.
  self.update_path='/update/'+secrets.token_hex(12)
  self.subscription=(0,self.update_path)
  for name in controls:
   self.send('/sl/0/register_auto_update',name,20,self.url,self.update_path)
   self.send('/sl/0/get',name,self.url,self.update_path)
 def action(self,action):
  if action=='save':self.save();return
  if not self.ready or self.state<0:print('Looper non ancora pronto',flush=True);return
  if action=='loop-record-toggle':self.set_record_mode(not getattr(self,'wait_loop',True));return
  if action.startswith('master-'):self.master_transport(action);return
  if action=='undo':self.undo_dub();return
  if getattr(self,'undo_pause',None) is not None:self.after_undo_action=action;return
  if self.fade_completion is not None:
   if action=='clear':
    self.state=14;self.apply_action('clear');self.confirm_fade_end()
    self.after_fade_action=None
   else:self.after_fade_action=action
   return
  if self.stop_fade is not None:
   if action in ('pause','stop','clear'):
    if action=='clear':self.fade_action='clear'
    return
   self.after_fade_action=action;self.finish_stop_fade();return
  if self.pending_restart:
   self.pending_restart=None
   if action in ('pause','stop'):return
  if action in ('record','record_play','record_play_overdub','record_in_place','pause','stop','clear'):
   self.master_was_playing=False
  if getattr(self,'direct_record_pending',False):
   if action in ('pause','stop','clear'):self.cancel_direct_record()
   if action!='clear':return
  if action=='record_in_place':
   if self.pending_intro or self.scene_pending or self.state in (1,5):return
   if self.state in (2,3):self.apply_action('record_play');return
   if not self.quantized():print('REC senza intro: attiva Sync',flush=True);return
   self.direct_record_pending=True
   commands,_,_=transition('record',self.state,self.length)
   for name in commands:self.hit(name)
   return
  playback=action in ('record_play','record_play_overdub') and self.state not in (0,1,2,3) and self.length>0
  if playback or action in ('pause','stop') and self.state==14 and self.length>0:
   self.restart_playback(at_cycle=playback)
   return
  fresh_record=action in ('record','record_play','record_play_overdub')
  action={'record_play_overdub':'record_play','stop':'pause'}.get(action,action)
  if self.pending_intro and action in ('record','record_play','pause','clear'):
   self.cancel_intro()
   if action!='clear':return
  if fresh_record and self.state not in (1,2,3) and self.quantized():
   self.request_intro();return
  if action=='record_play' and self.state not in (1,2,3,5) and (self.state==0 or self.length<=0) and self.quantized():
   self.request_intro();return
  if action=='clear' or (action=='pause' and self.state!=14):
   self.begin_stop_fade(action);return
  self.apply_action(action)
 def restart_playback(self,at_cycle=False):
  if not self.quantized():self.apply_action('restart');return
  token=secrets.token_hex(12)
  try:self.notify_drums('restart-at-cycle' if at_cycle else 'restart-at-bar',token)
  except OSError as exc:print('Restart sincronizzato non disponibile:',exc,flush=True);return
  self.pending_restart=token;self.restart_deadline=time.monotonic()+(600 if at_cycle else 60)
 def master_transport(self,action,seconds=None,started=None):
  """Global transport never takes the per-loop Stop/Restart toggle path."""
  if action!='master-resume' and getattr(self,'direct_record_pending',False):self.cancel_direct_record()
  if action=='master-stop':
   self.master_was_playing=False;self.pending_restart=None
   if self.pending_intro:self.cancel_intro()
   if self.stop_fade is not None or self.fade_completion is not None:return
   if self.state==1:
    self.hit('pause_on');self.state=14;return
   if self.state in (2,3,4,5) or self.length>0:
    self.send('/sl/0/set','quantize',0.)
    self.send('/sl/0/set','mute_quantized',0.)
    self.begin_stop_fade('pause',seconds,started,force=True)
   return
  if action=='master-resume':
   if getattr(self,'master_was_playing',False) and self.state==14:
    self.send('/sl/0/set','mute_quantized',0.);self.hit('pause_off');self.state=4
   self.master_was_playing=False
   return
  self.master_was_playing=action=='master-pause' and self.state in (2,3,4,5)
  self.pending_restart=None
  if self.pending_intro:self.cancel_intro()
  self.stop_fade=None;self.fade_completion=None;self.after_fade_action=None
  self.undo_pause=None;self.after_undo_action=None
  self.send('/set','wet',self.output_wet)
  self.send('/sl/0/set','quantize',0.)
  self.send('/sl/0/set','mute_quantized',0.)
  if self.state in (2,3):self.hit('record')
  elif self.state==5:self.hit('overdub')
  if self.state in (1,2,3,4,5,14):
   self.hit('pause_on');self.state=14;self.save_at=time.monotonic()+.7

 def apply_action(self,action):
  commands,new_state,save=transition(action,self.state,self.length)
  for name in commands:self.hit(name)
  self.state=new_state
  if action=='clear':self.length=0.;self.dub_active=False;self.dub_undo=False;self.undo_pending=False;self.undo_pause=None;self.after_undo_action=None
  if save:self.save_at=time.monotonic()+.7
  print('Pedale',action,'stato previsto',self.state,flush=True)
 def undo_dub(self):
  # Native Undo can also erase the original take. Offer it only for a DUB
  # tracked in this engine lifetime, closing active overdubbing first.
  if self.stop_fade is not None or self.fade_completion is not None or self.pending_intro or self.length<=0 or self.undo_pause is not None:return
  if self.state==5:
   if not self.undo_pending:self.undo_pending=True;self.hit('overdub')
  elif self.state in (4,14) and self.dub_undo:
   if self.state==14:
    self.undo_pause='play';self.restoring_wet=True;self.send('/set','wet',0.)
   self.hit('undo');self.dub_undo=False;self.save_at=time.monotonic()+.7

 def track_dub(self):
  if getattr(self,'undo_pause',None)=='play' and self.state==4:
   self.undo_pause='pause';self.send('/sl/0/set','mute_quantized',0.);self.hit('pause_on')
  elif getattr(self,'undo_pause',None)=='pause' and self.state==14:
   self.undo_pause=None
   self.send('/sl/0/set','mute_quantized',float(self.quantized()))
   self.send('/set','wet',self.output_wet);self.send('/get','wet',self.url,'/global-update')
   action=self.after_undo_action;self.after_undo_action=None
   if action:self.action(action)
  if self.state==5:self.dub_active=True
  elif self.state in (4,14) and getattr(self,'dub_active',False):
   self.dub_active=False;self.dub_undo=True
  elif self.state in (0,1,2,3):
   self.dub_active=False;self.dub_undo=False;self.undo_pending=False;self.undo_pause=None;self.after_undo_action=None
  if getattr(self,'undo_pending',False) and self.state in (4,14):
   self.undo_pending=False;self.undo_dub()

 def begin_stop_fade(self,action='pause',seconds=None,started=None,force=False):
  if seconds is None:
   try:seconds=fade_seconds(json.loads(DRUM_SETTINGS.read_text()).get('stop_fade_seconds',DEFAULT_SECONDS))
   except (OSError,ValueError,AttributeError):seconds=DEFAULT_SECONDS
  fade=StopFade(seconds,started)
  if action=='clear' and (self.state in (0,14) or self.length<=0 and self.state not in (2,3,5)):
   self.apply_action('clear');return
  commands,new_state,save=transition('pause',self.state,self.length)
  # A global Stop must not turn a stale paused snapshot into a Restart.
  if force and self.state in (0,14):commands=[]
  if not commands and not force:return
  # Close recording/dub now, keep playback audible until the envelope ends.
  for name in commands:
   if name!='pause_on':self.hit(name)
  self.stop_fade=fade;self.fade_action=action
  if self.state in (2,3,5):self.state=4
  if not seconds:self.finish_stop_fade()
 def finish_stop_fade(self):
  if self.stop_fade is None:return
  # Global gain changes are processed separately from quantized audio commands.
  # Keep the output silent until the audio engine confirms the final state.
  self.send('/set','wet',0.)
  self.send('/sl/0/set','mute_quantized',0.)
  self.hit('pause_on');self.state=14
  if self.fade_action=='clear':self.apply_action('clear')
  self.restoring_wet=True
  self.stop_fade=None;self.save_at=time.monotonic()+.7
  self.confirm_fade_end()
 def confirm_fade_end(self):
  self.fade_completion=dict(path='/fade-state/'+secrets.token_hex(12),state=self.state,query_at=0.)
 def receive_fade_state(self,path,args):
  pending=self.fade_completion
  if not pending or path!=pending['path']:return
  if len(args)<3 or args[1]!='state' or int(args[2])!=pending['state']:return
  self.state=pending['state'];self.fade_completion=None
  self.send('/sl/0/set','mute_quantized',float(self.quantized()))
  self.send('/set','wet',self.output_wet)
  self.send('/get','wet',self.url,'/global-update')
  action=self.after_fade_action;self.after_fade_action=None
  if action:self.action(action)
 def poll_stop_fade(self):
  if self.fade_completion is not None:
   now=time.monotonic()
   if now>=self.fade_completion['query_at']:
    self.send('/sl/0/get','state',self.url,self.fade_completion['path'])
    self.fade_completion['query_at']=now+.04
  if self.stop_fade is None:return
  gain=self.stop_fade.gain()
  self.send('/set','wet',self.output_wet*gain)
  if gain<=0:self.finish_stop_fade()
 def quantized(self):
  try:return json.loads(DRUM_SETTINGS.read_text()).get('quantized') is True
  except (OSError,ValueError,AttributeError):return False
 def notify_drums(self,action,token):
  self.control.sendto(json.dumps(dict(action=action,token=token)).encode(),str(DRUMS))
 def request_intro(self,armed=False):
  token=secrets.token_hex(12)
  try:self.notify_drums('record-loop' if getattr(self,'wait_loop',True) else 'record-intro',token)
  except OSError as exc:print('Intro REC non disponibile:',exc,flush=True);return
  if armed:self.hit('undo')
  self.canceling_intro=False
  self.pending_intro=token;self.intro_armed=False;self.intro_deadline=time.monotonic()+600
  self.send('/set','sync_source',-2.)
  print('REC: preparazione e conteggio iniziale',flush=True)
 def cancel_intro(self):
  token=self.pending_intro
  if self.intro_armed:
   self.canceling_intro=True;self.cancel_check_at=time.monotonic()+.04;self.hit('undo')
  self.pending_intro=None;self.intro_armed=False
  if token:
   try:self.notify_drums('cancel-intro',token)
   except OSError:pass
 def cancel_direct_record(self):
  self.direct_record_pending=False
  self.canceling_intro=True;self.cancel_check_at=time.monotonic()+.04
  self.hit('undo')
 def poll_intro(self):
  if self.canceling_intro and time.monotonic()>=self.cancel_check_at:
   self.send('/sl/0/get','state',self.url,getattr(self,'update_path','/update'))
   self.cancel_check_at=time.monotonic()+.05
 def command(self,text):
  if not text.startswith('{'):self.action(text);return
  try:data=json.loads(text)
  except ValueError:return
  if not isinstance(data,dict):return
  if data.get('action')=='loop-record-mode':
   self.set_record_mode(data.get('enabled'))
   return
  if data.get('action') in ('scene-save','scene-load'):
   self.scene_command(data);return
  if data.get('action')=='master-stop':
   if self.ready:self.master_transport('master-stop',data.get('seconds'),data.get('started'))
   return
  if data.get('action')=='loop-pan':
   positions=loop_pan_positions(data.get('pan'))
   if self.ready:
    for name,value in zip(('pan_1','pan_2'),positions):self.send('/sl/0/set',name,value)
    self.save_at=time.monotonic()+.7
   return
  if data.get('action')=='loop-volume':
   gain=loop_gain(data.get('db'))
   if self.ready:
    self.send('/sl/0/set','wet',gain);self.telemetry['wet']=gain
    self.save_at=time.monotonic()+.7
   return
  if self.pending_restart and data.get('token')==self.pending_restart:
   self.pending_restart=None
   if data.get('action')=='restart-ready':self.apply_action('restart')
   else:print('Restart annullato: avviare la batteria per sincronizzare',flush=True)
   return
  if data.get('token')!=self.pending_intro or not self.pending_intro:return
  if data.get('action')=='intro-ready':
   if not self.intro_armed:self.hit('record');self.intro_armed=True
  elif data.get('action')=='intro-failed':self.cancel_intro()
 def set_record_mode(self,enabled):
  if type(enabled) is not bool or self.pending_intro or getattr(self,'direct_record_pending',False):return
  tmp=OPTIONS.with_suffix('.tmp');tmp.write_text(json.dumps(dict(wait_loop=enabled)));tmp.replace(OPTIONS)
  self.wait_loop=enabled
 def scene_command(self,data):
  """Scene jobs share the engine owner, so transient transports cannot leak in."""
  port=data.get('reply_port')
  if type(port) is not int or not 1024<=port<=65535:return
  url=f'osc.udp://127.0.0.1:{port}/'
  try:
   path=Path(data['path']).resolve()
   if not path.is_relative_to((ROOT/'state/performances').resolve()):raise ValueError('Percorso scena non valido')
   if not self.ready or self.state in (1,2,3,5) or self.pending_intro or self.direct_record_pending or self.pending_restart or self.stop_fade is not None or self.fade_completion is not None or self.undo_pause is not None or self.scene_pending is not None:raise ValueError('Attendi la fine di REC, DUB o sfumatura')
   if data['action']=='scene-save':
    if path.exists():raise ValueError('La scena esiste già')
    self.send('/save_session',str(path),url,'/scene-error',1)
   else:
    if self.state not in (0,14):raise ValueError('Ferma il Master prima di caricare una scena')
    tree=ET.parse(path)
    flag=tree.find('.//Control[@name="mute_quantized"]')
    quantized=float(flag.get('value','0')) if flag is not None else 0.
    self.raw_send('/load_session',str(path),url,'/scene-error')
    self.raw_send('/set','selected_loop_num',0.)
    self.send('/sl/0/set','mute_quantized',0.)
    self.hit('pause_on')
    self.scene_pending=dict(url=url,quantized=quantized,deadline=time.monotonic()+5,next_query=0,settle=time.monotonic()+.15)
    self.poll_scene()
    self.dub_active=False;self.dub_undo=False;self.undo_pending=False
    self.pending_restart=None;self.after_undo_action=None;self.after_fade_action=None
    self.telemetry={};self.length=0.;self.state=14;self.save_at=time.monotonic()+1
    self.subscribe_loop()
   if data['action']=='scene-save':self.send('/ping',url,'/scene-ready')
  except (OSError,ValueError,KeyError,ET.ParseError) as exc:
   self.udp.sendto(encode('/scene-error',str(exc)),('127.0.0.1',port))
 def poll_scene(self):
  pending=self.scene_pending
  if pending is None:return
  now=time.monotonic()
  if now>=pending['deadline']:
   self.send('/set','late_hit_window_ms',RECORD_LATE_WINDOW_MS)
   self.send('/sl/0/set','mute_quantized',pending['quantized'])
   port=int(pending['url'].split(':')[-1].strip('/'))
   self.udp.sendto(encode('/scene-error','Caricamento scena: pausa non confermata'),('127.0.0.1',port))
   self.scene_pending=None
  elif now>=pending['next_query']:
   self.send('/sl/0/get','state',self.url,'/scene-state');pending['next_query']=now+.03

 def save(self,final=False):
  if not self.ready:return
  if (not final and (self.stop_fade is not None or self.fade_completion is not None)) or self.state in (1,2,3,5):self.save_at=time.monotonic()+1;return
  self.send('/save_session',str(SESSION),self.url,'/error',1)
  self.save_at=None;print('Salvataggio loop richiesto',flush=True)
 def receive(self):
  try:path,args=decode(self.udp.recv(65536))
  except (ValueError,IndexError,BlockingIOError):return
  if path=='/pong' and not self.ready:self.setup()
  elif path=='/scene-state' and self.scene_pending and len(args)>=3:
   if int(args[2]) in (0,14) and time.monotonic()>=self.scene_pending['settle']:
    pending=self.scene_pending;self.scene_pending=None
    self.send('/set','late_hit_window_ms',RECORD_LATE_WINDOW_MS)
    self.send('/sl/0/set','mute_quantized',pending['quantized'])
    self.send('/ping',pending['url'],'/scene-ready')
  elif path.startswith('/fade-state/'):

   self.receive_fade_state(path,args)
  elif path=='/global-update' and len(args)>=3:
   if args[1]=='wet' and self.stop_fade is None and self.fade_completion is None and self.undo_pause is None:
    value=float(args[2])
    if not self.restoring_wet:self.output_wet=value
    elif abs(value-self.output_wet)<1e-6:self.restoring_wet=False
  elif path==getattr(self,'update_path','/update') and len(args)>=3 and int(args[0])==0:
   if args[1]=='state':
    previous=self.state;self.state=int(args[2]);self.track_dub()
    if self.state in (0,4,14):self.canceling_intro=False
    if getattr(self,'direct_record_pending',False):
     if self.state==2:self.direct_record_pending=False
    elif self.state==2 and self.pending_intro and self.intro_armed:
     try:self.notify_drums('record-started',self.pending_intro)
     except OSError:pass
     self.pending_intro=None;self.intro_armed=False
    elif self.state==1 and previous!=1 and not self.pending_intro and not self.canceling_intro and self.stop_fade is None and self.fade_completion is None and self.quantized():
     self.request_intro(armed=True)
    elif self.state==2 and previous not in (2,3) and not self.pending_intro and not self.canceling_intro and self.stop_fade is None and self.fade_completion is None and self.quantized():
     self.hit('undo');self.request_intro()
   elif args[1]=='loop_len':self.length=float(args[2])
   elif args[1] in ('loop_pos','in_peak_meter','out_peak_meter','wet','pan_1','pan_2'):self.telemetry[args[1]]=float(args[2])
  elif path=='/error':print('SooperLooper:',args,flush=True)
 def run(self):
  last_ping=last_status=0
  try:
   while self.running:
    now=time.monotonic()
    if self.engine is None or self.engine.poll() is not None:
     if now>=self.next_start:
      FLAG.unlink(missing_ok=True);self.ready=False
      self.start_engine();self.next_start=now+2
    if self.engine is not None and self.engine.poll() is None and now-last_ping>=1:
     self.send('/ping',self.url,'/pong');last_ping=now
    for key,_ in self.selector.select(.02):
     if key.data=='osc':self.receive()
     else:
      try:self.command(self.control.recv(2048).decode().strip())
      except (ValueError,BlockingIOError):pass
    if self.save_at is not None and now>=self.save_at:self.save()
    self.poll_intro()
    self.poll_stop_fade();self.poll_scene()
    if self.pending_restart and now>=self.restart_deadline:self.pending_restart=None
    if self.pending_intro and now>=self.intro_deadline:self.cancel_intro()
    if now-last_status>=.1:
     tmp=STATUS.with_suffix('.tmp');tmp.write_text(json.dumps({**self.telemetry,'ready':self.ready,'state':self.state,'paused':self.state==14 and getattr(self,'master_was_playing',False),'can_undo_dub':bool((self.dub_undo or self.state==5) and not self.pending_intro and self.stop_fade is None and self.fade_completion is None and self.undo_pause is None),'wait_loop':self.wait_loop,'intro_pending':bool(self.pending_intro),'record_pending':bool(self.direct_record_pending),'transport_busy':self.direct_record_pending or self.scene_pending is not None or self.undo_pause is not None or self.stop_fade is not None or self.fade_completion is not None or self.pending_intro is not None,'loop_seconds':self.length,'engine_pid':self.engine.pid if self.engine else None,'kit':str(ROOT),'updated':time.time()}));tmp.replace(STATUS);last_status=now
  finally:
   self.finish_stop_fade()
   deadline=time.monotonic()+.5
   while self.fade_completion is not None and time.monotonic()<deadline:
    self.poll_stop_fade();self.receive();time.sleep(.01)
   self.save(final=True);time.sleep(.3)
   FLAG.unlink(missing_ok=True);SOCKET.unlink(missing_ok=True);STATUS.unlink(missing_ok=True)
   if self.engine is not None and self.engine.poll() is None:
    self.engine.terminate()
    try:self.engine.wait(timeout=3)
    except subprocess.TimeoutExpired:self.engine.kill();self.engine.wait()
   self.log.close();self.control.close();self.udp.close()

if __name__=='__main__':
 if CONFIG.get('instances',1)>1 and not INSTANCE:
  from looper_group import main
  main();raise SystemExit(0)
 RUNTIME.mkdir(mode=0o700,exist_ok=True);(ROOT/'state').mkdir(exist_ok=True);(ROOT/'log').mkdir(exist_ok=True)
 with open(RUNTIME/(APP+(f'-{INSTANCE}' if INSTANCE else '')+'.engine.lock'),'w') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:raise SystemExit(0)
  kit=Kit();signal.signal(signal.SIGTERM,lambda *_:setattr(kit,'running',False));signal.signal(signal.SIGINT,lambda *_:setattr(kit,'running',False));kit.run()
