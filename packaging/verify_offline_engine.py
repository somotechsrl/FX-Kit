#!/usr/bin/python3
"""Load one standalone .deb into a fresh private engine, without installing it."""
import json,os,subprocess,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];DIST=ROOT/'dist/standalone';CACHE=ROOT/'.cache-build/standalone'

def main():
    entry=next(r for r in json.loads((DIST/'manifest.json').read_text()) if r['app']=='triple-looper-kit')
    test=CACHE/('offline-test-'+str(time.time_ns()));test.mkdir(parents=True)
    subprocess.run(['dpkg-deb','-x',str(DIST/entry['file']),str(test/'root')],check=True)
    base=test/'root/usr/lib'/entry['package'];run=Path('/run')/('fx-kit-offline-test-'+str(os.getpid()));data=test/'engine-data'
    env=dict(FX_KIT_ENGINE_BASE=str(base),FX_KIT_ENGINE_RUN=str(run),FX_KIT_ENGINE_DATA=str(data),FX_KIT_ENGINE_BRIDGE='none')
    log=(test/'engine.log').open('w')
    process=subprocess.Popen(['sudo','-n','env',*[f'{k}={v}' for k,v in env.items()],str(base/'engine-start')],stdout=log,stderr=log,start_new_session=True)
    docker=['sudo','-n',str(base/'engine/docker'),'--host','unix://'+str(run/'docker.sock')]
    try:
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            if process.poll() is not None:raise RuntimeError('Private test engine exited: '+(test/'engine.log').read_text()[-3000:])
            probe=subprocess.run([*docker,'info','--format={{.DockerRootDir}}'],capture_output=True,text=True)
            if probe.returncode==0:
                assert probe.stdout.strip()==str(data/'docker-overlay2');break
            time.sleep(.2)
        else:raise RuntimeError('Private test engine startup timeout')
        assert not subprocess.check_output([*docker,'image','ls','-q'],text=True).strip()
        subprocess.run(['sudo','-n','env',*[f'{k}={v}' for k,v in env.items()],str(base/'load-image')],check=True)
        actual=subprocess.check_output([*docker,'image','inspect','--format={{.Id}}',entry['image']],text=True).strip()
        assert actual==entry['image_id']
        subprocess.run([*docker,'run','--rm','--pull','never','--network','none',entry['image'],'self-test'],check=True)
        report=dict(package=entry['package'],empty_engine=True,offline_load=True,image_id=actual,self_test=True,installed_on_host=False)
        (DIST/'offline-engine-validation.json').write_text(json.dumps(report,indent=2)+'\n')
        print('PASS: .deb image loaded and ran in an initially empty independent engine; no host installation.',flush=True)
    finally:
        process.terminate()
        try:process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            pidfile=run/'dockerd.pid'
            if pidfile.exists():subprocess.run(['sudo','-n','kill','-TERM',pidfile.read_text().strip()],check=False)
            process.wait(timeout=15)
        log.close()

if __name__=='__main__':main()
