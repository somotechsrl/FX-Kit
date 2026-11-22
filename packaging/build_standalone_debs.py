#!/usr/bin/python3
"""Build six independent offline installers from the tested common OCI runtime.

No source logic is forked. Images contain one app plus common audio/drum code;
private engine paths allow the installers to coexist with one another and FX-Kit.
"""
import argparse,copy,hashlib,io,json,os,posixpath,shlex,shutil,subprocess,tarfile
from pathlib import Path
from standalone_layout import Standalone

ROOT=Path(__file__).resolve().parents[1]
VERSION=(ROOT/'VERSION').read_text().strip()
APPS=json.loads((ROOT/'apps.json').read_text())
ENGINE=shlex.split(os.environ.get('FX_KIT_BUILD_ENGINE','sudo -n /usr/lib/fx-kit/engine/docker --host unix:///run/fx-kit/docker.sock'))
CACHE=ROOT/'.cache-build/standalone';DIST=ROOT/'dist/standalone'
BASE_IMAGE='fx-kit-runtime:'+VERSION
MANUAL=ROOT/'docs/manuale-fx-kit.pdf'


def engine(*args,**kwargs):return subprocess.run([*ENGINE,*args],check=True,**kwargs)
def output(*args):return subprocess.check_output([*ENGINE,*args],text=True).strip()
def sha(path):
    with path.open('rb') as source:return hashlib.file_digest(source,'sha256').hexdigest()
def write(stage,path,text,mode=0o644):
    file=stage/path.lstrip('/');file.parent.mkdir(parents=True,exist_ok=True);file.write_text(text);file.chmod(mode)
    return file
def install(stage,source,path,mode=0o644):
    file=stage/path.lstrip('/');file.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,file);file.chmod(mode)
    return file

def base_archive():
    image_id=output('image','inspect','--format={{.Id}}',BASE_IMAGE)
    archive=CACHE/'base-rootfs.tar';stamp=CACHE/'base-image-id'
    if not archive.exists() or not stamp.exists() or stamp.read_text().strip()!=image_id:
        container=output('create','--entrypoint','/usr/bin/true',BASE_IMAGE)
        try:
            temporary=archive.with_suffix('.tar.tmp')
            with temporary.open('wb') as target:engine('export',container,stdout=target)
            temporary.replace(archive);stamp.write_text(image_id+'\n')
        finally:engine('rm',container,stdout=subprocess.DEVNULL)
    return archive,image_id

def add_bytes(tar,name,data,mode=0o644):
    member=tarfile.TarInfo(name);member.size=len(data);member.mode=mode;member.uid=member.gid=0
    tar.addfile(member,io.BytesIO(data))

def filter_rootfs(source,target,spec):
    overrides={'opt/fx-kit/runtime/'+p.name:p for p in (ROOT/'runtime').glob('*.py')}
    seen=set();drums='opt/fx-kit/apps/tonelib-kit/data/drums'
    with tarfile.open(source,'r:') as original,tarfile.open(target,'w',format=tarfile.PAX_FORMAT) as result:
        members=original.getmembers();lookup={m.name.removeprefix('./').lstrip('/'):m for m in members}
        for member in members:
            name=member.name.removeprefix('./').lstrip('/').rstrip('/')
            if not name:continue
            if name.startswith('opt/fx-kit/apps/tonelib-kit/LICENSES/'):
                renamed=copy.copy(member);renamed.name=name.replace('opt/fx-kit/apps/tonelib-kit/LICENSES','opt/fx-kit/LICENSES',1)
                result.addfile(renamed,original.extractfile(member) if member.isfile() else None)
            if name.startswith(drums+'/'):
                renamed=copy.copy(member);renamed.name=name.replace(drums,'opt/fx-kit/data/drums',1)
                result.addfile(renamed,original.extractfile(member) if member.isfile() else None)
            if not spec.keep(name) or name=='opt/fx-kit/apps.json' or name in overrides:continue
            if name in seen:continue
            seen.add(name);item=copy.copy(member);item.name=name
            if name=='usr/local/bin/ToneLib-GFX' and spec.app=='tsmega-kit':
                item.linkname='/opt/fx-kit/apps/tsmega-kit/vendor/ToneLib-GFX';result.addfile(item);continue
            if member.issym() or member.islnk():
                linked=member.linkname.removeprefix('./').lstrip('/') if member.islnk() or member.linkname.startswith('/') else posixpath.normpath(posixpath.join(posixpath.dirname(name),member.linkname))
                if member.islnk() or (linked.startswith('opt/fx-kit/apps/') and not spec.keep(linked)):
                    referent=lookup.get(linked)
                    while referent is not None and (referent.issym() or referent.islnk()):
                        linked=referent.linkname.removeprefix('./').lstrip('/') if referent.islnk() or referent.linkname.startswith('/') else posixpath.normpath(posixpath.join(posixpath.dirname(linked),referent.linkname))
                        referent=lookup.get(linked)
                    if referent is None:raise RuntimeError('Missing link target: '+name+' -> '+linked)
                    item.type=tarfile.REGTYPE;item.linkname='';item.size=referent.size
                    result.addfile(item,original.extractfile(referent));continue
            result.addfile(item,original.extractfile(member) if member.isfile() else None)
        add_bytes(result,'opt/fx-kit/apps.json',(json.dumps({spec.app:APPS[spec.app]},indent=2)+'\n').encode())
        for name,file in overrides.items():add_bytes(result,name,file.read_bytes(),file.stat().st_mode&0o777)
        # Application-local legacy tools see the very same common drum bank.
        link=tarfile.TarInfo(f'opt/fx-kit/apps/{spec.app}/data/drums');link.type=tarfile.SYMTYPE
        link.linkname='/opt/fx-kit/data/drums';link.mode=0o777;result.addfile(link)


