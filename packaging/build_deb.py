#!/usr/bin/python3
"""Build the native amd64 Debian bundle (no container runtime on the target).

The compiled audio components come from the tested Ubuntu 24.04 QA image
(SooperLooper with the FX-Kit patches, Carla's corrected standalone library,
the JACK bridge helpers and the Rust engine), so the installed binaries are
exactly the ones validated by packaging/validate_audio_runtime.py. Everything
else is provided by the Ubuntu packages listed in Depends.
"""
import hashlib,json,os,shlex,shutil,subprocess,tarfile,tempfile
from pathlib import Path
from notices import install as install_notices
from versioning import package_version,runtime_image
ROOT=Path(__file__).resolve().parents[1];VERSION=package_version();IMAGE=runtime_image(VERSION)
DIST=ROOT/'dist';STAGE=ROOT/'.cache-build/deb-root'
ENGINE=shlex.split(os.environ.get('FX_KIT_BUILD_ENGINE','sudo -n docker'))
if STAGE.exists():shutil.rmtree(STAGE)
STAGE.mkdir(parents=True);DIST.mkdir(exist_ok=True)
def install(src,dest,mode=0o644):
    path=STAGE/dest.lstrip('/');path.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(ROOT/src,path);path.chmod(mode);return path
base=STAGE/'opt/fx-kit'
# Native payload extracted from the tested image.
FROM_IMAGE={
    'opt/fx-kit/':'opt/fx-kit/',
    'usr/local/bin/sooperlooper':'opt/fx-kit/bin/sooperlooper',
    'usr/lib/carla/libcarla_standalone2.so':'opt/fx-kit/lib/carla/libcarla_standalone2.so',
    'usr/share/doc/sooperlooper/':'usr/share/doc/fx-kit/sooperlooper/',
    'usr/share/doc/carla/fx-kit/':'usr/share/doc/fx-kit/carla/',
}
container=subprocess.check_output([*ENGINE,'create',IMAGE],text=True).strip()
try:
    with tempfile.TemporaryDirectory(prefix='fx-kit-image-') as work:
        archive=Path(work)/'image.tar'
        with archive.open('wb') as output:
            subprocess.run([*ENGINE,'export',container],stdout=output,check=True)
        with tarfile.open(archive) as tar:
            for member in tar.getmembers():
                for source,target in FROM_IMAGE.items():
                    if member.name==source or (source.endswith('/') and member.name.startswith(source)):
                        relative=member.name[len(source):] if source.endswith('/') else ''
                        dest=STAGE/(target+relative if source.endswith('/') else target)
                        if member.isdir():dest.mkdir(parents=True,exist_ok=True)
                        elif member.isfile():
                            dest.parent.mkdir(parents=True,exist_ok=True)
                            with tar.extractfile(member) as data,dest.open('wb') as out:shutil.copyfileobj(data,out)
                            dest.chmod(member.mode&0o755|0o644)
                        elif member.issym():
                            dest.parent.mkdir(parents=True,exist_ok=True);dest.symlink_to(member.linkname)
finally:
    subprocess.run([*ENGINE,'rm',container],stdout=subprocess.DEVNULL,check=True)
for name in ('fx-kit-engine','fx-kit-rust','sooperlooper'):
    assert (base/'bin'/name).is_file(),name
for source in ('runtime/jack_client_name.c','runtime/jack_isolated_bridge.c','runtime/loopback-bind.c'):
    (base/source).unlink(missing_ok=True)
install('target/release/fx-kit-native','/opt/fx-kit/bin/fx-kit-native',0o755)
(base/'version').write_text(VERSION+'\n')
info={'version':VERSION,'qa_image':IMAGE,'applications':{app:(ROOT/'apps'/app/'VERSION').read_text().strip() for app in json.loads((ROOT/'apps.json').read_text())},'source_origins':json.loads((ROOT/'source-origins.json').read_text()),'validation':'Rust audio runtime, private JACK integration, protocol conformance and native GTK layout checks.'}
(base/'build-info.json').write_text(json.dumps(info,indent=2)+'\n')
(DIST/'build-info.json').write_text(json.dumps(info,indent=2)+'\n')
install('bin/fx-kit','/usr/bin/fx-kit',0o755)
install('packaging/common/raise-audio-limits','/opt/fx-kit/libexec/raise-audio-limits',0o755)
install('packaging/fx-kit-desktop.apparmor','/etc/apparmor.d/fx-kit-desktop')
# Realtime ceilings for the user services that run JACK and the engine (shared with ARMHF).
limits=STAGE/'usr/lib/systemd/system/user@.service.d';limits.mkdir(parents=True)
(limits/'50-fx-kit-audio.conf').write_text('[Service]\nLimitRTPRIO=95\nLimitMEMLOCK=infinity\n')
for icon_size in (48,64,128,256,512):
    install(f'assets/icons/fx-kit-{icon_size}.png',f'/usr/share/icons/hicolor/{icon_size}x{icon_size}/apps/fx-kit.png')
