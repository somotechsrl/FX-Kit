"""Shared offline runtime and per-user writable kit data."""
import argparse, ctypes, fcntl, json, os, shutil, signal, subprocess, sys, time
from pathlib import Path
from units import active, stop_all

BASE=Path('/opt/fx-kit'); APPS=json.loads((BASE/'apps.json').read_text())

def prepare(app):
    source=BASE/'apps'/app
    root=Path.home()/'.local/share/fx-kit'/app/'kit'
    first=not root.exists()
    root.mkdir(parents=True,exist_ok=True)
    if first:
        previous=Path.home()/'.local/share'/app/'kit'
        for name in ('config','state','BackingTracks','presets'):
            if (previous/name).is_dir():shutil.copytree(previous/name,root/name,dirs_exist_ok=True,symlinks=True)
    # Configuration and recordings remain user-owned across package updates.
    for src in source.rglob('*'):
        rel=src.relative_to(source)
        if rel.parts[0] in ('state','log','vendor'):continue
        dest=root/rel
        if src.is_symlink():
            dest.parent.mkdir(parents=True,exist_ok=True)
            if dest.is_symlink() or dest.exists():dest.unlink()
            dest.symlink_to(src.resolve());continue
        if src.is_dir():dest.mkdir(parents=True,exist_ok=True);continue
        if not src.is_file():continue
        if rel.parts[0]=='config' and dest.exists():continue
        dest.parent.mkdir(parents=True,exist_ok=True)
        if dest.is_symlink():dest.unlink()
        if not dest.exists() or dest.read_bytes()!=src.read_bytes():shutil.copy2(src,dest)
    for name in ('state','log'):(root/name).mkdir(exist_ok=True)
    vendor=root/'vendor'
    if vendor.is_symlink():vendor.unlink()
    if not vendor.exists():vendor.symlink_to(source/'vendor',target_is_directory=True)
    if app in ('tlzoom-kit','glzoom-kit','sonicmaster-kit'):
        file=root/'config/kit.json';config=json.loads(file.read_text());config['audio_source']='ardour'
        if app=='glzoom-kit':config['osc_port']=19971
        file.write_text(json.dumps(config,indent=2)+'\n')
        file=root/'config/portable-drivers.conf'
        if file.exists():file.write_text(file.read_text().replace('POCKET_MASTER_ENABLED=1','POCKET_MASTER_ENABLED=0'))
    return root

def check():
    import gi, dbus, numpy
    gi.require_version('Gtk','3.0');gi.require_version('Gst','1.0')
    from gi.repository import Gtk,Gst
    Gst.init(None)
    for lib in ('libasound.so.2','libjack.so.0','libgtk-3.so.0','libXtst.so.6'):ctypes.CDLL(lib)
    for program in ('sooperlooper','slgui','jackdbus','jack_control','jack_lsp','zita-a2j','zita-j2a','Xephyr','openbox','xauth','xprop','xwininfo','xrandr','wmctrl','ffmpeg','wine','a2jmidid'):
        if not shutil.which(program):raise RuntimeError('Missing runtime: '+program)
    for plugin in ('appsrc','appsink','jackaudiosink','audioconvert','audioresample','vorbisdec','oggdemux'):
        if Gst.ElementFactory.find(plugin) is None:raise RuntimeError('Missing audio plugin: '+plugin)
    for app in APPS:
        root=BASE/'apps'/app
        for file in ('bin/gui.py','bin/launch.py','config/kit.json'):
            if not (root/file).is_file():raise RuntimeError(f'{app}: missing {file}')
        for file in (root/'bin').glob('*.py'):compile(file.read_bytes(),str(file),'exec')
    legacy_env=dict(os.environ,LD_LIBRARY_PATH='/opt/fx-kit/legacy/usr/lib/x86_64-linux-gnu:/opt/fx-kit/legacy/usr/lib')
    legacy=BASE/'legacy/usr/share/tlzoom-kit/kit/vendor/ToneLib-Zoom'
    result=subprocess.run(['ldd',str(legacy)],env=legacy_env,capture_output=True,text=True)
    if result.returncode or 'not found' in result.stdout:raise RuntimeError('ToneLib Zoom unresolved libraries\n'+result.stdout)
    binaries=[BASE/'apps/tonelib-kit/vendor/ToneLib-GFX',BASE/'apps/sonicmaster-kit/vendor/sonicmaster/sonicmaster']
    binaries+=list((BASE/'apps/sonicmaster-kit/vendor/sonicmaster/lib').glob('*.so'))
    for binary in binaries:
        env=dict(os.environ,LD_LIBRARY_PATH=str(BASE/'apps/sonicmaster-kit/vendor/sonicmaster/lib'))
        result=subprocess.run(['ldd',str(binary)],env=env,capture_output=True,text=True)
        if result.returncode or 'not found' in result.stdout:raise RuntimeError(str(binary)+'\n'+result.stdout+result.stderr)
    if not (BASE/'guitar-lab/Guitar Lab.exe').is_file():raise RuntimeError('Guitar Lab missing')
    subprocess.run(['wine','--version'],check=True)
    print('FX-Kit: five app payloads, native editors, Wine, GTK, MIDI and audio dependencies verified. No hardware opened.')

