"""Selection isolation, MIDI releases and parallel audio routing."""
import json,sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from multi_loop import Selection,instance,pedal_action,PedalGestures,LooperPedals,mirrored_routes

class MultiLoop(unittest.TestCase):
    def test_input_gestures_use_shared_bindings_and_preserve_d_navigation(self):
        import json
        config=json.loads((Path(__file__).resolve().parents[1]/'apps/tlzoom-kit/config/kit.json').read_text())
        selection=Selection(config['instances'],config['chocolate_contexts'],config['chocolate_bindings'],config['chocolate_hold_bindings'])
        selection.dispatch('select:routing')
        for cc,long_press,expected in ((80,False,'routing:input-next'),(80,True,'routing:input-previous'),(81,False,'routing:input-toggle'),(81,True,'routing:input-toggle')):
            pedal=PedalGestures()
            self.assertIsNone(pedal.feed(bytes((0xb0,cc,127)),1,hold_actions=selection.long_actions()))
            action=pedal.feed(bytes((0xb0,cc,0)),2 if long_press else 1.1)
            self.assertEqual(selection.dispatch(action),[('routing',expected)])
        self.assertEqual(selection.dispatch('pause'),[])
        self.assertEqual(selection.dispatch('next'),[])
        self.assertEqual(selection.selected,'drums')
        selection.dispatch('select:routing')
        selection.dispatch('previous');self.assertEqual(selection.selected,config['instances'])

    def test_selection_cycles_without_transport(self):
        s=Selection(3)
        for expected in (2,3,0,1,2):
            self.assertEqual(s.dispatch('next'),[]);self.assertEqual(s.selected,expected)
        self.assertEqual(s.dispatch('record_play'),[(2,'record_play')])
        self.assertEqual(s.dispatch('pause'),[(2,'pause')])
        self.assertEqual(s.dispatch('clear'),[(2,'clear')])
    def test_master_selection_and_global_transport(self):
        s=Selection(4);s.dispatch('select:0')
        for pedal,action in (('record_play','start'),('overdub','pause'),('pause','stop')):
            self.assertEqual(s.dispatch(pedal),[(0,'master:'+action)])
        for action in ('undo','clear'):
            self.assertEqual(s.dispatch(action),[])
        for action in ('master-hold','master-pause','master-resume'):
            self.assertEqual(s.dispatch(action),[(i,action) for i in range(1,5)])
        s.dispatch('next');self.assertEqual(s.selected,1)
        self.assertEqual(s.dispatch('pause'),[(1,'pause')])


    def test_context_cycle_and_unassigned_actions_are_isolated(self):
        s=Selection(4,('drums','routing','editor'))
        for expected in (2,3,4,'drums',0,'editor',1):
            s.dispatch('next');self.assertEqual(s.selected,expected)
        for context in ('drums','routing','editor'):
            s.dispatch('select:'+context);self.assertEqual(s.selected,context)
            for action in ('record','record_play','overdub','undo','pause','clear','save','{"action":"loop-volume","db":-6}'):
                self.assertEqual(s.dispatch(action),[],(context,action))
        s.dispatch('select:unknown');self.assertEqual(s.selected,'editor')
        reply='{"action":"intro-ready","token":"request"}'
        self.assertEqual(s.dispatch(reply),[(i,reply) for i in range(1,5)])

    def test_drum_binding_only_controls_its_own_transport(self):
        s=Selection(4,('drums','editor'),{'drums':{'record_play':'drums:start','overdub':'drums:stop','pause':'drums:pause'}})
        s.dispatch('select:drums')
        for pedal,action in (('record_play','start'),('overdub','stop'),('pause','pause')):
            self.assertEqual(s.dispatch(pedal),[(0,'drums:'+action)])
        for action in ('clear','undo'):
            self.assertEqual(s.dispatch(action),[])
        s.dispatch('select:editor');self.assertEqual(s.dispatch('pause'),[])
        s.dispatch('select:0');self.assertEqual(s.dispatch('pause'),[(0,'master:stop')])

    def test_clock_reply_reaches_requesting_engine_even_after_selection(self):
        s=Selection(3);s.dispatch('next')
        reply='{"action":"intro-ready","token":"unique-request"}'
        self.assertEqual(s.dispatch(reply),[(i,reply) for i in (1,2,3)])
    def test_midi_ignores_release_and_other_messages(self):
        for cc,action in zip(range(80,84),('record_play','overdub','pause','next')):
            self.assertEqual(pedal_action(bytes([0xb0,cc,127])),action)
            self.assertIsNone(pedal_action(bytes([0xb0,cc,0])))
        self.assertIsNone(pedal_action(bytes([0x90,81,127])))
    def test_four_pedals_short_hold_release_and_repeat(self):
        p=PedalGestures()
        self.assertIsNone(p.feed(bytes([0xb0,82,127]),1))
        self.assertEqual(p.feed(bytes([0xb0,82,0]),1.2),'pause')
        self.assertIsNone(p.feed(bytes([0xb0,82,127]),2))
        self.assertIsNone(p.feed(bytes([0xb0,82,127]),2.5))
        self.assertEqual(p.poll(2.81),'clear')
        self.assertIsNone(p.poll(3));self.assertIsNone(p.feed(bytes([0xb0,82,0]),3))
        self.assertIsNone(p.feed(bytes([0xb0,82,127]),4))
        self.assertEqual(p.feed(bytes([0xb0,82,0]),5),'clear')
        self.assertIsNone(p.feed(bytes([0xb0,83,127]),6))
        self.assertEqual(p.feed(bytes([0xb0,83,0]),6.1),'next')
        s=Selection()
        for expected in (2,3,4,0,1):s.dispatch('next');self.assertEqual(s.selected,expected)
        command='{"action":"loop-volume","db":-6}'
        self.assertEqual(s.dispatch(command),[(1,command)])
        self.assertEqual(s.dispatch('overdub'),[(1,'overdub')])

    def test_d_long_navigates_backwards_once_in_every_context(self):
        selection=Selection(4,('drums','routing','editor'))
        order=('drums',0,'editor',1,2,3,4)
        for index,context in enumerate(order):
            selection.selected=context;pedal=PedalGestures()
            self.assertIsNone(pedal.feed(bytes((0xb0,83,127)),1,hold_actions=selection.long_actions()))
            self.assertIsNone(pedal.feed(bytes((0xb0,83,127)),1.5,hold_actions=selection.long_actions()))
            action=pedal.poll(1.81);self.assertEqual(action,'previous')
            self.assertEqual(selection.dispatch(action),[])
            self.assertEqual(selection.selected,order[index-1])
            self.assertIsNone(pedal.poll(2))
            self.assertIsNone(pedal.feed(bytes((0xb0,83,0)),2))
        pedal=PedalGestures();pedal.feed(bytes((0xb0,83,127)),1,hold=False)
        self.assertEqual(pedal.feed(bytes((0xb0,83,0)),2,hold=False),'previous')
    def test_polled_d_hold_is_global_and_never_sent_to_a_looper(self):
        from types import SimpleNamespace
        global_actions=[];local_actions=[]
        reader=LooperPedals(Selection(),global_actions.append,lambda *args:local_actions.append(args),'test')
        reader.scan=float('inf');reader.seq=SimpleNamespace(pending=lambda:[])
        reader.gestures.feed(bytes((0xb0,83,127)),0)
        with patch('multi_loop.time.monotonic',return_value=1):reader.poll()
        self.assertEqual(global_actions,['previous']);self.assertEqual(local_actions,[])

    def test_loop_a_hold_uses_record_mode_instead_of_legacy_record_binding(self):
        selection=Selection(2,hold_bindings={2:{'record_play':'record_in_place'}})
        selection.selected=2
        pedal=PedalGestures()
        holds=selection.long_actions()
        action=pedal.feed(bytes((0xb0,80,127)),1,hold_actions=holds)
        self.assertIsNone(action)
        self.assertEqual(selection.dispatch(pedal.poll(2)),[(2,'loop-record-toggle')])
        self.assertIsNone(pedal.feed(bytes((0xb0,80,0)),2.1,hold_actions=holds))

    def test_loop_a_hold_toggles_record_mode_without_toggling_post_fx(self):
        selection=Selection(4,post_fx=True);selection.selected=3
        gestures=PedalGestures()
        press=bytes((0xb0,80,127));release=bytes((0xb0,80,0))
        self.assertIsNone(gestures.feed(press,1,hold_actions=selection.long_actions()))
        self.assertEqual(selection.dispatch(gestures.poll(2)),[(3,'loop-record-toggle')])
        self.assertIsNone(gestures.feed(release,2.1))
        self.assertIsNone(gestures.feed(press,3,hold_actions=selection.long_actions()))
        self.assertEqual(selection.dispatch(gestures.feed(release,3.1)),[(3,'record_play')])

    def test_drums_a_hold_toggles_post_fx_without_starting_transport(self):
        config=json.loads((Path(__file__).resolve().parents[1]/'apps/tlzoom-kit/config/kit.json').read_text())
        selection=Selection(config['instances'],config['chocolate_contexts'],config['chocolate_bindings'],
                            config['chocolate_hold_bindings'],post_fx=config['looper_post_fx'])
        selection.selected='drums'
        gestures=PedalGestures()
        press=bytes((0xb0,80,127));release=bytes((0xb0,80,0))
        self.assertIsNone(gestures.feed(press,1,hold_actions=selection.long_actions()))
        self.assertEqual(selection.dispatch(gestures.poll(2)),[('post-fx-drums','post-fx-toggle')])
        self.assertIsNone(gestures.feed(release,2.1))
        self.assertIsNone(gestures.feed(press,3,hold_actions=selection.long_actions()))
        self.assertEqual(selection.dispatch(gestures.feed(release,3.1)),[(0,'drums:start')])

    def test_b_short_and_hold_do_not_send_both_dub_and_undo(self):
        p=PedalGestures()
        self.assertIsNone(p.feed(bytes([0xb0,81,127]),1))
        self.assertEqual(p.feed(bytes([0xb0,81,0]),1.1),'overdub')
        self.assertIsNone(p.feed(bytes([0xb0,81,127]),2))
        self.assertEqual(p.poll(2.81),'undo')
        self.assertIsNone(p.poll(3));self.assertIsNone(p.feed(bytes([0xb0,81,0]),3))
        self.assertIsNone(p.feed(bytes([0xb0,81,127]),4))
        self.assertEqual(p.feed(bytes([0xb0,81,0]),5),'undo')
        self.assertEqual(Selection(2).dispatch('undo'),[(1,'undo')])

    def test_transport_contexts_keep_short_action_when_held(self):
        for cc,action in ((81,'overdub'),(82,'pause')):
            p=PedalGestures()
            self.assertIsNone(p.feed(bytes([0xb0,cc,127]),1,hold=False))
            self.assertIsNone(p.poll(2))
            self.assertEqual(p.feed(bytes([0xb0,cc,0]),3),action)
            # The press keeps its gesture mode across a context change.
            self.assertIsNone(p.feed(bytes([0xb0,cc,127]),4,hold=True))
            self.assertEqual(p.feed(bytes([0xb0,cc,0]),5,hold=False),p.hold_action(cc))

    def test_editor_gestures_are_parameterized_and_isolated(self):
        import json
        config=json.loads((Path(__file__).resolve().parents[1]/'apps/tlzoom-kit/config/kit.json').read_text())
        s=Selection(config['instances'],config['chocolate_contexts'],config['chocolate_bindings'],config['chocolate_hold_bindings'])
        s.dispatch('select:editor');p=PedalGestures()
        self.assertIsNone(p.feed(bytes((0xb0,80,127)),1,hold_actions=s.long_actions()))
        self.assertEqual(p.feed(bytes((0xb0,80,0)),1.1,hold_actions=s.long_actions()),'record_play')
        self.assertEqual(s.dispatch('record_play'),[('editor','editor:patch-next')])
        self.assertIsNone(p.feed(bytes((0xb0,80,127)),2,hold_actions=s.long_actions()))
        self.assertEqual(p.poll(2.9),'patch_previous')
        self.assertIsNone(p.feed(bytes((0xb0,80,0)),3,hold_actions=s.long_actions()))
        self.assertEqual(s.dispatch('patch_previous'),[('editor','editor:patch-previous')])
        for cc,action in ((81,'overdub'),(82,'pause')):
            self.assertIsNone(p.feed(bytes((0xb0,cc,127)),4,hold_actions=s.long_actions()))
            self.assertEqual(p.feed(bytes((0xb0,cc,0)),4.1,hold_actions=s.long_actions()),action)
        self.assertEqual(s.dispatch('overdub'),[('editor','editor:effect-next')])
        self.assertIsNone(p.feed(bytes((0xb0,81,127)),5,hold_actions=s.long_actions()))
        self.assertEqual(p.poll(5.9),'effect_previous')
        self.assertIsNone(p.feed(bytes((0xb0,81,0)),6,hold_actions=s.long_actions()))
        self.assertEqual(s.dispatch('effect_previous'),[('editor','editor:effect-previous')])
        self.assertEqual(s.dispatch('pause'),[('editor','editor:toggle')])
        s.dispatch('select:1');self.assertEqual(s.dispatch('patch_previous'),[])
        self.assertEqual(s.long_actions(),{80:'loop-record-toggle',81:'undo',82:'clear'})
        text=json.dumps(dict(action='master-stop',seconds=2,started=100))
        self.assertEqual(s.dispatch(text),[(i,text) for i in range(1,config['instances']+1)])

    def test_master_tracks_longest_loop_even_with_a_shorter_drum_cycle(self):
        from multi_loop import master_state
        loops=[dict(ready=True,state=4,loop_seconds=length,loop_pos=position)
               for length,position in ((4.,1.),(12.,5.),(8.,3.))]
        drums=dict(state=4,loop_seconds=2.,loop_pos=.5)
        state=master_state(loops,drums)
        self.assertEqual((state['loop_seconds'],state['loop_pos']),(12.,5.))
        loops[1]['state']=14
        self.assertEqual(master_state(loops,drums)['loop_pos'],5.)
        loops[1]['loop_seconds']=0
        self.assertEqual(master_state(loops,drums)['loop_seconds'],8.)
        for loop in loops:loop['loop_seconds']=0
        self.assertEqual(master_state(loops,drums)['loop_seconds'],2.)
        self.assertFalse(master_state([])['ready'])

    def test_dual_primary_routes_are_mirrored_without_feedback(self):
        config=dict(instances=2,jack_client='Original',osc_port=19951,primary_client=True,instance_prefix='kit')
        specs=[instance(config,i) for i in (1,2)]
        self.assertEqual([s['config']['jack_client'] for s in specs],['Original','Original_2'])
        self.assertEqual([s['config']['monitor_dry'] for s in specs],[1.,0.])
        graph={}
        for channel in (1,2):
            source=f'editor:out_{channel}';dest=f'ardour:FX-Kit/audio_in {channel}'
            graph[source]={'output':True,'connections':[]};graph[dest]={'output':False,'connections':[]}
            graph[f'Original:common_in_{channel}']={'output':False,'connections':[source,f'Original_2:common_out_{channel}']}
            graph[f'Original:common_out_{channel}']={'output':True,'connections':[dest]}
            graph[f'Original_2:common_in_{channel}']={'output':False,'connections':[]}
            graph[f'Original_2:common_out_{channel}']={'output':True,'connections':[]}
        connect,disconnect=mirrored_routes(graph,config)
        self.assertEqual(len(connect),4);self.assertFalse(disconnect)
        self.assertNotIn(('Original_2:common_out_1','Original_2:common_in_1'),connect)
        graph['Original_2:common_in_1']['connections']=['editor:out_1']
        graph['Original:common_in_1']['connections']=[]
        self.assertIn(('editor:out_1','Original_2:common_in_1'),mirrored_routes(graph,config)[1])

    def test_parallel_routes_exclude_feedback_and_keep_dry_source(self):
        from triple_looper import route_plan
        config={'instances':3,'jack_client':'TripleLooper','osc_port':20010,'ardour_track':'FX-Kit'}
        graph={
          'capture:left':{'output':True,'physical':True,'connections':[]},
          'capture:right':{'output':True,'physical':True,'connections':[]},
          'ardour:Input/audio_in 1':{'output':False,'connections':['capture:left']},
          'ardour:Input/audio_in 2':{'output':False,'connections':['capture:right']},
          'ardour:FX-Kit/audio_in 1':{'output':False,'connections':[]},
          'ardour:FX-Kit/audio_in 2':{'output':False,'connections':[]},
          'TripleLooper_Drums:out_1':{'output':True,'connections':[]}}
        for i in (1,2,3):
            for c in (1,2):
                graph[f'TripleLooper_{i}:common_in_{c}']={'output':False,'connections':[]}
                graph[f'TripleLooper_{i}:common_out_{c}']={'output':True,'connections':[]}
        from audio_fixtures import add_output_stage
        add_output_stage(graph)
        with patch('device_settings.load',return_value={'direct_input':['capture:left','capture:right']}):
            connect,disconnect=route_plan(graph,config,drums_client='TripleLooper_Drums')
        self.assertEqual(len(connect),13)
        self.assertFalse(disconnect)
        self.assertNotIn(('TripleLooper_1:common_out_1','TripleLooper_2:common_in_1'),connect)
        self.assertIn(('capture:left','TripleLooper_3:common_in_1'),connect)
        self.assertIn(('TripleLooper_Drums:out_1','FXKit_Output:input_1'),connect)

    def test_instance_owns_its_engine_and_only_one_dry_monitor(self):
        c={'instances':3,'jack_client':'TripleLooper','osc_port':20010}
        specs=[instance(c,i) for i in (1,2,3)]
        self.assertEqual(len({s['socket'] for s in specs}),3)
        self.assertEqual(len({s['status'] for s in specs}),3)
        self.assertEqual([s['config']['osc_port'] for s in specs],[20010,20011,20012])
        self.assertEqual(sum(s['config']['monitor_dry'] for s in specs),1)

if __name__=='__main__':unittest.main()