install('assets/icons/fx-kit-web.svg','/usr/share/icons/hicolor/scalable/apps/fx-kit-web.svg')
folder=STAGE/'usr/share/applications/fx-kit.desktop'
folder.parent.mkdir(parents=True,exist_ok=True)
folder.write_text('[Desktop Entry]\nType=Application\nName=FX-Kit\nNoDisplay=true\nExec=/usr/bin/fx-kit folder\nIcon=fx-kit\nTerminal=false\nCategories=AudioVideo;Audio;\nStartupWMClass=fx-kit-gui\n')
install('README.md','/usr/share/doc/fx-kit/README.md')
# Licenza di FX-Kit: GPL-3.0-or-later (testo completo in LICENSE).
install('LICENSE','/usr/share/doc/fx-kit/copyright')
install_notices(STAGE/'usr/share/doc/fx-kit/licenses','amd64')
install('docs/images/fx-kit-gui-demo.png','/usr/share/doc/fx-kit/images/fx-kit-gui-demo.png')
for manual in ('manuale-fx-kit.pdf','fx-kit-manual-en.pdf'):
    install('docs/'+manual,'/usr/share/doc/fx-kit/'+manual)
# One complete installer owns the engine and both desktop launchers.
for interface in ('gui','web'):
    package='fx-kit-'+interface
    install('bin/'+package,'/usr/bin/'+package,0o755)
    desktop=STAGE/'usr/share/applications'/(package+'.desktop')
    title='GUI' if interface=='gui' else 'Web'
    icon='fx-kit-web' if interface=='web' else 'fx-kit'
    desktop.write_text('[Desktop Entry]\nType=Application\nName=FX-Kit '+title+'\nComment=Quattro loop, batteria ed effetti · '+title+'\nExec=/usr/bin/'+package+'\nIcon='+icon+'\nTerminal=false\nCategories=AudioVideo;Audio;\nStartupWMClass=fx-kit-gui\n')
control=STAGE/'DEBIAN';control.mkdir()
(control/'conffiles').write_text('/etc/apparmor.d/fx-kit-desktop\n')
size=sum(p.stat().st_size for p in STAGE.rglob('*') if p.is_file())//1024
depends=', '.join((
    'bash','libc6 (>= 2.39)','systemd','util-linux','procps',
    # Audio: JACK, ALSA bridges, loopers, effects hosts.
    'jackd2','libjack-jackd2-0','a2jmidid','zita-ajbridge','alsa-utils','libasound2t64',
    'liblo7','libsigc++-2.0-0v5','libsndfile1','libsamplerate0','librubberband2','libfftw3-double3','libxml2',
    'guitarix','carla (>= 2.5.8~)','carla (<< 2.5.9~)',
    # LV2 metadata for plug-in file parameters (e.g. the NAM model).
    'libgstreamer1.0-0','gstreamer1.0-plugins-base','gstreamer1.0-plugins-good','gstreamer1.0-libav',
    'gstreamer1.0-pulseaudio','gstreamer1.0-pipewire','gstreamer1.0-alsa',
    # Embedded plugin editors and desktop integration.
    'xserver-xephyr','xvfb','openbox','wmctrl','xauth','libglib2.0-bin','xdg-utils',
    'libgtk-4-1 (>= 4.12)','libwebkitgtk-6.0-4',
))
legacy=('fx-kit','fx-kit-gui','fx-kit-web','tsmega-kit','tonelib-kit','tlzoom-kit','sonicmaster-kit','glzoom-kit')
provides=', '.join(f'{name} (= {VERSION})' for name in ('fx-kit','fx-kit-gui','fx-kit-web'))
(control/'control').write_text(
    f'Package: fx-kit-bundle\nVersion: {VERSION}\nArchitecture: amd64\n'
    'Maintainer: Somotech <noreply@github.com>\nSection: sound\nPriority: optional\n'
    f'Installed-Size: {size}\nDepends: {depends}\nConflicts: '+', '.join(legacy)+'\n'
    'Replaces: '+', '.join(legacy)+'\n'+f'Provides: {provides}\n'
    'Description: Complete FX-Kit bundle with native engine, desktop GUI and Web launcher\n'
    ' Runs natively on the host JACK, without any container runtime.\n'
    ' Existing recordings, presets and user settings are preserved.\n')
for name in ('preinst','postinst','prerm'):install('packaging/'+name,'/DEBIAN/'+name,0o755)
bundle=DIST/f'fx-kit-bundle_{VERSION}_amd64.deb'
subprocess.run(['dpkg-deb','--root-owner-group','--threads-max=4','-Zzstd','-z9','--build',str(STAGE),str(bundle)],check=True)
digest=hashlib.file_digest(bundle.open('rb'),'sha256').hexdigest()
bundle.with_suffix('.deb.sha256').write_text(f'{digest}  {bundle.name}\n')
print(bundle)