def build_image(base,spec,base_id):
    fingerprint=hashlib.sha256((base_id+spec.app+VERSION+Path(__file__).read_text()+Path(__file__).with_name('standalone_layout.py').read_text()).encode())
    for file in sorted((ROOT/'runtime').glob('*.py')):fingerprint.update(file.name.encode()+file.read_bytes())
    key=fingerprint.hexdigest();stamp=CACHE/(spec.package+'.image.json')
    if stamp.exists():
        saved=json.loads(stamp.read_text())
        if saved.get('key')==key:
            probe=subprocess.run([*ENGINE,'image','inspect','--format={{.Id}}',spec.image],capture_output=True,text=True)
            if probe.returncode==0 and probe.stdout.strip()==saved['image_id']:return saved['image_id']
    flat=CACHE/(spec.package+'.rootfs.tar')
    print(spec.name+': selecting app, libraries and one drum bank…',flush=True)
    filter_rootfs(base,flat,spec)
    changes=['USER 1000:1000','WORKDIR /home/kit','ENTRYPOINT ["/usr/bin/python3","/opt/fx-kit/runtime/entry.py"]']
    env=['PATH=/opt/fx-kit/runtime:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin','PYTHONPATH=/opt/fx-kit/runtime','GDK_BACKEND=x11']
    if spec.app=='glzoom-kit':env+=['WINEPREFIX=/wineprefix','WINEDEBUG=-all','WINEDLLOVERRIDES=winemenubuilder.exe=d']
    changes+=['ENV '+value for value in env]
    args=['import']
    for change in changes:args+=['--change',change]
    engine(*args,str(flat),spec.image)
    flat.unlink()
    image_id=output('image','inspect','--format={{.Id}}',spec.image)
    stamp.write_text(json.dumps(dict(key=key,image_id=image_id))+'\n')
    return image_id


