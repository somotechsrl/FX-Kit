"""Scene audio round-trip on independent real engines and private dummy JACK."""
import hashlib,json,os,socket,subprocess,sys,tempfile,time,wave,struct,ctypes as C
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE/'runtime'))
from multi_loop import instance
from performance_scenes import EngineScenes,session_audio
from osc import encode,decode


def wait(fn,seconds=12):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        try:
            result=fn()
            if result:return result
        except (OSError,ValueError,KeyError):pass
        time.sleep(.03)
    raise AssertionError('Timeout')


with tempfile.TemporaryDirectory(prefix='fx-scenes-engine-') as directory:
    root=Path(directory)
    for name in ('config','state/performances','log','run','bin'):(root/name).mkdir(parents=True,exist_ok=True)
    (root/'bin/jack_control').write_text('#!/bin/sh\nexit 0\n');(root/'bin/jack_control').chmod(0o755)
    config=json.loads((BASE/'apps/triple-looper-kit/config/kit.json').read_text());config.update(instances=2,loop_seconds=8,jack_client=f'SceneTest_{os.getpid()}',osc_port=26000+os.getpid()%10000)
    (root/'config/kit.json').write_text(json.dumps(config))
    env=dict(os.environ,FX_KIT_APP='triple-looper-kit',FX_KIT_ROOT=str(root),XDG_RUNTIME_DIR=str(root/'run'),XDG_CONFIG_HOME=str(root/'settings'),JACK_DEFAULT_SERVER=f'scene-test-{os.getpid()}',PATH=str(root/'bin')+':'+os.environ['PATH'])
    runtime=root/'run'/f'jack-hooks-{os.getuid()}';runtime.mkdir()
    jobs=[];log=(root/'engine.log').open('w')
    jack=subprocess.Popen(['jackd','--no-realtime','-n',env['JACK_DEFAULT_SERVER'],'-d','dummy','-r','48000','-p','256'],env=env,stdout=log,stderr=log)
    def command(n,action):
        with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as transport:transport.sendto(action.encode(),str(runtime/instance(config,n)['socket']))
    def state(n):return json.loads((runtime/instance(config,n)['status']).read_text())
    try:
        time.sleep(1)
        for n in (1,2):jobs.append(subprocess.Popen([sys.executable,str(BASE/'runtime/looper_service.py')],env=dict(env,FX_KIT_LOOPER_INSTANCE=str(n)),stdout=log,stderr=log))
        for n in (1,2):wait(lambda n=n:state(n).get('ready'))
        scenes=EngineScenes(config,runtime)
        for n in (1,2):
            command(n,'record_play');wait(lambda n=n:state(n)['state']==2);time.sleep(.3*n)
            command(n,'record_play');wait(lambda n=n:state(n)['state']==4)
            command(n,'pause');wait(lambda n=n:state(n)['state']==14 and not state(n)['transport_busy'])
        lengths=[state(n)['loop_seconds'] for n in (1,2)]
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as osc:
            for n in (1,2):
                osc.sendto(encode('/sl/0/set','quantize',1.),('127.0.0.1',config['osc_port']+n-1))
                osc.sendto(encode('/sl/0/set','mute_quantized',1.),('127.0.0.1',config['osc_port']+n-1))
        time.sleep(.1)
        folder=root/'state/performances/saved';folder.mkdir();scenes.save(folder)
        hashes=[]
        for n in (1,2):
            _,audio=session_audio(folder/f'loop-{n}.slsess');assert len(audio)==1
            hashes.append(hashlib.sha256(audio[0].read_bytes()).hexdigest())
            command(n,'clear');wait(lambda n=n:state(n)['state']==0 and not state(n)['transport_busy'])
        scenes.load(folder)
        for n in (1,2):
            wait(lambda n=n:abs(state(n)['loop_seconds']-lengths[n-1])<.01)
            wait(lambda n=n:state(n)['state']==14)
            _,audio=session_audio(folder/f'loop-{n}.slsess');assert hashlib.sha256(audio[0].read_bytes()).hexdigest()==hashes[n-1]
        # Empty tracks must also round-trip; missing audio must fail preflight.
        command(2,'clear');wait(lambda:state(2)['state']==0 and not state(2)['transport_busy'])
        empty=root/'state/performances/empty';empty.mkdir();scenes.save(empty)
        scenes.load(empty);wait(lambda:state(2)['state']==0)
        # DC test tones make an unintended all-silent JACK period detectable.
        for saved,level,seconds in ((folder,.1,2.),(empty,.2,4*60/180)):
            for n in (1,2):
                _,files=session_audio(saved/f'loop-{n}.slsess')
                for audio in files:
                    with wave.open(str(audio),'wb') as output:
                        output.setnchannels(2);output.setsampwidth(2);output.setframerate(48000)
                        output.writeframes(struct.pack('<hh',int(level*32767),int(level*32767))*round(seconds*48000))
        durations_a=scenes.prepare(folder,1);durations_b=scenes.prepare(empty,2)
        assert all(abs(value-2)<.01 for value in durations_a),durations_a
        assert abs(durations_b[0]-4*60/180)<.01 and durations_b[1]==0,durations_b
        os.environ['JACK_DEFAULT_SERVER']=env['JACK_DEFAULT_SERVER']
        from jack_graph import JackGraph
        recorder=JackGraph('SceneCapture');lib=recorder.lib;ptr=C.c_void_p
        callback_type=C.CFUNCTYPE(C.c_int,C.c_uint,ptr)
        lib.jack_port_register.argtypes=[ptr,C.c_char_p,C.c_char_p,C.c_ulong,C.c_ulong];lib.jack_port_register.restype=ptr
        lib.jack_port_get_buffer.argtypes=[ptr,C.c_uint];lib.jack_port_get_buffer.restype=ptr
        lib.jack_port_name.argtypes=[ptr];lib.jack_port_name.restype=C.c_char_p
        lib.jack_set_process_callback.argtypes=[ptr,callback_type,ptr]
        lib.jack_activate.argtypes=[ptr];lib.jack_deactivate.argtypes=[ptr]
        port=lib.jack_port_register(recorder.client,b'input',b'32 bit float mono audio',1,0);levels=[]
        def capture(frames,_):
            samples=(C.c_float*frames).from_address(lib.jack_port_get_buffer(port,frames))
            levels.append(sum(abs(value) for value in samples)/frames);return 0
        callback=callback_type(capture);lib.jack_set_process_callback(recorder.client,callback,None);lib.jack_activate(recorder.client)
        source=instance(config,1)['config']['jack_client']+':common_out_1'
        assert lib.jack_connect(recorder.client,source.encode(),lib.jack_port_name(port))==0

        assert all(1 in state(n)['prepared_slots'] or 2 in state(n)['prepared_slots'] for n in (1,2))
        pids=[state(n)['engine_pid'] for n in (1,2)]
        scenes.activate(1,104,4)
        for n in (1,2):wait(lambda n=n:state(n)['active_loop']==1 and state(n)['state']==4)
        time.sleep(.15);start_block=len(levels)
        scenes.activate(2,120,4)
        wait(lambda:state(1)['active_loop']==2 and state(1)['state']==4)
        wait(lambda:state(2)['active_loop']==2 and state(2)['state']==0)
        time.sleep(.15)
        assert min(levels[start_block:])>.001,('Silent JACK block at scene boundary',levels[start_block:])
        print('Native scene switch: no all-silent JACK period in the captured output',flush=True)
        # Drive the prepared native slots from the real GStreamer audio clock.
        os.environ.update({key:env[key] for key in ('FX_KIT_APP','FX_KIT_ROOT','XDG_RUNTIME_DIR','XDG_CONFIG_HOME')})
        from synthetic_drums import SyntheticDrums
        from scene_program import SceneProgram
        from looper_sync import DrumClock
        import numpy as np
        from gi.repository import GLib
        from drums_config import AUDIO_CLIENT
        drum_inputs=[lib.jack_port_register(recorder.client,f'clock_drums_{n}'.encode(),b'32 bit float mono audio',1,0) for n in (1,2)]
        def route_drums():
            graph=recorder.read();sources=sorted(name for name,data in graph.items() if name.startswith(AUDIO_CLIENT+':') and data['output'])
            for source,destination in zip(sources,drum_inputs):
                target=lib.jack_port_name(destination)
                if target.decode() not in graph[source]['connections']:lib.jack_connect(recorder.client,source.encode(),target)
            return True
        drum_routes=GLib.timeout_add(10,route_drums)
        player=SyntheticDrums();program_scenes=[];intros='--intros' in sys.argv
        for slot,tempo,frames in ((1,240,44100),(2,180,58800)):
            selection=player.validate(dict(tempo=tempo,bars=1,intro=1 if intros else 0))
            program_scenes.append(dict(slot=slot,selection=selection,meter=4,repeats=1,db=-40,loop_seconds=durations_a if slot==1 else durations_b,boundary_tolerance_seconds=512/48000,audio=(np.full((frames,2),.1,dtype='<f4'),np.full((frames if intros else 0,2),.05,dtype='<f4'))))
        loop='--loop' in sys.argv
        program=SceneProgram(program_scenes,lead=8820,loop=loop)
        assert program.scenes[0]['cycle_frames']==88200,'Longer recording must span two drum phrases'
        boundaries=[];finished=[];clocks=[];errors=[]
        def boundary(position,phase):
            boundaries.append((position,phase,len(levels)))
            if phase in ('end','intro'):scenes.silence()
            elif phase=='groove':
                scene=program.scenes[position];scenes.activate(scene['slot'],scene['selection']['tempo'],4)
        program.on_boundary=boundary;program.on_finished=lambda:finished.append(True)
        player.pending_program=program
        def playing(error):
            if error:errors.append(error);return
            clock=DrumClock(player,4,[instance(config,n)['config']['jack_client'] for n in (1,2)],lambda armed:None)
            clocks.append(clock);clock.start()
        player.play(program_scenes[0]['selection'],playing,realign=True)
        needed=6 if intros else 4
        deadline=time.monotonic()+12
        context=GLib.MainContext.default()
        while not finished and not errors and (not loop or len(boundaries)<needed) and time.monotonic()<deadline:
            while context.pending():context.iteration(False)
            time.sleep(.005)
        if loop:
            until=time.monotonic()+.12
            while time.monotonic()<until:
                while context.pending():context.iteration(False)
                time.sleep(.005)
        for clock in clocks:clock.stop()
        player.stop()
        assert not errors and (len(boundaries)>=needed if loop else finished),(errors,boundaries)
        first=[(0,'intro'),(0,'groove'),(1,'intro'),(1,'groove')] if intros else [(0,'groove'),(1,'groove')]
        expected=first+[(0,'groove'),(1,'groove')] if loop else first+[(2,'end')]
        assert [(i,p) for i,p,_ in boundaries]==expected,boundaries
        low=boundaries[len(first)][2]+10 if loop else boundaries[0][2]+10
        high=len(levels)-10 if loop else boundaries[-1][2]-10
        assert min(levels[low:high])>.001,('Clocked switch inserted a silent JACK block',boundaries)
        if '--stop' in sys.argv:
            probe=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);probe.bind(('127.0.0.1',0));probe.settimeout(.5)
            def native(path,key):
                reply='/stop-probe/'+key
                probe.sendto(encode(path,key,f'osc.udp://127.0.0.1:{probe.getsockname()[1]}/',reply),('127.0.0.1',config['osc_port']))
                while True:
                    returned,args=decode(probe.recv(65536))
                    if returned==reply:
                        return args[-1]
            wait(lambda:state(1)['state']==native('/sl/2/get','state') and abs(state(1)['wet']-native('/sl/2/get','wet'))<.001)
            try:wait(lambda:len(levels)>=10 and min(levels[-10:])>.15)
            except AssertionError:raise AssertionError(('Capture unavailable',native('/get','wet'),native('/sl/2/get','state'),recorder.read().get(source),len(levels),levels[-10:]))
            baseline=sum(levels[-10:])/10
            started=time.monotonic()
            for n in (1,2):command(n,json.dumps(dict(action='master-stop',seconds=.4,started=started)))
            time.sleep(.2);midpoint=sum(levels[-5:])/5
            assert .15*baseline<midpoint<.85*baseline,('Native scene fade missing',baseline,midpoint,[state(n) for n in (1,2)])
            for n in (1,2):wait(lambda n=n:state(n)['state'] in (0,14) and not state(n)['transport_busy'])
            time.sleep(.15)
            assert max(levels[-10:])<.0001,('Native scene did not stop',levels[-10:])
            assert native('/sl/2/get','state')==14
            probe.close()
            print('Prepared scene Stop: native audio fades and both engines stop OK',flush=True)
            if '--controller' in sys.argv:
                import gi
                gi.require_version('Gtk','3.0')
                from gi.repository import Gtk
                from types import SimpleNamespace
                from drums_bar import DrumsBar
                from setlist_panel import SetlistPanel
                from multi_loop import Selection
                drums=DrumsBar(responsive=True);routing=Selection(config['instances'])
                def routed(text,token=None):
                    for number,action in routing.dispatch(text):
                        assert isinstance(number,int) and number>0,(number,action)
                        command(number,action)
                drums.send_engine=routed
                panel=SetlistPanel(root,config,runtime,drums,SimpleNamespace(state={}))
                window=Gtk.Window();window.add(panel);window.show_all()
                def pump(seconds):
                    until=time.monotonic()+seconds
                    while time.monotonic()<until:
                        while context.pending():context.iteration(False)
                        drums.update_progress();time.sleep(.005)
                def ready(fn,seconds=12):
                    until=time.monotonic()+seconds
                    while not fn():
                        assert time.monotonic()<until,(drums.status.get_text(),[state(n) for n in (1,2)])
                        pump(.01)
                try:
                    for source,tempo,db in ((folder,240,-12),(empty,180,-30)):
                        def save(target,source=source,tempo=tempo,db=db):
                            import shutil
                            shutil.copytree(source,target,dirs_exist_ok=True)
                            data=panel.settings();data['drums'].update(tempo=tempo,bars=1,intro=0,db=db,stop_fade_seconds=.4,quantized=True)
                            (target/'scene.json').write_text(json.dumps(data))
                        panel.store.create(str(tempo),save)
                    panel.rows=panel.store.entries();panel.set_loop(True);panel.refresh()
                    panel.play.set_active(True)
                    ready(lambda:panel.program is not None and panel.current==1 and not panel.busy)
                    program=panel.program
                    ready(lambda:drums.player._elapsed_frames()>=program.total_frames-round(.1*program.rate))
                    panel.control_action('stop');fade=drums.player._stop_fade
                    assert fade is not None and program.stopped and not panel.active
                    pump(.1);panel.control_action('stop');assert drums.player._stop_fade is fade
                    pump(.1)
                    assert drums.sync.clock is None,'Stop restarted the MIDI clock'
                    assert .1<drums.player.volume.get_property('volume')<.85,'Drum fade lost the current scene gain'
                    ready(lambda:drums.player.player is None and all(state(n)['state'] in (0,14) and not state(n)['transport_busy'] for n in (1,2)))
                    pump(.3)
                    assert not panel.active and not panel.play.get_active() and drums.player.pending_program is None
                    assert max(levels[-10:])<.0001,'Setlist Stop left native scene audio running'
                    print('Full setlist Stop: drum and native fades finish, repeated Stop preserves deadline, no restart at scene boundary OK',flush=True)
                finally:
                    panel.close();drums.close();window.destroy()
        GLib.source_remove(drum_routes)
        lib.jack_deactivate(recorder.client);recorder.close()
        print('Full audio-clock sequence: 240→180 BPM, native loops, one drum pipeline and no silent JACK block OK',flush=True)
        assert [state(n)['engine_pid'] for n in (1,2)]==pids
        exported=root/'state/performances/exported';exported.mkdir();scenes.save(exported)
        for n in (1,2):
            tree,_=session_audio(exported/f'loop-{n}.slsess')
            assert len(tree.findall('.//Looper'))==1
            assert tree.find('.//Looper').get('index')=='0'
        scenes.silence();wait(lambda:state(1)['state']==14)
        scenes.load(exported)
        wait(lambda:state(1)['active_loop']==0 and state(1)['state']==14)
        _,audio=session_audio(folder/'loop-1.slsess');audio[0].unlink()
        try:scenes.load(folder)
        except ValueError:pass
        else:raise AssertionError('Missing audio accepted')
        print('Scene round-trip: real WAVs, lengths, stopped transport, empty loop and missing-audio rejection OK')
    except Exception:
        log.flush();content=(root/'engine.log').read_text();print(content[:1800]);print(content[-1800:]);print((root/'log/engine.log').read_text()[-5000:] if (root/'log/engine.log').exists() else 'no engine log');raise
    finally:
        for process in jobs:
            process.terminate()
        for process in jobs:
            try:process.wait(timeout=5)
            except subprocess.TimeoutExpired:process.kill();process.wait()
        jack.terminate();jack.wait(timeout=5);log.close()
