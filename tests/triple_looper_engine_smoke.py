"""Real engines on a private dummy JACK server; no workstation connections."""
import json,os,socket,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
from osc import encode,decode
from multi_loop import instance

def wait(fn,seconds=12):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        try:
            result=fn()
            if result:return result
        except (OSError,ValueError,KeyError,socket.timeout):pass
        time.sleep(.05)
    raise AssertionError('Timed out')

with tempfile.TemporaryDirectory(prefix='triple-engines-') as directory:
    root=Path(directory);(root/'config').mkdir();(root/'run').mkdir(mode=0o700);(root/'bin').mkdir()
    (root/'bin/jack_control').write_text('#!/bin/sh\nexit 0\n');(root/'bin/jack_control').chmod(0o755)
    config=json.loads((ROOT/'apps/triple-looper-kit/config/kit.json').read_text());config['loop_seconds']=12;config['jack_client']=f'QuadEngine_{os.getpid()}'
    udp=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);udp.bind(('127.0.0.1',0));udp.settimeout(.4)
    config['osc_port']=25000+os.getpid()%10000
    (root/'config/kit.json').write_text(json.dumps(config))
    env=dict(os.environ,FX_KIT_APP='triple-looper-kit',FX_KIT_ROOT=str(root),XDG_RUNTIME_DIR=str(root/'run'),XDG_CONFIG_HOME=str(root/'settings'),JACK_DEFAULT_SERVER=f'triple-test-{os.getpid()}',PATH=str(root/'bin')+':'+os.environ['PATH'])
    runtime=root/'run'/f'jack-hooks-{os.getuid()}';runtime.mkdir()
    log=(root/'test.log').open('w')
    jack=subprocess.Popen(['jackd','--no-realtime','-n',env['JACK_DEFAULT_SERVER'],'-d','dummy','-r','48000','-p','256'],env=env,stdout=log,stderr=log)
    children=[]
    try:
        time.sleep(1)
        for i in (1,2,3,4):children.append(subprocess.Popen([sys.executable,str(ROOT/'runtime/looper_service.py')],env=dict(env,FX_KIT_LOOPER_INSTANCE=str(i)),stdout=log,stderr=log))
        for i in (1,2,3,4):wait(lambda i=i:json.loads((runtime/instance(config,i)['status']).read_text())['ready'])
        url=f'osc.udp://127.0.0.1:{udp.getsockname()[1]}/'
        def value(i,key):
            udp.sendto(encode('/sl/0/get',key,url,f'/probe/{i}/{key}'),('127.0.0.1',config['osc_port']+i-1))
            while True:
                path,args=decode(udp.recv(65536))
                if path==f'/probe/{i}/{key}':return args[2]
        def command(i,action):
            with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as control:control.sendto(action.encode(),str(runtime/instance(config,i)['socket']))
        for i in (1,2,3,4):
            command(i,'record_play');wait(lambda:value(i,'state')==2);time.sleep(.2)
            command(i,'record_play');wait(lambda:value(i,'state')==4)
        for i in (1,2,3,4):
            telemetry=wait(lambda i=i:json.loads((runtime/instance(config,i)['status']).read_text()))
            assert all(key in telemetry for key in ('loop_pos','in_peak_meter','out_peak_meter')),telemetry
            assert telemetry['loop_seconds']>0 and telemetry['loop_pos']>=0,telemetry
        command(2,'pause');wait(lambda:value(2,'state')==14,seconds=6)
        assert value(1,'state')==4 and value(3,'state')==4
        command(2,'pause');wait(lambda:value(2,'state')==4)
        command(2,'clear');wait(lambda:value(2,'state')==0,seconds=6)
        assert value(1,'state')==4 and value(3,'state')==4
        for i in (1,2,3,4):command(i,'save')
        for i in (1,2,3,4):wait(lambda i=i:(root/f'state/looper-{i}.slsess').exists())
        print('Four real engines: Rec/Play, isolated Stop/Restart/Clear, separate sessions OK')
        # One audio-clock scheduler sends the same MIDI boundaries to all engines.
        os.environ.update({k:env[k] for k in ('FX_KIT_APP','FX_KIT_ROOT','XDG_RUNTIME_DIR','XDG_CONFIG_HOME','JACK_DEFAULT_SERVER')})
        import gi
        gi.require_version('Gst','1.0')
        from gi.repository import Gst
        from types import SimpleNamespace
        from looper_sync import LooperSync
        from drums_config import STATUS
        Gst.init(None)
        pipeline=Gst.parse_launch('audiotestsrc is-live=true wave=silence ! fakesink sync=true')
        pipeline.set_state(Gst.State.PLAYING)
        player=SimpleNamespace(player=pipeline,playing_selection={'bars':1,'intro':0},pcm=bytes(44100),_intro_frames=0,_start_offset=0)
        sync=LooperSync()
        try:
            STATUS.write_text(json.dumps({'ready':True,'engine_pid':[p.pid for p in children]}))
            sync.update(True,240,4,player)
            assert not sync.error,sync.error
            assert len(sync.clock.targets)==4
            for i in (1,2,3,4):wait(lambda i=i:value(i,'quantize')==1)
            for i in (1,2,3,4):
                udp.sendto(encode('/sl/0/hit','undo_all'),('127.0.0.1',config['osc_port']+i-1))
            time.sleep(.1)
            for i in (1,2,3,4):udp.sendto(encode('/sl/0/hit','record'),('127.0.0.1',config['osc_port']+i-1))
            for i in (1,2,3,4):wait(lambda i=i:value(i,'state')==2)
            time.sleep(1.1)
            for i in (1,2,3,4):udp.sendto(encode('/sl/0/hit','record'),('127.0.0.1',config['osc_port']+i-1))
            for i in (1,2,3,4):wait(lambda i=i:value(i,'state')==4)
            lengths=[value(i,'loop_len') for i in (1,2,3)]
            assert max(lengths)-min(lengths)<3*256/48000,lengths
            assert all(abs(length-2)<.04 for length in lengths),lengths
            assert not sync.clock.error,sync.clock.error
            print('One real drum clock → four engines, quantized loop lengths:',lengths)
        finally:
            sync.close();pipeline.set_state(Gst.State.NULL)
    except Exception:
        log.flush();print((root/'test.log').read_text());raise
    finally:
        for child in children:child.terminate()
        for child in children:
            try:child.wait(timeout=6)
            except subprocess.TimeoutExpired:child.kill();child.wait()
        jack.terminate();jack.wait(timeout=5);log.close();udp.close()
