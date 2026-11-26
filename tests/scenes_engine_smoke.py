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