def build_deb(spec,image_id):
    engine('run','--rm','--network','none',spec.image,'self-test')
    archive=CACHE/(spec.package+'.image.tar');stamp=archive.with_suffix('.id')
    if not archive.exists() or not stamp.exists() or stamp.read_text().strip()!=image_id:
        temporary=archive.with_suffix('.tar.tmp')
        with temporary.open('wb') as target:engine('image','save',spec.image,stdout=target)
        temporary.replace(archive);stamp.write_text(image_id+'\n')
    stage=CACHE/(spec.package+'.stage')
    if stage.exists():shutil.rmtree(stage)
    stage.mkdir()
    base=stage/spec.base.lstrip('/');base.mkdir(parents=True)
    with tarfile.open(ROOT/'.cache-build/docker-29.9.3.tgz') as tools:
        for member in tools.getmembers():
            if member.isfile() and member.name.startswith('docker/'):
                dest=base/'engine'/Path(member.name).name;dest.parent.mkdir(exist_ok=True)
                with tools.extractfile(member) as source,dest.open('wb') as target:shutil.copyfileobj(source,target)
                dest.chmod(0o755)
    for name in ('engine-start','load-image','fx-kit.apparmor'):
        install(stage,ROOT/'packaging'/name,spec.base+'/'+name,0o644 if name.endswith('.apparmor') else 0o755)
    install(stage,ROOT/'bin/fx-kit',spec.base+'/launcher',0o755)
    write(stage,'/usr/bin/'+spec.package,spec.launcher(),0o755)
    write(stage,'/usr/lib/systemd/system/'+spec.service,spec.unit())
    write(stage,spec.base+'/daemon.json','{}\n')
    write(stage,spec.base+'/containerd.toml','version = 3\ndisabled_plugins = ["io.containerd.cri.v1.images", "io.containerd.cri.v1.runtime"]\n')
    write(stage,spec.base+'/image-name',spec.image+'\n');write(stage,spec.base+'/image-id',image_id+'\n')
    shutil.copy2(archive,base/'images.tar');write(stage,spec.base+'/images.sha256',sha(archive)+'  images.tar\n')
    info=dict(package=spec.package,version=spec.deb_version,app=spec.app,name=spec.name,image=spec.image,image_id=image_id,standalone=True,validation='Isolated dependency/self-test and GUI checks; device-specific hardware handshakes unverified.')
    write(stage,spec.base+'/build-info.json',json.dumps(info,indent=2)+'\n')
    icon=ROOT/'apps'/spec.app/APPS[spec.app]['icon'];suffix=icon.suffix
    install(stage,icon,f'/usr/share/icons/hicolor/{"scalable" if suffix==".svg" else "256x256"}/apps/{spec.package}{suffix}')
    desktop=f'''[Desktop Entry]
Type=Application
Name={spec.name} (autonomo)
Exec=/usr/bin/{spec.package}
Icon={spec.package}
Terminal=false
Categories=AudioVideo;Audio;
StartupWMClass={spec.name}
Actions=Manuale;

[Desktop Action Manuale]
Name=Manuale d’uso
Exec=xdg-open /usr/share/doc/{spec.package}/manuale-fx-kit.pdf
'''
    write(stage,f'/usr/share/applications/{spec.package}.desktop',desktop)
    install(stage,MANUAL,f'/usr/share/doc/{spec.package}/manuale-fx-kit.pdf')
    install(stage,ROOT/'README.md',f'/usr/share/doc/{spec.package}/README.md')
    size=sum(p.stat().st_size for p in stage.rglob('*') if p.is_file())//1024
    control=f'''Package: {spec.package}
Version: {spec.deb_version}
Architecture: amd64
Maintainer: Somotech <noreply@github.com>
Section: sound
Priority: optional
Installed-Size: {size}
Depends: bash, libc6 (>= 2.35), systemd, adduser, util-linux, xdg-utils
Description: {spec.name} standalone offline audio kit
 Includes its private container engine, application image, shared drum and
 looper controls, libraries and an illustrated Italian PDF manual.
 No FX-Kit runtime package or Internet connection is required for installation.
'''
    write(stage,'/DEBIAN/control',control);write(stage,'/DEBIAN/postinst',spec.postinst(),0o755);write(stage,'/DEBIAN/prerm',spec.prerm(),0o755)
    target=DIST/spec.filename
    subprocess.run(['dpkg-deb','--root-owner-group','--threads-max=4','-Zzstd','-z9','--build',str(stage),str(target)],check=True)
    result=dict(info,file=target.name,bytes=target.stat().st_size,sha256=sha(target))
    shutil.rmtree(stage)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--apps',nargs='+',choices=list(APPS),default=list(APPS))
    parser.add_argument('--rebuild-images',action='store_true',help='Recreate filtered images even when cached')
    args=parser.parse_args()
    if not MANUAL.is_file():raise SystemExit('Build docs/manuale-fx-kit.pdf first with packaging/build_manual.py.')
    CACHE.mkdir(parents=True,exist_ok=True);DIST.mkdir(parents=True,exist_ok=True)
    base,base_id=base_archive();results=[]
    manifest=DIST/'manifest.json'
    previous=json.loads(manifest.read_text()) if manifest.exists() else []
    for app in args.apps:
        spec=Standalone(app,APPS[app]['name'],VERSION)
        if args.rebuild_images:(CACHE/(spec.package+'.image.json')).unlink(missing_ok=True)
        image_id=build_image(base,spec,base_id)
        result=build_deb(spec,image_id);results.append(result)
        previous=[r for r in previous if r['app']!=app]+[result]
        manifest.write_text(json.dumps(previous,indent=2)+'\n')
        (DIST/'SHA256SUMS').write_text(''.join(r['sha256']+'  '+r['file']+'\n' for r in previous))
        print(f"READY {result['file']}: {result['bytes']/1024**2:.1f} MiB",flush=True)
    shutil.copy2(MANUAL,DIST/MANUAL.name)
    print('Standalone packages ready in '+str(DIST),flush=True)

if __name__=='__main__':main()
