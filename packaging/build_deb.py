#!/usr/bin/python3
"""Build one offline Debian installer from the tested OCI image."""
import hashlib,json,os,shlex,shutil,subprocess,tarfile
from pathlib import Path
from versioning import package_version,runtime_image
ROOT=Path(__file__).resolve().parents[1];VERSION=package_version();IMAGE=runtime_image(VERSION)
DIST=ROOT/'dist';STAGE=ROOT/'.cache-build/deb-root'
ENGINE=shlex.split(os.environ.get('FX_KIT_BUILD_ENGINE','sudo -n docker'))
if STAGE.exists():shutil.rmtree(STAGE)
STAGE.mkdir(parents=True);DIST.mkdir(exist_ok=True)
def install(src,dest,mode=0o644):
    path=STAGE/dest.lstrip('/');path.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(ROOT/src,path);path.chmod(mode);return path
base=STAGE/'usr/lib/fx-kit';base.mkdir(parents=True)
archive=ROOT/'.cache-build/docker-29.9.3.tgz'
with tarfile.open(archive) as tar:
    for member in tar.getmembers():
        if member.isfile() and member.name.startswith('docker/'):
            dest=base/'engine'/Path(member.name).name;dest.parent.mkdir(exist_ok=True)
            with tar.extractfile(member) as source,dest.open('wb') as output:shutil.copyfileobj(source,output)
            dest.chmod(0o755)
install('bin/fx-kit','/usr/bin/fx-kit',0o755)
install('runtime/local_client.py','/usr/lib/fx-kit/local_client.py')
install('runtime/i18n.py','/usr/lib/fx-kit/i18n.py')
for language in ('it','en'):
    install(f'runtime/locales/{language}.json',f'/usr/lib/fx-kit/locales/{language}.json')
install('packaging/host_plugins.py','/usr/lib/fx-kit/host_plugins.py',0o755)
install('packaging/load-image','/usr/lib/fx-kit/load-image',0o755)
install('packaging/engine-start','/usr/lib/fx-kit/engine-start',0o755)
install('packaging/fx-kit.apparmor','/usr/lib/fx-kit/fx-kit.apparmor')
install('packaging/fx-kit-engine.service','/usr/lib/systemd/system/fx-kit-engine.service')
(base/'daemon.json').write_text('{}\n')
(base/'image-name').write_text(IMAGE+'\n')
(base/'version').write_text(VERSION+'\n')
(base/'containerd.toml').write_text('version = 3\ndisabled_plugins = ["io.containerd.cri.v1.images", "io.containerd.cri.v1.runtime"]\n')
subprocess.run(['cc','-O2','-Wall','-Wextra','-static',str(ROOT/'packaging/create-bridge.c'),'-o',str(base/'create-bridge')],check=True)
image=ROOT/'.cache-build/images.tar'
image_id=subprocess.check_output([*ENGINE,'image','inspect','--format={{.Id}}',IMAGE],text=True).strip()
info={'version':VERSION,'image':image_id,'docker_static_version':'29.9.3','docker_archive_sha256':hashlib.file_digest(archive.open('rb'),'sha256').hexdigest(),'applications':{app:(ROOT/'apps'/app/'VERSION').read_text().strip() for app in json.loads((ROOT/'apps.json').read_text())},'source_origins':json.loads((ROOT/'source-origins.json').read_text()),'validation':'Dependency and GUI checks; native USB MIDI effect controllers.'}
stamp=ROOT/'.cache-build/image-id.txt'
if not image.exists() or not stamp.exists() or stamp.read_text().strip()!=image_id:
    temporary=image.with_suffix('.tar.tmp')
    with temporary.open('wb') as output:
        subprocess.run([*ENGINE,'image','save',IMAGE],stdout=output,check=True)
    temporary.replace(image);stamp.write_text(image_id+'\n')
# The build engine may report an OCI index digest as .Id; the private
# classic image store identifies the same image by its config digest.
with tarfile.open(image) as tar:
    manifests=json.load(tar.extractfile('manifest.json'))
    manifest=next(m for m in manifests if IMAGE in (m.get('RepoTags') or []))
    runtime_id='sha256:'+hashlib.sha256(tar.extractfile(manifest['Config']).read()).hexdigest()
(base/'image-id').write_text(runtime_id+'\n')
info['runtime_image']=runtime_id
(base/'build-info.json').write_text(json.dumps(info,indent=2)+'\n')
(DIST/'build-info.json').write_text(json.dumps(info,indent=2)+'\n')
shutil.copy2(image,base/'images.tar')
digest=hashlib.file_digest(image.open('rb'),'sha256').hexdigest()
(base/'images.sha256').write_text(digest+'  images.tar\n')
apps=json.loads((ROOT/'apps.json').read_text())
for icon_size in (48,64,128,256,512):
    install(f'assets/icons/fx-kit-{icon_size}.png',f'/usr/share/icons/hicolor/{icon_size}x{icon_size}/apps/fx-kit.png')