def folder():
    import gi
    gi.require_version('Gtk','3.0')
    from gi.repository import Gtk,GdkPixbuf
    window=Gtk.Window(title='FX-Kit');window.set_wmclass('FX-Kit','FX-Kit')
    window.set_border_width(16);window.set_resizable(False)
    grid=Gtk.Grid(column_spacing=12,row_spacing=12);window.add(grid)
    for index,(app,info) in enumerate(APPS.items()):
        button=Gtk.Button();button.set_size_request(160,122)
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8);box.set_border_width(10)
        icon=BASE/'apps'/app/info['icon']
        pixbuf=GdkPixbuf.Pixbuf.new_from_file_at_scale(str(icon),64,64,True)
        box.pack_start(Gtk.Image.new_from_pixbuf(pixbuf),False,False,0)
        box.pack_start(Gtk.Label(label=info['name']),False,False,0);button.add(box)
        def launch(_,name=app):
            # The host watcher executes this fixed application ID through the
            # same bundled launcher, without exposing a root engine socket.
            request=Path(os.environ['XDG_RUNTIME_DIR'])/'fx-kit/launch-request'
            request.write_text(name+'\n');window.destroy()
        button.connect('clicked',launch);grid.attach(button,index%3,index//3,1,1)
    window.connect('destroy',Gtk.main_quit);window.show_all();Gtk.main()

def main():
    parser=argparse.ArgumentParser();parser.add_argument('app',choices=['folder','self-test','jack-probe','jack-server',*APPS]);parser.add_argument('--prepare',action='store_true')
    args=parser.parse_args()
    if args.app in ('jack-probe','jack-server'):
        import dbus
        bus=dbus.SessionBus()
        present=bus.name_has_owner('org.jackaudio.service')
        if args.app=='jack-probe':raise SystemExit(0 if present else 3)
        if present:return
        # This persistent companion container outlives the five GUIs. Existing
        # workstation JACK servers are always reused, never restarted here.
        child=subprocess.Popen(['jackdbus','auto'])
        stopping=[False]
        def stop_jack(*_):
            stopping[0]=True
        signal.signal(signal.SIGTERM,stop_jack)
        while child.poll() is None:
            if stopping[0]:
                try:subprocess.run(['jack_control','exit'],timeout=3,check=False)
                except subprocess.TimeoutExpired:pass
                try:child.wait(timeout=3)
                except subprocess.TimeoutExpired:child.kill()
                break
            time.sleep(.1)
        raise SystemExit(child.wait())
    if args.app=='self-test':check();return
    if args.app=='folder':folder();return
    app=args.app;os.environ['FX_KIT_APP']=app
    root=prepare(app)
    if args.prepare:print(root);return
    runtime=Path(os.environ.get('XDG_RUNTIME_DIR',f'/run/user/{os.getuid()}'))/'fx-kit'
    runtime.mkdir(parents=True,exist_ok=True)
    with (runtime/'performance.lock').open('w') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError('Chiudi il kit attivo prima di aprirne un altro: condividono i controller.')
        # Keep all process ownership inside the container; sharing the host
        # session bus only gives access to JACK and desktop notifications.
        os.environ.update(FX_KIT_UNITS=str(runtime/'units'),TSMA_PYTHON=sys.executable,SMASTER_PYTHON=sys.executable)
        def interrupted(*_):raise KeyboardInterrupt
        signal.signal(signal.SIGTERM,interrupted);signal.signal(signal.SIGINT,interrupted)
        try:
            subprocess.run([sys.executable,str(root/'bin/launch.py')],check=True)
            names={'tsmega-kit':'tsma-gui','tonelib-kit':'tsma-gui','tlzoom-kit':'tlzoom-gui','sonicmaster-kit':'sonicmaster-gui','glzoom-kit':'glzoom-gui'}
            while active(names[app]):time.sleep(.5)
        finally:stop_all()

if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:pass
    except Exception as exc:
        print(str(exc),file=sys.stderr)
        if os.environ.get('DISPLAY'):subprocess.run(['notify-send','-u','critical','FX-Kit',str(exc)],check=False)
        raise SystemExit(1)
