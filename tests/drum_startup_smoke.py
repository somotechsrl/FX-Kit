"""The first intro click survives deliberately delayed JACK routing."""
import ctypes as C
import json,os,subprocess,sys,tempfile,time
from pathlib import Path
import numpy as np
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE/'runtime'))
with tempfile.TemporaryDirectory(prefix='fx-drum-start-') as directory:
    root=Path(directory);(root/'config').mkdir()
    (root/'config/kit.json').write_bytes((BASE/'apps/tlzoom-kit/config/kit.json').read_bytes())
    os.environ.update(FX_KIT_APP='tlzoom-kit',FX_KIT_ROOT=str(root),XDG_CONFIG_HOME=str(root/'settings'),JACK_DEFAULT_SERVER='drum-start-'+str(os.getpid()))
    log=(root/'jack.log').open('w')
    jack=subprocess.Popen(['jackd','--no-realtime','-n',os.environ['JACK_DEFAULT_SERVER'],'-d','dummy','-r','48000','-p','256'],stdout=log,stderr=log)
    player=recorder=None
    try:
        time.sleep(1)
        import gi
        gi.require_version('Gst','1.0')
        from gi.repository import GLib
        import synthetic_drums
        from synthetic_drums import SyntheticDrums,RATE,STARTUP_LEAD_FRAMES,AUDIO_CLIENT
        from scene_program import SceneProgram
        from jack_graph import JackGraph
        intro=np.zeros((RATE*2,2),dtype='<f4')
        for beat in range(8):intro[round(beat*RATE/4):round(beat*RATE/4)+round(.04*RATE)]=.5
        pcm=np.zeros((RATE,2),dtype='<f4')
        synthetic_drums.render=lambda selection:(pcm,intro)
        player=SyntheticDrums();player.db=0
        recorder=JackGraph('FirstClickCapture');lib=recorder.lib;ptr=C.c_void_p
        callback_type=C.CFUNCTYPE(C.c_int,C.c_uint,ptr)
        lib.jack_port_register.argtypes=[ptr,C.c_char_p,C.c_char_p,C.c_ulong,C.c_ulong];lib.jack_port_register.restype=ptr
        lib.jack_port_get_buffer.argtypes=[ptr,C.c_uint];lib.jack_port_get_buffer.restype=ptr
        lib.jack_port_name.argtypes=[ptr];lib.jack_port_name.restype=C.c_char_p
        lib.jack_set_process_callback.argtypes=[ptr,callback_type,ptr];lib.jack_activate.argtypes=[ptr];lib.jack_deactivate.argtypes=[ptr]
        ports=[lib.jack_port_register(recorder.client,f'input_{n}'.encode(),b'32 bit float mono audio',1,0) for n in (1,2)]
        chunks=[]
        def capture(frames,_):
            buffer=(C.c_float*frames).from_address(lib.jack_port_get_buffer(ports[0],frames))
            chunks.append(np.ctypeslib.as_array(buffer).copy());return 0
        callback=callback_type(capture);lib.jack_set_process_callback(recorder.client,callback,None);lib.jack_activate(recorder.client)
        routing=dict(seen=None,connected=False,enabled=True)
        def route():
            graph=recorder.read();sources=sorted(name for name,data in graph.items() if name.startswith(AUDIO_CLIENT+':') and data['output'])
            if not sources:routing['seen']=None;return True
            if routing['seen'] is None:routing['seen']=time.monotonic()
            if routing['enabled'] and not routing['connected'] and time.monotonic()-routing['seen']>=.6:
                for source,destination in zip(sources,ports):lib.jack_connect(recorder.client,source.encode(),lib.jack_port_name(destination))
                routing['connected']=True
            return True
        timer=GLib.timeout_add(10,route);context=GLib.MainContext.default()
        def pump(seconds):
            until=time.monotonic()+seconds
            while time.monotonic()<until:
                while context.pending():context.iteration(False)
                time.sleep(.003)
        def wait(fn):
            until=time.monotonic()+5
            while not fn():
                assert time.monotonic()<until,(player.error,player.loading)
                pump(.01)
        selection=player.validate(dict(tempo=240,bars=1,intro=2))
        for programmed in (False,True):
            chunks.clear();routing.update(seen=None,connected=False)
            if programmed:player.pending_program=SceneProgram([dict(audio=(pcm,intro),selection=selection,meter=4,repeats=1,db=0)],lead=STARTUP_LEAD_FRAMES)
            completed=[];player.play(selection,lambda error:completed.append(error))
            wait(lambda:bool(completed));assert completed==[''] and routing['connected'],completed
            pump(2.4)
            audio=np.concatenate(chunks);active=np.abs(audio)>.2
            starts=np.flatnonzero(np.diff(active.astype(int),prepend=0)==1)
            ends=np.flatnonzero(np.diff(active.astype(int),append=0)==-1)+1
            energies=[float(np.sum(audio[a:b]**2)) for a,b in zip(starts,ends) if b-a>100]
            assert len(energies)==8,(programmed,len(energies))
            ratio=energies[0]/float(np.median(energies[1:]))
            assert .95<ratio<1.05,('First click was attenuated',programmed,ratio)
            print('First click at full level after delayed routing:', 'setlist' if programmed else 'drums',round(ratio,4),flush=True)
            player.stop();pump(.15)
        routing.update(enabled=False,seen=None,connected=False)
        completed=[];player.play(selection,lambda error:completed.append(error))
        wait(lambda:player._startup_pending and routing['seen'] is not None)
        player.fade_stop(.4);pump(.7)
        assert player.player is None and not player.loading and not completed,'Stop during preroll allowed a delayed start'
        completed=[];player.play(selection,lambda error:completed.append(error))
        wait(lambda:bool(completed))
        assert 'uscita audio non collegata' in completed[0] and player.player is None and not player.loading
        GLib.source_remove(timer)
        print('Stop cancels pending output readiness without delayed playback OK',flush=True)
    finally:
        if player:player.stop()
        if recorder:recorder.lib.jack_deactivate(recorder.client);recorder.close()
        jack.terminate();jack.wait(timeout=5);log.close()
