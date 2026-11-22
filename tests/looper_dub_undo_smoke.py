"""Render/export real loop audio: DUB Undo must restore the original take."""
import array,ctypes as C,json,os,subprocess,sys,tempfile,time,wave
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
with tempfile.TemporaryDirectory(prefix='dub-undo-') as directory:
    root=Path(directory)
    for name in ('config','state','log','run','bin'):(root/name).mkdir(mode=0o700)
    import socket
    reserve=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);reserve.bind(('127.0.0.1',0));port=reserve.getsockname()[1];reserve.close()
    client_name=f'UndoProbe_{os.getpid()}'
    (root/'config/kit.json').write_text(json.dumps(dict(osc_port=port,jack_client=client_name,channels=2,loop_seconds=8,sample_rate=48000,buffer_size=256)))
    (root/'bin/jack_control').write_text('#!/bin/sh\nexit 0\n');(root/'bin/jack_control').chmod(0o755)
    os.environ.update(FX_KIT_ROOT=str(root),FX_KIT_APP='sonicmaster-kit',XDG_RUNTIME_DIR=str(root/'run'),XDG_CONFIG_HOME=str(root/'settings'),JACK_DEFAULT_SERVER=f'undo-test-{os.getpid()}',PATH=str(root/'bin')+':'+os.environ['PATH'])
    log=(root/'test.log').open('w')
    server=subprocess.Popen(['jackd','--no-realtime','-n',os.environ['JACK_DEFAULT_SERVER'],'-d','dummy','-r','48000','-p','256'],stdout=log,stderr=log)
    kit=source=None
    try:
        time.sleep(1)
        import looper_service
        from jack_graph import JackGraph
        from looper_sync import configuration
        looper_service.RUNTIME.mkdir(parents=True,exist_ok=True)
        kit=looper_service.Kit();kit.start_engine()
        def pump(seconds=.05):
            end=time.monotonic()+seconds
            while time.monotonic()<end:kit.receive();time.sleep(.001)
        def wait(fn,seconds=5):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                kit.send('/ping',kit.url,'/pong');pump()
                if fn():return
            raise AssertionError(('timeout',kit.state,kit.length))
        wait(lambda:kit.ready and kit.state==0)
        source=JackGraph('UndoSource')
        lib=source.lib
        lib.jack_port_register.argtypes=[C.c_void_p,C.c_char_p,C.c_char_p,C.c_ulong,C.c_ulong];lib.jack_port_register.restype=C.c_void_p
        lib.jack_port_get_buffer.argtypes=[C.c_void_p,C.c_uint];lib.jack_port_get_buffer.restype=C.c_void_p
        lib.jack_activate.argtypes=[C.c_void_p]
        output=lib.jack_port_register(source.client,b'audio',b'32 bit float mono audio',2,0)
        signal=(C.c_float*8192)(*([.2]*8192))
        callback=C.CFUNCTYPE(C.c_int,C.c_uint,C.c_void_p)
        @callback
        def process(frames,_):
            C.memmove(lib.jack_port_get_buffer(output,frames),signal,frames*4)
            return 0
        lib.jack_set_process_callback.argtypes=[C.c_void_p,callback,C.c_void_p]
        lib.jack_set_process_callback(source.client,process,None);lib.jack_activate(source.client)
        for channel in (1,2):assert lib.jack_connect(source.client,b'UndoSource:audio',f'{client_name}:common_in_{channel}'.encode())==0
        audio=root/'original.wav'
        with wave.open(str(audio),'wb') as stream:
            stream.setnchannels(2);stream.setsampwidth(2);stream.setframerate(48000);stream.writeframes(bytes(48000*2*2))
        kit.send('/sl/0/load_loop',str(audio),kit.url,'/error');wait(lambda:kit.length>.9)
        kit.hit('trigger');wait(lambda:kit.state==4)
        # Put DUB deliberately off the internal 120-BPM bar grid.
        for path,args in configuration(True,120,4,False):kit.send(path,*args)
        pump(.23)
        def dub():
            start=time.monotonic();kit.action('overdub');pump(.08)
            assert kit.state==5 and time.monotonic()-start<.15
            pump(.2)
        def export(name):
            target=root/name;kit.send('/sl/0/save_loop',str(target),'wav','little',kit.url,'/error')
            wait(lambda:target.exists() and target.stat().st_size>380000);pump(.05)
            result=subprocess.check_output(['ffmpeg','-v','error','-i',str(target),'-f','f32le','-acodec','pcm_f32le','-'])
            samples=array.array('f');samples.frombytes(result)
            assert len(samples)>=96000
            return max(map(abs,samples))
        # An Undo without a DUB must never erase the original recording.
        kit.action('undo');pump(.1);assert kit.length>.9
        dub();kit.action('overdub');wait(lambda:kit.state==4 and kit.dub_undo)
        assert export('dubbed.wav')>.1,'DUB did not add audio'
        kit.action('undo');pump(.1)
        assert export('undone.wav')<.0001,'Completed DUB Undo failed to restore original audio'
        dub();kit.action('undo');wait(lambda:kit.state==4 and not kit.undo_pending)
        assert export('active-undone.wav')<.0001,'Active DUB Undo failed to restore original audio'
        kit.action('undo');pump(.1);assert kit.length>.9
        assert export('protected.wav')<.0001
        dub();kit.action('overdub');wait(lambda:kit.state==4 and kit.dub_undo)
        kit.send('/sl/0/set','quantize',0.);kit.hit('pause_on');wait(lambda:kit.state==14)
        kit.action('undo');pump(.1)
        assert kit.state==14,'Undo unexpectedly restarted a paused loop'
        assert export('paused-undone.wav')<.0001
        print('PASS: immediate off-grid DUB, completed/active audio Undo, original take protected',flush=True)
    except Exception:
        print((root/'log/engine.log').read_text()[-3000:] if (root/'log/engine.log').exists() else '')
        raise
    finally:
        if kit:
            if kit.engine:kit.engine.terminate();kit.engine.wait(timeout=5)
            kit.control.close();kit.udp.close();kit.selector.close();kit.log.close()
        if source:source.close()
        server.terminate();server.wait(timeout=5);log.close()
