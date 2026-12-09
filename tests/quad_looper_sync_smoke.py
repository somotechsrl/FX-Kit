"""Four real isolated engines and an audio-clock drum pipeline; no device ports."""
import json,os,sys,tempfile,time,subprocess,socket,wave
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
DUAL='--dual' in sys.argv
APP='tonelib-kit' if DUAL else 'triple-looper-kit'
with tempfile.TemporaryDirectory(prefix='quad-sync-') as directory:
    root=Path(directory)
    for name in ('config','run','bin'):(root/name).mkdir(mode=0o700)
    config=json.loads((ROOT/'apps'/APP/'config/kit.json').read_text())
    config.update(instances=3 if '--three' in sys.argv else 4,loop_seconds=12,osc_port=30000+os.getpid()%10000,jack_client=f'QuadSync_{os.getpid()}')
    (root/'config/kit.json').write_text(json.dumps(config))
    (root/'bin/jack_control').write_text('#!/bin/sh\nexit 0\n');(root/'bin/jack_control').chmod(0o755)
    os.environ.update(FX_KIT_APP=APP,FX_KIT_ROOT=str(root),XDG_RUNTIME_DIR=str(root/'run'),XDG_CONFIG_HOME=str(root/'settings'),JACK_DEFAULT_SERVER=f'quad-sync-{os.getpid()}',PATH=str(root/'bin')+':'+os.environ['PATH'],PYTHONPATH=str(ROOT/'runtime'))
    log=(root/'jack.log').open('w')
    jack=subprocess.Popen(['jackd','--no-realtime','-n',os.environ['JACK_DEFAULT_SERVER'],'-d','dummy','-r','48000','-p','256'],stdout=log,stderr=log)
    window=None;route_probe=None;output_probe=None;output_stage=None
    udp=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);udp.bind(('127.0.0.1',0));udp.settimeout(.3)
    from osc import encode,decode
    url=f'osc.udp://127.0.0.1:{udp.getsockname()[1]}/'
    def send(i,path,*args):udp.sendto(encode(path,*args),('127.0.0.1',config['osc_port']+i-1))
    def value(i,key):
        reply=f'/probe/{i}/{key}';send(i,'/sl/0/get',key,url,reply)
        while True:
            path,args=decode(udp.recv(65536))
            if path==reply:return args[2]
    try:
        time.sleep(1)
        import gi
        gi.require_version('Gtk','3.0');gi.require_version('Gst','1.0')
        from gi.repository import Gtk
        import numpy as np
        import synthetic_drums
        def render(selection):
            frames=round(44100*60/selection['tempo']*4)
            return np.zeros((frames*selection['bars'],2),dtype='<f4'),np.zeros((frames*selection['intro'],2),dtype='<f4')
        synthetic_drums.render=render
        if DUAL:
            from drums_config import STATUS,LOOPER_SOCKET
            from drums_bar import DrumsBar
            from looper_panel import LooperBank
            from gi.repository import GLib
            class DualWindow:
                def __init__(self):
                    self.worker=subprocess.Popen([sys.executable,str(ROOT/'runtime/looper_service.py')],stdout=log,stderr=log)
                    self.control=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
                    self.window=Gtk.Window();self.drums=DrumsBar(responsive=True)
                    self.bank=LooperBank(2,self.command_for)
                    self.compact_panels=self.bank.widgets
                    body=Gtk.Box(orientation=Gtk.Orientation.VERTICAL);body.pack_start(self.drums,False,False,0);body.pack_start(self.bank,False,False,0)
                    self.window.add(body);self.window.show_all();self.window.connect('destroy',self.close)
                    self.timer=GLib.timeout_add(50,self.tick)
                @property
                def ready(self):
                    try:return json.loads(STATUS.read_text()).get('ready')
                    except (OSError,ValueError):return False
                def command_for(self,number,action):
                    for text in (f'select:{number}',action):self.control.sendto(text.encode(),str(LOOPER_SOCKET))
                def tick(self):
                    try:status=json.loads(STATUS.read_text())
                    except (OSError,ValueError):status={}
                    self.bank.update(status.get('loops',[]),status.get('selected',1));self.drums.update_progress();return True
                def close(self,*_):
                    GLib.source_remove(self.timer);self.drums.close();self.worker.terminate();self.worker.wait(timeout=10);self.control.close()
            window=DualWindow()
        else:
            from triple_looper import Window
            Window.midi=lambda self:None
            window=Window()
        def pump(seconds=.05):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                for _ in range(20):
                    if Gtk.events_pending():Gtk.main_iteration_do(False)
                time.sleep(.002)
        def wait(fn,seconds=10):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                pump()
                try:
                    result=fn()
                    if result:return result
                except socket.timeout:pass
            raise AssertionError(('timeout',window.drums.status.get_text(),[p.info.get_text() for p in window.compact_panels]))
        import ctypes as C
        from jack_graph import JackGraph
        output_probe=JackGraph('ardour')
        output_lib=output_probe.lib
        output_lib.jack_port_register.argtypes=[C.c_void_p,C.c_char_p,C.c_char_p,C.c_ulong,C.c_ulong];output_lib.jack_port_register.restype=C.c_void_p
        output_callback=C.CFUNCTYPE(C.c_int,C.c_uint,C.c_void_p)
        output_probe.callback=output_callback(lambda frames,arg:0)
        output_lib.jack_set_process_callback.argtypes=[C.c_void_p,output_callback,C.c_void_p]
        output_lib.jack_activate.argtypes=[C.c_void_p]
        for channel in (1,2):
            assert output_lib.jack_port_register(output_probe.client,f'{config["ardour_track"]}/audio_in {channel}'.encode(),b'32 bit float mono audio',1,0)
        assert output_lib.jack_set_process_callback(output_probe.client,output_probe.callback,None)==0
        assert output_lib.jack_activate(output_probe.client)==0
        wait(lambda:window.ready)
        if DUAL:
            import ctypes as C
            from jack_graph import JackGraph
            from multi_loop import instance
            route_probe=JackGraph('DualRouteProbe')
            lib=route_probe.lib
            lib.jack_port_register.argtypes=[C.c_void_p,C.c_char_p,C.c_char_p,C.c_ulong,C.c_ulong];lib.jack_port_register.restype=C.c_void_p
            lib.jack_activate.argtypes=[C.c_void_p]
            for channel in (1,2):
                for kind,flag in (('source',2),('return',1)):
                    assert lib.jack_port_register(route_probe.client,f'{kind}_{channel}'.encode(),b'32 bit float mono audio',flag,0)
            callback=C.CFUNCTYPE(C.c_int,C.c_uint,C.c_void_p)
            route_probe.process=callback(lambda frames,arg:0)
            lib.jack_set_process_callback.argtypes=[C.c_void_p,callback,C.c_void_p]
            assert lib.jack_set_process_callback(route_probe.client,route_probe.process,None)==0
            assert lib.jack_activate(route_probe.client)==0
            clients=[instance(config,i)['config']['jack_client'] for i in (1,2)]
            for channel in (1,2):
                lib.jack_connect(route_probe.client,f'DualRouteProbe:source_{channel}'.encode(),f'{clients[0]}:common_in_{channel}'.encode())
                lib.jack_connect(route_probe.client,f'{clients[0]}:common_out_{channel}'.encode(),f'DualRouteProbe:return_{channel}'.encode())
            wait(lambda:all(f'DualRouteProbe:source_{c}' in route_probe.read()[f'{clients[1]}:common_in_{c}']['connections'] for c in (1,2)))
            wait(lambda:all(f'DualRouteProbe:return_{c}' in route_probe.read()[f'{clients[1]}:common_out_{c}']['connections'] for c in (1,2)))
            for channel in (1,2):lib.jack_disconnect(route_probe.client,f'DualRouteProbe:source_{channel}'.encode(),f'{clients[0]}:common_in_{channel}'.encode())
            wait(lambda:all(not route_probe.read()[f'{clients[1]}:common_in_{c}']['connections'] for c in (1,2)))
            route_probe.close();route_probe=None
            print('DUAL PASS: live stereo input/output mirroring and removal',flush=True)
        drums=window.drums
        drums.quantize.set_active(False)
        drums.controls['tempo'].set_value(240)
        drums.controls['bars'].set_value(4)
        drums.controls['intro'].set_active_id('1')
        drums.fade_duration.set_value(0)
        for i,seconds in (((1,2),) if DUAL else ((1,2),(3,4)) if '--three' in sys.argv else ((1,2),(3,4),(4,3))):
            if '--rec-play' in sys.argv and i==1:seconds=4
            if '--record-in-place' in sys.argv or '--wait-loop' in sys.argv:seconds=seconds*3//2
            audio=root/f'loop-{i}.wav'
            with wave.open(str(audio),'wb') as stream:
                stream.setnchannels(2);stream.setsampwidth(2);stream.setframerate(48000);stream.writeframes(bytes(seconds*48000*4))
            send(i,'/sl/0/load_loop',str(audio),url,'/error')
            wait(lambda i=i:value(i,'loop_len')>0)
            send(i,'/sl/0/hit','trigger')
            wait(lambda i=i:value(i,'state')==4)
        if not DUAL and config['instances']>=4:send(4,'/sl/0/hit','pause_on');wait(lambda:value(4,'state')==14)
        if '--rec-play' in sys.argv:
            from output_engine import OutputEngine
            output_stage=OutputEngine('/opt/fx-kit/runtime/output_gain.so')
            output_stage.gain(1.)
            original=value(1,'loop_len')
            for sync in (False,True):
                drums.quantize.set_active(sync);pump(.2)
                if sync:
                    drums.play();wait(lambda:drums.player.player is not None)
                    wait(lambda:drums.player.intro_progress() is None)
                pipeline=drums.player.player
                for stopped in (True,False):
                    send(1,'/sl/0/set','mute_quantized',0.)
                    send(1,'/sl/0/hit','pause_on');wait(lambda:value(1,'state')==14)
                    if sync:wait(lambda:.10<drums.player.progress()[0]<.20)
                    if not stopped:
                        send(1,'/sl/0/hit','trigger');wait(lambda:value(1,'state')==4);pump(.35)
                    if sync:wait(lambda:1.30<drums.player.progress()[0]<1.40)
                    start=time.monotonic()
                    window.compact_panels[0].buttons['record_play'].clicked()
                    if sync:
                        wait(lambda:3.60<drums.player.progress()[0]<3.75)
                        assert value(1,'state')==(14 if stopped else 4),'REC/PLAY changed transport before boundary'
                        if not stopped:assert value(1,'loop_pos')>2.4,'REC/PLAY reset at an intermediate bar'
                    wait(lambda:value(1,'state')==4 and value(1,'loop_pos')<.12)
                    elapsed=time.monotonic()-start
                    assert elapsed>(2.4 if sync else 0) and elapsed<(3.0 if sync else .3),(sync,stopped,elapsed)
                    assert abs(value(1,'loop_len')-original)<.001,'REC/PLAY replaced the recorded take'
                    assert drums.player.player is pipeline,'REC/PLAY restarted the drum pipeline'
                    if sync:
                        loop_position=value(1,'loop_pos')
                        phase,cycle=drums.player.progress()
                        start_phase=(phase-loop_position)%cycle
                        assert min(start_phase,cycle-start_phase)<.04,('PLAY missed the cycle',start_phase)
                    print(f'PASS REC/PLAY sync={sync} stopped={stopped}: restart after {elapsed:.3f}s, take preserved',flush=True)
            raise SystemExit(0)
        if '--record-in-place' in sys.argv or '--wait-loop' in sys.argv:
            from output_engine import OutputEngine
            output_stage=OutputEngine('/opt/fx-kit/runtime/output_gain.so')
            output_stage.gain(1.)
            drums.controls['tempo'].set_value(160)
            drums.quantize.set_active(True)
            drums.play()
            wait(lambda:drums.player.player is not None)
            wait(lambda:drums.player.intro_progress() is None)
            bar_seconds=4*60/160
            wait(lambda:.65<drums.player.progress()[0]<.95)
            pipeline=drums.player.player
            start=time.monotonic()
            position=value(1,'loop_pos')
            length=value(1,'loop_len')
            wait_loop='--wait-loop' in sys.argv
            if wait_loop:
                window.command_for(2,'loop-record-toggle')
                wait(lambda:not window.compact_panels[1].wait_loop.get_active())
                assert all(panel.wait_loop.get_active() for i,panel in enumerate(window.compact_panels) if i!=1)
                assert drums.player.player is pipeline
                window.command_for(2,'loop-record-toggle')
                wait(lambda:window.compact_panels[1].wait_loop.get_active())
                # Default ON: normal REC queues, cancellation leaves audio untouched.
                window.command_for(2,'record_play')
                wait(lambda:bool(drums.loop_record_tokens))
                wait(lambda:window.compact_panels[1].cycle.record_waiting)
                assert not window.compact_panels[0].cycle.record_waiting
                window.command_for(2,'pause')
                wait(lambda:not drums.loop_record_tokens)
                wait(lambda:not window.compact_panels[1].cycle.record_waiting)
                assert drums.player.player is pipeline
            window.command_for(2,'record_play' if wait_loop else 'record_in_place')
            def recording():
                assert drums.player.player is pipeline and drums.record_token is None
                assert value(1,'state')==4 and value(3,'state')==4 and value(4,'state')==14
                return value(2,'state')==2
            wait(recording)
            wait(lambda:not window.compact_panels[1].cycle.record_waiting)
            drift=(value(1,'loop_pos')-position-(time.monotonic()-start)+length/2)%length-length/2
            assert abs(drift)<.12,drift
            phase=drums.player.progress()[0]%(6. if wait_loop else bar_seconds)
            period=6. if wait_loop else bar_seconds
            assert min(phase,period-phase)<.12,phase
            # Close four bars late enough to miss the old 100 ms window.
            pump(6.30)
            window.command_for(2,'record_play')
            wait(lambda:value(2,'state')==4)
            recorded=value(2,'loop_len')
            assert abs(recorded-6.0)<.06,recorded
            assert drums.player.player is pipeline and value(4,'state')==14
            print(f'{"wait_loop" if wait_loop else "record_in_place"}: chiusura tardiva a 160 BPM, durata {recorded:.3f} s, clock e peer invariati',flush=True)
            raise SystemExit(0)
        for i in range(1,config['instances']+1):window.command_for(i,json.dumps(dict(action='loop-record-mode',enabled=False)))
        pump(.2)
        if '--master' not in sys.argv and '--three' not in sys.argv:
            drums.quantize.set_active(True);pump(.2)
            drums.play();wait(lambda:drums.player.player is not None)
            wait(lambda:drums.player.intro_progress() is None);pump(.3)
            def record(i):
                window.command_for(i,'clear');wait(lambda:value(i,'state')==0)
                old=drums.player.player
                window.compact_panels[i-1].buttons['record_play'].clicked()
                wait(lambda:drums.record_token and drums.player.player is not None and drums.player.player is not old)
                assert drums.player.intro_progress() is not None
                assert value(i,'state')!=2,'REC started before count-in ended'
                peers=[peer for peer in ((1,2) if DUAL else (1,3)) if peer!=i]
                assert all(value(peer,'state')==14 for peer in peers),'Playback audible during count-in'
                positions=[value(peer,'loop_pos') for peer in peers];pump(.2)
                observed=[(peer,value(peer,'state'),value(peer,'loop_pos'),position) for peer,position in zip(peers,positions)]
                assert all(state==14 for _,state,_,_ in observed),('Playback resumed before intro ended',observed)
                wait(lambda:value(i,'state')==2)
                position,duration=drums.player.progress()
                assert position<.12,('drum origin',i,position)
                for peer in ((1,2) if DUAL else (1,3)):
                    if peer!=i:assert value(peer,'loop_pos')<.15,('peer origin',i,peer,value(peer,'loop_pos'))
                if not DUAL:assert value(4,'state')==14,'Paused loop resumed during realignment'
                pump(.25)
                window.compact_panels[i-1].buttons['record_play'].clicked()
                wait(lambda:value(i,'state')==4)
            old=drums.player.player
            window.command_for(2,'record_play')
            wait(lambda:drums.record_token and drums.player.player is not None and drums.player.player is not old)
            assert all(value(peer,'state')==14 for peer in ((1,) if DUAL else (1,3)))
            window.command_for(2,'pause')
            wait(lambda:drums.record_token is None and drums.player.player is None)
            wait(lambda:all(value(peer,'state')==4 for peer in ((1,) if DUAL else (1,3))))
            if not DUAL:assert value(4,'state')==14
            record(2)
            assert 1.9<value(1,'loop_len')<2.1
            assert .9<value(2,'loop_len')<1.1
            errors={1:[],2:[]};end=time.monotonic()+float(os.environ.get('FX_KIT_SYNC_SOAK_SECONDS','12'))
            while time.monotonic()<end:
                pump(.035)
                for peer in errors:
                    position=value(peer,'loop_pos')
                    drum,_=drums.player.progress()
                    errors[peer].append((position-drum+.5)%1-.5)
            for peer,values in errors.items():
                first=sum(values[:20])/20;last=sum(values[-20:])/20
                print('SYNC MEASURE',peer,'min/max',min(values),max(values),'first/last',first,last,flush=True)
                assert max(map(abs,values))<.06,('phase offset',peer,values)
                assert abs(last-first)<.02,('accumulating drift',peer,first,last)
            pump(.27);record(1 if DUAL else 3)
            pipeline=drums.player.player
            window.command_for(2,'pause')
            wait(lambda:value(2,'state')==14)
            assert drums.player.player is pipeline
            assert value(1,'state')==4 and (DUAL or value(3,'state')==4)
            window.command_for(2,'pause')
            wait(lambda:value(2,'state')==4)
            assert drums.player.player is pipeline
            assert drums.player.intro_progress() is None
            if not DUAL:assert value(4,'state')==14
            window.command_for(2,'clear');wait(lambda:value(2,'state')==0)
            assert drums.player.player is pipeline
            assert value(1,'state')==4 and (DUAL or value(3,'state')==4)
            window.command_for(1,json.dumps(dict(action='loop-volume',db=-12.)))
            wait(lambda:abs(value(1,'wet')-10**(-12/20))<.001)
            assert abs(value(2 if DUAL else 3,'wet')-1)<.001
            start=time.monotonic();window.command_for(1,'overdub');wait(lambda:value(1,'state')==5)
            assert time.monotonic()-start<.2,'DUB waited for a quantization boundary'
            pump(.2)
            window.command_for(1,'undo');wait(lambda:value(1,'state')==4)
            assert value(1,'loop_len')>0,'DUB Undo erased the original take'
            window.command_for(1,'undo');pump(.2)
            assert value(1,'loop_len')>0,'Repeated DUB Undo erased the original take'
        # Master Start includes paused loops, preserves empty loops, and counts in.
        if not DUAL:
            peers=tuple(i for i in (1,3,4) if i<=config['instances'])
            paused_peer=peers[-1]
            window.command_for(0,'master:stop')
            wait(lambda:drums.player.player is None and all(value(i,'state')==14 for i in peers))
            window.command_for(0,'record_play')
            wait(lambda:drums.player.player is not None)
            assert drums.player.intro_progress() is not None
            assert all(value(i,'state')==14 for i in peers)
            wait(lambda:all(value(i,'state')==4 for i in peers))
            assert value(2,'state')==0
            assert value(1,'loop_pos')<.15 and value(paused_peer,'loop_pos')<.15
            assert all(value(i,'quantize')==1 and value(i,'playback_sync')==1 for i in peers),'Master start left playback free-running'
            pump(.3)
            window.command_for(0,'overdub')
            wait(lambda:drums.master_paused and all(value(i,'state')==14 for i in peers))
            positions=[value(i,'loop_pos') for i in peers]
            drum_position=drums.player.progress()[0];pipeline=drums.player.player
            pump(.3)
            assert abs(drums.player.progress()[0]-drum_position)<.02
            assert all(abs(value(i,'loop_pos')-p)<.02 for i,p in zip(peers,positions))
            window.command_for(0,'record_play')
            wait(lambda:not drums.master_paused and all(value(i,'state')==4 for i in peers))
            assert drums.player.player is pipeline
            assert drums.player.intro_progress() is None
            assert value(1,'loop_pos')>positions[0],(positions,value(1,'loop_pos'))
            drums.fade_duration.set_value(.6)
            window.command_for(0,'pause');pump(.15)
            assert drums.player.player is not None and all(value(i,'state')==4 for i in peers)
            fade=drums.player._stop_fade
            assert fade is not None and .1<fade.gain()<.95
            for i in peers:
                reply=f'/probe/master-wet/{i}'
                send(i,'/get','wet',url,reply)
                while True:
                    path,args=decode(udp.recv(65536))
                    if path==reply:break
                assert .1<args[2]<.95,(i,args)
            window.command_for(0,'pause');pump(.05)
            assert drums.player._stop_fade is fade
            wait(lambda:drums.player.player is None and all(value(i,'state')==14 for i in peers))
            drums.fade_duration.set_value(0)
            print('MASTER FADE PASS: common envelope, audible midpoint, repeated Stop keeps deadline',flush=True)
            window.command_for(0,'master:stop');pump(.2)
            assert all(value(i,'state')==14 for i in peers)
            # Master Start must also work when the visible Sync setting is Off.
            drums.quantize.set_active(False)
            window.command_for(0,'record_play')
            wait(lambda:drums.player.player is not None)
            assert drums.player.intro_progress() is not None
            wait(lambda:all(value(i,'state')==4 for i in peers))
            assert not drums.quantize.get_active()
            # A paused peer stays paused across a global Pause/resume.
            send(paused_peer,'/sl/0/set','mute_quantized',0.);send(paused_peer,'/sl/0/hit','pause_on')
            wait(lambda:value(paused_peer,'state')==14)
            window.command_for(0,'overdub')
            wait(lambda:drums.master_paused and value(1,'state')==14)
            window.command_for(0,'record_play')
            wait(lambda:not drums.master_paused and value(1,'state')==4)
            assert value(paused_peer,'state')==14
            window.command_for(0,'record_play')
            wait(lambda:drums.player.intro_progress() is not None)
            window.command_for(0,'master:stop')
            wait(lambda:drums.player.player is None and all(value(i,'state')==14 for i in peers))
            pump(1.5)
            assert drums.player.player is None and all(value(i,'state')==14 for i in peers)
            window.command_for(0,'record_play')
            wait(lambda:drums.player.player is not None and all(value(i,'state')==4 for i in peers))
            pipeline=drums.player.player
            window.command_for('drums','pause')
            wait(lambda:drums.drums_paused)
            pump(.15);position=drums.player.progress()[0];pump(.2)
            assert abs(drums.player.progress()[0]-position)<.02
            assert all(value(i,'state')==4 for i in peers)
            window.command_for('drums','record_play')
            wait(lambda:not drums.drums_paused)
            assert drums.player.player is pipeline
            window.command_for('drums','overdub')
            wait(lambda:drums.player.player is None)
            assert all(value(i,'state')==4 for i in peers)
            window.command_for('drums','record_play')
            wait(lambda:drums.player.player is not None)
            assert all(value(i,'state')==4 for i in peers)
            print('DRUM ABC PASS: Start, Stop and position-preserving Pause affect only drums',flush=True)
            print('MASTER PASS: full intro, all loops, empty preserved, position pause/resume, idempotent Stop, Sync Off',flush=True)
        if '--master' not in sys.argv and '--three' not in sys.argv:print(('DUAL ' if DUAL else 'QUAD ')+'PASS: repeated intro, drum/loop origins, different lengths, paused peer, selected Stop/Clear, isolated volume and DUB',flush=True)
    except Exception:
        for file in (root/'log').glob('*.log'):print(file.name,file.read_text()[-6000:])
        raise
    finally:
        if window:window.window.destroy()
        if route_probe:route_probe.close()
        if output_probe:output_probe.close()
        if output_stage:output_stage.close()
        jack.terminate();jack.wait(timeout=5);udp.close();log.close()
