#!/usr/bin/python3
"""Check each exported image, bank hashes, private package paths and real GTK UI."""
import argparse,json,os,shlex,subprocess,tarfile,hashlib,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
ENGINE=shlex.split(os.environ.get('FX_KIT_BUILD_ENGINE','sudo -n /usr/lib/fx-kit/engine/docker --host unix:///run/fx-kit/docker.sock'))
DIST=ROOT/'dist/standalone'
INSPECT='''import json,hashlib,shutil
from pathlib import Path
from app_resources import APPS,BASE
from synthetic_drums import ASSETS,library
assert len(APPS)==1
assert shutil.which('sooperlooper')
for root in (BASE, Path('/usr/bin'), Path('/usr/share/applications'), Path('/usr/share/pixmaps')):
    assert not any(p.name in {'slgui','slgui-lock.so','slgui-lock.c','sooperlooper.desktop','sooperlooper.xpm'} for p in root.rglob('*'))
app=next(iter(APPS));manifest,_=library()
for file,digest in manifest['hashes'].items():
 with (ASSETS/file).open('rb') as source:assert hashlib.file_digest(source,'sha256').hexdigest()==digest,file
assert len(list((BASE/'apps').glob('*/config/kit.json')))==1
config=json.loads((BASE/'apps'/app/'config/kit.json').read_text())
assert config['instances']==3
assert config['looper_columns']==(2 if app=='triple-looper-kit' else 4)
assert len(list(BASE.rglob('*.ogg')))==sum(f.endswith('.ogg') for f in manifest['hashes'])
assert bool(shutil.which('wine'))==(app=='glzoom-kit')
assert (BASE/'apps'/app/'config/openbox.xml').is_file()
assert (BASE/'LICENSES').is_dir()
print(json.dumps(dict(app=app,banks=len(manifest['hashes']),drums_bytes=sum((ASSETS/f).stat().st_size for f in manifest['hashes']),wine=bool(shutil.which('wine')))))
'''

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--apps',nargs='+')
    args=parser.parse_args()
    manifests=json.loads((DIST/'manifest.json').read_text());owned={};results=[]
    if args.apps:manifests=[entry for entry in manifests if entry['app'] in args.apps]
    if not manifests:raise SystemExit('Nessun pacchetto selezionato.')
    for entry in manifests:
        file=DIST/entry['file'];package=entry['package'];image=entry['image']
        with file.open('rb') as source:assert hashlib.file_digest(source,'sha256').hexdigest()==entry['sha256']
        expected=subprocess.check_output(['dpkg-deb','-f',str(file),'Package'],text=True).strip();assert expected==package
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run(['dpkg-deb','-e',str(file),directory],check=True)
            for name in ('postinst','prerm'):subprocess.run(['bash','-n',str(Path(directory)/name)],check=True)
        listing=subprocess.check_output(['dpkg-deb','-c',str(file)],text=True)
        for row in listing.splitlines():
            fields=row.split(maxsplit=5)
            if not fields or fields[0].startswith('d'):continue
            path=fields[-1].split(' -> ')[0]
            assert path not in owned,(path,owned.get(path),package)
            owned[path]=package
        archive=ROOT/'.cache-build/standalone'/(package+'.image.tar')
        with tarfile.open(archive) as tar:
            manifest=json.load(tar.extractfile('manifest.json'))[0]
            assert len(manifest['Layers'])==1,'Image still depends on the full bundle layers'
            digest='sha256:'+hashlib.file_digest(tar.extractfile(manifest['Config']),'sha256').hexdigest()
            assert digest==entry['image_id']
        data=json.loads(subprocess.check_output([*ENGINE,'run','--rm','--network','none','--entrypoint','/usr/bin/python3',image,'-c',INSPECT],text=True))
        assert data['app']==entry['app'];print(package,': payload and bank hashes verified',flush=True)
        test='triple_looper_gui_smoke.py' if entry['app']=='triple-looper-kit' else 'host_gui_smoke.py'
        args=[*ENGINE,'run','--rm','--init','--network','none','--mount',f'type=bind,src={ROOT}/tests,dst=/opt/fx-kit/tests,readonly']
        if entry['app']=='triple-looper-kit':args+=['--entrypoint','/usr/bin/xvfb-run',image,'-a','-s','-screen 0 1920x1080x24','/usr/bin/python3','/opt/fx-kit/tests/'+test]
        else:args+=['--entrypoint','/usr/bin/python3',image,'/opt/fx-kit/tests/'+test]
        subprocess.run(args,check=True,timeout=90)
        results.append(dict(package=package,payload=True,gui=True,bank_hashes=True,isolated_paths=True))
    (DIST/'validation.json').write_text(json.dumps(results,indent=2)+'\n')
    print('All standalone installers verified; no package file collisions.',flush=True)

if __name__=='__main__':main()
