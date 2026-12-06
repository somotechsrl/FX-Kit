"""Restart requests stay silent until the matching drum-clock notification."""
import importlib.util,json,sys,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'runtime'))

class RestartRequests(unittest.TestCase):
 def setUp(self):
  self.directory=tempfile.TemporaryDirectory();self.addCleanup(self.directory.cleanup)
  root=Path(self.directory.name);(root/'config').mkdir()
  (root/'config/kit.json').write_text('{}')
  resources=types.SimpleNamespace(application_root=lambda:root,application_id=lambda:'sonicmaster-kit')
  config=types.SimpleNamespace(SETTINGS=root/'settings',RUNTIME=root,STATUS=root/'status',LOOPER_SOCKET=root/'loop.sock',DRUMS_SOCKET=root/'drums.sock')
  osc=types.SimpleNamespace(encode=None,decode=None)
  spec=importlib.util.spec_from_file_location('restart_service_test',ROOT/'runtime/looper_service.py')
  module=importlib.util.module_from_spec(spec)
  with patch.dict(sys.modules,{'app_resources':resources,'drums_config':config,'osc':osc}):spec.loader.exec_module(module)
  self.kit=module.Kit.__new__(module.Kit)
  self.kit.url="osc.udp://127.0.0.1:1/"
  self.kit.stop_fade=None;self.kit.output_wet=.8
  self.kit.fade_completion=None;self.kit.after_fade_action=None
  self.kit.ready=True;self.kit.state=14;self.kit.length=2
  self.kit.pending_intro=None;self.kit.pending_restart=None;self.kit.save_at=None
  self.kit.quantized=lambda:True
  self.hits=[];self.messages=[]
  self.kit.hit=self.hits.append
  self.kit.notify_drums=lambda action,token:self.messages.append((action,token))
 def test_wait_loop_defaults_on_and_off_preserves_intro(self):
  self.kit.send=lambda *args:None
  self.kit.request_intro()
  self.assertEqual(self.messages[-1][0],'record-loop')
  self.kit.wait_loop=False
  self.kit.request_intro()
  self.assertEqual(self.messages[-1][0],'record-intro')

 def test_loop_mode_is_persisted_per_engine_and_cannot_change_while_waiting(self):
  root=Path(self.directory.name);(root/'state').mkdir()
  self.kit.direct_record_pending=False
  command=json.dumps(dict(action='loop-record-mode',enabled=False))
  self.kit.command(command)
  self.assertFalse(self.kit.wait_loop)
  options=self.kit.command.__func__.__globals__['OPTIONS']
  self.assertEqual(json.loads(options.read_text()),dict(wait_loop=False))
  self.kit.pending_intro='waiting'
  self.kit.command(json.dumps(dict(action='loop-record-mode',enabled=True)))
  self.assertFalse(self.kit.wait_loop)

 def test_master_stop_is_idempotent_and_never_uses_restart(self):
  sent=[];self.kit.send=lambda *args:sent.append(args)
  self.kit.action('master-hold');self.kit.action('master-hold')
  self.assertNotIn('trigger',self.hits)
  self.assertFalse(self.messages)
  self.assertEqual(self.kit.state,14)
 def test_pedal_toggle_shares_persisted_record_mode_without_transport(self):
  root=Path(self.directory.name);(root/'state').mkdir()
  options=self.kit.command.__func__.__globals__['OPTIONS']
  self.kit.command('loop-record-toggle')
  self.assertFalse(self.kit.wait_loop)
  self.assertEqual(json.loads(options.read_text()),dict(wait_loop=False))
  self.kit.command(json.dumps(dict(action='loop-record-mode',enabled=True)))
  self.assertTrue(self.kit.wait_loop)
  self.kit.pending_intro='waiting'
  self.kit.command('loop-record-toggle')
  self.assertTrue(self.kit.wait_loop)
  self.kit.pending_intro=None;self.kit.direct_record_pending=True
  self.kit.command('loop-record-toggle')
  self.assertTrue(self.kit.wait_loop)
  self.assertEqual(self.hits,[]);self.assertEqual(self.messages,[])
  self.assertEqual(self.kit.state,14)
 def test_master_stop_uses_shared_fade_and_preserves_original_deadline(self):
  import time
  self.kit.send=lambda *args:None;self.kit.state=5
  started=time.monotonic()
  command=json.dumps(dict(action='master-stop',seconds=.3,started=started))
  self.kit.command(command)
  self.assertEqual(self.hits,['overdub'])
  self.assertEqual(self.kit.state,4)
  self.assertEqual(self.kit.stop_fade.seconds,.3)
  self.assertEqual(self.kit.stop_fade.started,started)
  fade=self.kit.stop_fade
  self.kit.command(command);self.assertIs(self.kit.stop_fade,fade)
  self.kit.finish_stop_fade();self.assertEqual(self.kit.state,14)
  self.assertEqual(self.hits,['overdub','pause_on'])
  self.kit.fade_completion=None
  self.kit.command(command);self.assertNotIn('trigger',self.hits)

 def test_master_stop_fades_even_if_cached_state_says_paused(self):
  self.kit.send=lambda *args:None;self.kit.state=14
  self.kit.command(json.dumps(dict(action='master-stop',seconds=.3)))
  self.assertIsNotNone(self.kit.stop_fade)
  self.assertNotIn('trigger',self.hits)
  self.kit.finish_stop_fade()
  self.assertEqual(self.hits,['pause_on'])
  self.assertEqual(self.kit.state,14)

 def test_subscriptions_use_fresh_callback_and_ignore_previous_scene_updates(self):
  from types import SimpleNamespace
  sent=[];self.kit.raw_send=lambda *args:sent.append(args)
  self.kit.subscribe_loop();previous=self.kit.update_path
  self.kit.subscribe_loop()
  self.assertNotEqual(self.kit.update_path,previous)
  self.assertIn(('/sl/0/unregister_auto_update','state',self.kit.url,previous),sent)
  self.kit.udp=SimpleNamespace(recv=lambda _:b'ignored');self.kit.track_dub=lambda:None
  self.kit.state=4
  with patch.dict(self.kit.receive.__func__.__globals__,decode=lambda _: (previous,[0,'state',14])):
   self.kit.receive()
  self.assertEqual(self.kit.state,4)
  with patch.dict(self.kit.receive.__func__.__globals__,decode=lambda _: (self.kit.update_path,[0,'state',14])):
   self.kit.receive()
  self.assertEqual(self.kit.state,14)

 def test_master_pause_resumes_position_and_preserves_already_paused_peer(self):
  self.kit.send=lambda *args:None
  self.kit.state=4
  self.kit.action('master-pause');self.kit.action('master-resume')
  self.assertEqual(self.hits,['pause_on','pause_off'])
  self.assertEqual(self.kit.state,4)
  self.hits.clear();self.kit.state=14
  self.kit.action('master-pause');self.kit.action('master-resume')
  self.assertNotIn('pause_off',self.hits)
  self.assertNotIn('trigger',self.hits)
  self.assertEqual(self.kit.state,14)

 def test_fade_closes_recording_then_stops_and_restores_volume(self):
  self.kit.state=2;self.kit.quantized=lambda:False
  sent=[];self.kit.send=lambda *args:sent.append(args)
  self.kit.action('stop')
  self.assertEqual(self.hits,['record'])
  self.assertEqual(self.messages,[])
  fade=self.kit.stop_fade
  self.assertIsNotNone(fade)
  with patch('stop_fade.time.monotonic',return_value=fade.started+fade.seconds/2):
   self.kit.poll_stop_fade()
  self.assertEqual(sent[-1],('/set','wet',.4))
  self.kit.action('stop')
  self.assertIs(self.kit.stop_fade,fade)
  with patch('stop_fade.time.monotonic',return_value=fade.started+fade.seconds):
   self.kit.poll_stop_fade()
  self.assertEqual(self.hits,['record','pause_on'])
  self.assertNotIn(('/set','wet',.8),sent)
  pending=self.kit.fade_completion
  self.kit.receive_fade_state(pending['path'],[0,'state',4])
  self.assertNotIn(('/set','wet',.8),sent)
  self.kit.receive_fade_state('/fade-state/stale',[0,'state',14])
  self.assertNotIn(('/set','wet',.8),sent)
  self.kit.receive_fade_state(pending['path'],[0,'state',14])
  self.assertIn(('/set','wet',.8),sent)
  self.assertEqual(self.kit.state,14);self.assertIsNone(self.kit.stop_fade)
  self.kit.action('stop');self.assertEqual(self.hits[-1],'trigger')
 def test_zero_duration_stops_immediately(self):
  (Path(self.directory.name)/'settings').write_text('{"stop_fade_seconds":0}')
  self.kit.state=5;self.kit.send=lambda *args:None
  self.kit.action('stop')
  self.assertEqual(self.hits,['overdub','pause_on'])
  self.assertIsNone(self.kit.stop_fade)
  self.assertEqual(self.messages,[])
 def test_stop_with_empty_loop_still_fades_drums(self):
  self.kit.state=0;self.kit.length=0
  self.kit.action('stop')
  self.assertEqual(self.messages,[])
  self.assertEqual(self.hits,[])
 def test_clear_fades_before_erasing_playing_recording_and_dub(self):
  for state,ending in ((4,[]),(2,['record']),(5,['overdub'])):
   with self.subTest(state=state):
    self.kit.state=state;self.kit.length=2
    self.hits.clear();self.kit.send=lambda *args:None
    self.kit.action('clear')
    self.assertEqual(self.hits,ending)
    fade=self.kit.stop_fade
    self.assertIsNotNone(fade)
    self.kit.action('clear')
    self.assertIs(self.kit.stop_fade,fade)
    self.assertNotIn('undo_all',self.hits)
    with patch('stop_fade.time.monotonic',return_value=fade.started+fade.seconds):
     self.kit.poll_stop_fade()
    self.assertEqual(self.hits[-1],'undo_all')
    self.assertEqual(self.kit.state,0);self.assertEqual(self.kit.length,0)
    self.kit.receive_fade_state(self.kit.fade_completion['path'],[0,'state',0])
 def test_clear_during_stop_keeps_original_envelope(self):
  self.kit.state=4;self.kit.send=lambda *args:None
  self.kit.action('stop');fade=self.kit.stop_fade
  self.kit.action('clear')
  self.assertIs(self.kit.stop_fade,fade)
  self.assertEqual(self.hits,[])
  self.kit.finish_stop_fade()
  self.assertEqual(self.hits[-1],'undo_all');self.assertEqual(self.kit.state,0)
 def test_clear_zero_duration_and_paused_loop_are_immediate(self):
  (Path(self.directory.name)/'settings').write_text('{"stop_fade_seconds":0}')
  self.kit.send=lambda *args:None
  for state in (0,4,14):
   self.kit.state=state;self.kit.length=2
   self.kit.action('clear')
   self.assertIsNone(self.kit.stop_fade)
   self.assertEqual(self.hits[-1],'undo_all');self.assertEqual(self.kit.state,0)
   if self.kit.fade_completion:
    self.kit.receive_fade_state(self.kit.fade_completion['path'],[0,'state',0])
 def test_clear_waits_for_empty_state_and_rejects_old_pause_confirmation(self):
  sent=[];self.kit.send=lambda *args:sent.append(args)
  self.kit.state=4;self.kit.action('stop');self.kit.finish_stop_fade()
  pause_path=self.kit.fade_completion['path']
  self.kit.action('clear');clear_path=self.kit.fade_completion['path']
  self.kit.receive_fade_state(pause_path,[0,'state',14])
  self.kit.receive_fade_state(clear_path,[0,'state',14])
  self.assertNotIn(('/set','wet',.8),sent)
  self.kit.receive_fade_state(clear_path,[0,'state',0])
  self.assertIn(('/set','wet',.8),sent)
  self.assertEqual(self.kit.state,0)
 def test_restart_waits_until_pause_is_confirmed(self):
  self.kit.send=lambda *args:None
  self.kit.state=4;self.kit.quantized=lambda:False
  self.kit.action('stop');self.kit.finish_stop_fade()
  path=self.kit.fade_completion['path']
  self.kit.action('stop')
  self.assertNotIn('trigger',self.hits)
  self.kit.receive_fade_state(path,[0,'state',14])
  self.assertEqual(self.hits[-1],'trigger')
 def test_only_matching_boundary_can_restart(self):
  self.kit.action('pause')
  action,token=self.messages[-1]
  self.assertEqual(action,'restart-at-bar');self.assertEqual(self.hits,[])
  self.kit.command(json.dumps({'action':'restart-ready','token':'stale'}))
  self.assertEqual(self.hits,[])
  command=json.dumps({'action':'restart-ready','token':token})
  self.kit.command(command);self.kit.command(command)
  self.assertEqual(self.hits,['trigger'])
 def test_rec_play_existing_audio_waits_for_matching_sync_boundary(self):
  for state in (4,14,5):
   with self.subTest(state=state):
    self.kit.state=state;self.hits.clear();self.messages.clear()
    self.kit.action('record_play')
    self.assertIsNone(self.kit.pending_intro)
    self.assertEqual(self.hits,[])
    action,token=self.messages[-1]
    self.assertEqual(action,'restart-at-cycle')
    self.kit.command(json.dumps(dict(action='restart-ready',token='stale')))
    self.assertEqual(self.hits,[])
    self.kit.command(json.dumps(dict(action='restart-ready',token=token)))
    self.assertEqual(self.hits,(['overdub'] if state==5 else [])+['trigger'])
    self.assertEqual(self.kit.state,4);self.assertEqual(self.kit.length,2)
 def test_rec_play_existing_audio_restarts_immediately_without_sync(self):
  self.kit.quantized=lambda:False
  for state in (4,14,5):
   with self.subTest(state=state):
    self.kit.state=state;self.hits.clear()
    self.kit.action('record_play')
    self.assertEqual(self.hits,(['overdub'] if state==5 else [])+['trigger'])
    self.assertEqual(self.messages,[])
    self.assertEqual(self.kit.length,2);self.assertEqual(self.kit.state,4)
 def test_rec_play_empty_loop_records_and_second_press_closes_take(self):
  self.kit.quantized=lambda:False;self.kit.state=0;self.kit.length=0
  self.kit.action('record_play')
  self.assertEqual(self.hits,['record']);self.assertEqual(self.kit.state,2)
  self.kit.length=2;self.kit.action('record_play')
  self.assertEqual(self.hits,['record','record']);self.assertEqual(self.kit.state,4)
 def test_rec_play_empty_loop_requests_sync_recording(self):
  self.kit.state=0;self.kit.length=0;self.kit.send=lambda *args:None
  self.kit.action('record_play')
  self.assertEqual(self.messages[-1][0],'record-loop')
  self.assertIsNotNone(self.kit.pending_intro);self.assertEqual(self.hits,[])
 def test_second_stop_cancels_queued_restart(self):
  self.kit.action('pause');token=self.messages[-1][1]
  self.kit.action('pause')
  self.kit.command(json.dumps({'action':'restart-ready','token':token}))
  self.assertEqual(self.hits,[]);self.assertIsNone(self.kit.pending_restart)
 def test_clear_cancels_queued_restart(self):
  self.kit.action('pause');token=self.messages[-1][1]
  self.kit.action('clear');self.hits.clear()
  self.kit.command(json.dumps({'action':'restart-ready','token':token}))
  self.assertEqual(self.hits,[]);self.assertEqual(self.kit.state,0)
 def test_quantization_off_restarts_immediately_with_one_command(self):
  self.kit.quantized=lambda:False;self.kit.action('pause')
  self.assertEqual(self.hits,['trigger']);self.assertEqual(self.messages,[])
if __name__=='__main__':unittest.main()