install('assets/icons/fx-kit-web.svg','/usr/share/icons/hicolor/scalable/apps/fx-kit-web.svg')
folder=STAGE/'usr/share/applications/fx-kit.desktop'
folder.parent.mkdir(parents=True,exist_ok=True)
folder.write_text('[Desktop Entry]\nType=Application\nName=FX-Kit\nNoDisplay=true\nExec=/usr/bin/fx-kit folder\nIcon=fx-kit\nTerminal=false\nCategories=AudioVideo;Audio;\nStartupWMClass=FX-Kit\n')
install('README.md','/usr/share/doc/fx-kit/README.md')
install('docs/images/fx-kit-gui-demo.png','/usr/share/doc/fx-kit/images/fx-kit-gui-demo.png')
install('docs/manuale-fx-kit.pdf','/usr/share/doc/fx-kit/manuale-fx-kit.pdf')
control=STAGE/'DEBIAN';control.mkdir()
size=sum(p.stat().st_size for p in STAGE.rglob('*') if p.is_file())//1024
(control/'control').write_text(f'Package: fx-kit\nVersion: {VERSION}\nArchitecture: amd64\nMaintainer: Somotech <noreply@github.com>\nSection: sound\nPriority: optional\nInstalled-Size: {size}\nDepends: bash, python3, libc6 (>= 2.35), systemd, adduser, util-linux\nConflicts: tsmega-kit, tonelib-kit, tlzoom-kit, sonicmaster-kit, glzoom-kit\nReplaces: tsmega-kit, tonelib-kit, tlzoom-kit, sonicmaster-kit, glzoom-kit\nDescription: Audio kits with a shared offline container runtime\n Zoom, Pocket Master, Guitarix, ToneLib GFX or Carla with four loopers.\n Includes the container engine, native editors and audio runtime.\n Existing Ardour sessions, configuration and presets remain user-owned.\n')
for name in ('postinst','prerm'):install('packaging/'+name,'/DEBIAN/'+name,0o755)
target=DIST/f'fx-kit_{VERSION}_amd64.deb'
subprocess.run(['dpkg-deb','--root-owner-group','--threads-max=4','-Zzstd','-z9','--build',str(STAGE),str(target)],check=True)
packages=[target]
frontend_dependencies={
    'gui': 'python3-gi, gir1.2-gtk-3.0, gir1.2-webkit2-4.1',
    'web': 'xdg-utils',
}
for interface in ('gui','web'):
    package='fx-kit-'+interface
    stage=ROOT/'.cache-build'/('deb-'+interface);stage.mkdir(parents=True,exist_ok=True)
    if stage.exists():shutil.rmtree(stage)
    binary=stage/'usr/bin'/package;binary.parent.mkdir(parents=True)
    shutil.copy2(ROOT/'bin'/package,binary);binary.chmod(0o755)
    desktop=stage/'usr/share/applications'/(package+'.desktop');desktop.parent.mkdir(parents=True)
    title='GUI' if interface=='gui' else 'Web'
    icon='fx-kit-web' if interface=='web' else 'fx-kit'
    desktop.write_text(f'[Desktop Entry]\nType=Application\nName=FX-Kit {title}\nComment=Quattro loop, batteria ed effetti · {title}\nExec=/usr/bin/{package}\nIcon={icon}\nTerminal=false\nCategories=AudioVideo;Audio;\nStartupWMClass=FX-Kit\n')
    control=stage/'DEBIAN';control.mkdir()
    depends=f'fx-kit (= {VERSION}), {frontend_dependencies[interface]}'
    size=sum(p.stat().st_size for p in stage.rglob('*') if p.is_file())//1024
    (control/'control').write_text(f'Package: {package}\nVersion: {VERSION}\nArchitecture: amd64\nMaintainer: Somotech <noreply@github.com>\nSection: sound\nPriority: optional\nInstalled-Size: {size}\nDepends: {depends}\nDescription: FX-Kit {title} frontend for the shared local audio engine\n Desktop launcher for the {title} interface.\n Recordings, effects and settings use the shared FX-Kit runtime.\n')
    output=DIST/f'{package}_{VERSION}_amd64.deb'
    subprocess.run(['dpkg-deb','--root-owner-group','--build',str(stage),str(output)],check=True)
    packages.append(output)
    for path in (binary,desktop):
        destination=STAGE/path.relative_to(stage)
        destination.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(path,destination)

# Reuse the exact runtime payload and maintainer scripts from the split package.
# Build it first so the two formats remain independently installable.
control_file=STAGE/'DEBIAN/control'
fields=control_file.read_text().split('Description:',1)[0].splitlines()
for index,field in enumerate(fields):
    key,value=field.split(': ',1)
    if key=='Package':value='fx-kit-bundle'
    elif key=='Installed-Size':value=str(sum(p.stat().st_size for p in STAGE.rglob('*') if p.is_file())//1024)
    elif key=='Depends':value+=', '+', '.join(frontend_dependencies.values())
    elif key in ('Conflicts','Replaces'):value+=', fx-kit, fx-kit-gui, fx-kit-web'
    fields[index]=f'{key}: {value}'
fields.append('Provides: '+', '.join(f'{name} (= {VERSION})' for name in ('fx-kit','fx-kit-gui','fx-kit-web')))
fields.extend([
    'Description: Complete FX-Kit bundle with local engine, desktop GUI and Web launcher',
    ' Includes the shared offline audio runtime and both desktop launchers.',
])
control_file.write_text('\n'.join(fields)+'\n')
bundle=DIST/f'fx-kit-bundle_{VERSION}_amd64.deb'
subprocess.run(['dpkg-deb','--root-owner-group','--threads-max=4','-Zzstd','-z9','--build',str(STAGE),str(bundle)],check=True)
packages.append(bundle)
(DIST/'SHA256SUMS').write_text(''.join(hashlib.file_digest(p.open('rb'),'sha256').hexdigest()+'  '+p.name+'\n' for p in packages))
for package in packages:print(package)
