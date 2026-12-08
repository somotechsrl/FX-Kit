"""Shared offline runtime and per-user writable kit data."""
import argparse, ctypes, fcntl, json, os, shutil, signal, subprocess, sys, time
from pathlib import Path
from units import active, stop_all
from tonelib_inputs import ARDOUR_TRACK
from app_resources import BASE, APPS, application_data_home


def prepare(app):
    source=BASE/'apps'/app
    root=application_data_home()/app/'kit'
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
        driver_code = rel.parts[:3]==('config','Jack','Drivers.d') and (
            src.suffix in ('.py','.c') or src.name in ('Monitor','tsmega-midi','PocketMaster'))
        if rel.parts[0]=='config' and dest.exists() and not driver_code:continue
        dest.parent.mkdir(parents=True,exist_ok=True)
        if dest.is_symlink():dest.unlink()
        if not dest.exists() or dest.read_bytes()!=src.read_bytes():shutil.copy2(src,dest)
    for link in (root/'bin').glob('*.py'):
        if link.is_symlink() and Path(link.readlink()).name in ('setlist_panel.py', 'scene_program.py', 'looper_scenes.py', 'midimix.py', 'midimix_panel.py', 'midimix_setup.py', 'audio_inputs_panel.py'):link.unlink()
    for name in ('state','log'):(root/name).mkdir(exist_ok=True)
    vendor=root/'vendor'
    if vendor.is_symlink():vendor.unlink()
    if not vendor.exists():vendor.symlink_to(source/'vendor',target_is_directory=True)
    file=root/'config/kit.json';config=json.loads(file.read_text())
    config['ardour_track']=ARDOUR_TRACK
    config.pop('show_setlists',None)
    # Keep the existing kit ID and recordings when upgrading Triple to Quad.
    defaults=json.loads((source/'config/kit.json').read_text())
    for key in ('instances','looper_columns','primary_client','instance_prefix','stop_drums','ardour_return_only','chocolate_contexts','chocolate_bindings','chocolate_hold_bindings','effect_control','placeholder_editor','looper_post_fx','direct_pre_monitor','jack_probe','clock_transport','pedal_input','midi_transport','desktop_editors'):
        if key in defaults:config[key]=defaults[key]
    if app=='tsmega-kit':config['audio_source']='tsmega'
    if app in ('tlzoom-kit','sonicmaster-kit'):
        config['audio_source']='pocket' if app=='sonicmaster-kit' else 'jack'
        portable=root/'config/portable-drivers.conf'
        if portable.exists():portable.write_text(portable.read_text().replace('POCKET_MASTER_ENABLED=1','POCKET_MASTER_ENABLED=0'))
    file.write_text(json.dumps(config,indent=2)+'\n')
    return root

def check():
    import gi,importlib
    gi.require_foreign("cairo")
    gi.require_version('Gtk','3.0');gi.require_version('Gst','1.0')
    for module in ('dbus','numpy','gi.repository.Gtk'):importlib.import_module(module)
    from gi.repository import Gst
    Gst.init(None)
    for lib in ('libasound.so.2','libjack.so.0','libgtk-3.so.0','libXtst.so.6'):ctypes.CDLL(lib)
    ctypes.CDLL(str(BASE/'runtime/output_gain.so'))
    programs=('carla','sooperlooper','systemd-run','systemctl','jackdbus','jack_control','jack_lsp','zita-a2j','zita-j2a','Xephyr','openbox','xauth','xprop','xwininfo','xrandr','wmctrl','ffmpeg','a2jmidid')
    programs+=tuple(info['editor_command'][0] for info in APPS.values() if info.get('editor_command'))
    for program in programs:
        if not shutil.which(program):raise RuntimeError('Missing runtime: '+program)
    for plugin in ('appsrc','appsink','jackaudiosink','jackaudiosrc','pulsesink','pulsesrc','pipewiresink','pipewiresrc','alsasink','alsasrc','audioconvert','audioresample','vorbisdec','oggdemux'):
        if Gst.ElementFactory.find(plugin) is None:raise RuntimeError('Missing audio plugin: '+plugin)
    for source in (BASE/'runtime').glob('*.py'):compile(source.read_bytes(),str(source),'exec')
    for app in APPS:
        root=BASE/'apps'/app
        editor=json.loads((root/'config/kit.json').read_text()).get('placeholder_editor',{})
        if editor and not shutil.which(editor['command'][0]):raise RuntimeError('Missing placeholder editor: '+editor['command'][0])
        for file in ('bin/gui.py','bin/launch.py','config/kit.json'):
            if not (root/file).is_file():raise RuntimeError(f'{app}: missing {file}')
        for file in (root/'bin').glob('*.py'):compile(file.read_bytes(),str(file),'exec')
    binaries=[Path(shutil.which(info['editor_command'][0])) for info in APPS.values() if info.get('editor_command')]
    for app in ('tsmega-kit','tonelib-kit'):
        if app in APPS:binaries.append(BASE/'apps'/app/'vendor/ToneLib-GFX')
    if 'sonicmaster-kit' in APPS:
        binaries.append(BASE/'apps/sonicmaster-kit/vendor/sonicmaster/sonicmaster')
        binaries+=list((BASE/'apps/sonicmaster-kit/vendor/sonicmaster/lib').glob('*.so'))
    for binary in binaries:
        env=dict(os.environ,LD_LIBRARY_PATH=str(BASE/'apps/sonicmaster-kit/vendor/sonicmaster/lib'))
        result=subprocess.run(['ldd',str(binary)],env=env,capture_output=True,text=True)
        if result.returncode or 'not found' in result.stdout:raise RuntimeError(str(binary)+'\n'+result.stdout+result.stderr)
    profiles=json.loads((BASE/'apps'/next(iter(APPS))/'config/kit.json').read_text()).get('effect_control',{}).get('devices',{})
    for profile in profiles.values():
        native=profile.get('native_editor')
        if native and not shutil.which(native['command'][0]):raise RuntimeError('Missing native editor: '+native['command'][0])
    for binary in (BASE/'native/ToneLib-GFX',BASE/'native/sonicmaster/sonicmaster',BASE/'legacy/ToneLib-Zoom'):
        if not binary.is_file():continue
        env=dict(os.environ)
        if binary.parent.name=='legacy':env['LD_LIBRARY_PATH']=str(BASE/'legacy/usr/lib/x86_64-linux-gnu')+':'+str(BASE/'legacy/usr/lib')
        result=subprocess.run(['ldd',str(binary)],env=env,capture_output=True,text=True)
        if result.returncode or 'not found' in result.stdout:raise RuntimeError(str(binary)+'\n'+result.stdout+result.stderr)
    from synthetic_drums import library
    library()
    print('FX-Kit: '+', '.join(info['name'] for info in APPS.values())+'; app payloads, GTK, drum assets, MIDI and audio dependencies verified. No hardware opened.')


def session_directory():
    runtime=Path(os.environ.get('XDG_RUNTIME_DIR',f'/run/user/{os.getuid()}'))/'fx-kit'
    runtime.mkdir(parents=True,exist_ok=True)
    return runtime


def folder():
    import gi
    gi.require_version('Gtk','3.0')
    from gi.repository import Gtk,GdkPixbuf,GLib
    runtime=session_directory();buttons=[];pending_until=0
    def refresh():
        nonlocal pending_until
        busy=False
        with (runtime/'performance.lock').open('a') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:busy=True
        if busy:pending_until=0
        enabled=not busy and time.monotonic()>=pending_until
        for button in buttons:button.set_sensitive(enabled)
        return True
    window=Gtk.Window(title='FX-Kit');window.set_wmclass('FX-Kit','FX-Kit')
    window.set_border_width(16);window.set_resizable(False)
    grid=Gtk.Grid(column_spacing=12,row_spacing=12);window.add(grid)
    for index,(app,info) in enumerate(APPS.items()):
        button=Gtk.Button();button.set_size_request(160,122)
        buttons.append(button)
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8);box.set_border_width(10)
        icon=BASE/'apps'/app/info['icon']
        pixbuf=GdkPixbuf.Pixbuf.new_from_file_at_scale(str(icon),64,64,True)
        box.pack_start(Gtk.Image.new_from_pixbuf(pixbuf),False,False,0)
        box.pack_start(Gtk.Label(label=info['name']),False,False,0);button.add(box)
        def launch(_,name=app):
            nonlocal pending_until
            # The host watcher executes this fixed application ID through the
            # same bundled launcher, without exposing a root engine socket.
            request=runtime/'launch-request'
            request.write_text(name+'\n')
            pending_until=time.monotonic()+3
            refresh()
        button.connect('clicked',launch);grid.attach(button,index%3,index//3,1,1)
    window.connect('destroy',Gtk.main_quit);window.show_all();refresh()
    timer=GLib.timeout_add(200,refresh)
    try:Gtk.main()
    finally:GLib.source_remove(timer)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('app',choices=['folder','web','self-test','jack-probe','jack-server',*APPS]);parser.add_argument('--prepare',action='store_true')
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
    api_server=args.app=='web'
    if api_server:
        os.environ['FX_KIT_HTTP']='1'
        os.environ['FX_KIT_WEB_MANIFEST']=str(session_directory()/'web.json')
        args.app=next(iter(APPS))
    if args.app=='folder':args.app=next(iter(APPS))
    app=args.app;os.environ['FX_KIT_APP']=app
    root=prepare(app)
    os.environ['FX_KIT_ROOT']=str(root)
    os.environ['FX_KIT_MULTI_LOOP']='1'
    os.environ['FX_KIT_AUDIO_SOURCE']=json.loads((root/'config/kit.json').read_text()).get('audio_source','ardour')
    if args.prepare:print(root);return
    os.environ['PYTHONPATH']=os.pathsep.join((str(root/'bin'),str(BASE/'runtime')))
    runtime=session_directory()
    with (runtime/'performance.lock').open('w') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError('Chiudi il kit attivo prima di aprirne un altro: condividono i controller.')
        # Keep all process ownership inside the container; sharing the host
        # session bus only gives access to JACK and desktop notifications.
        os.environ.update(FX_KIT_UNITS=str(runtime/'units'),TSMA_PYTHON=sys.executable,SMASTER_PYTHON=sys.executable)
        def interrupted(*_):raise KeyboardInterrupt
        signal.signal(signal.SIGTERM,interrupted);signal.signal(signal.SIGINT,interrupted)
        def start_units():
            from units import start
            start(['--unit=fx-kit-output',sys.executable,str(BASE/'runtime/output_service.py')])
            subprocess.run([sys.executable,str(root/'bin/launch.py')],check=True)

        if api_server:
            from engine_server import main as serve
            serve(start_units, stop_all)
        else:
            try:
                start_units()
                while active(APPS[app]['gui_state'].removesuffix('.json')):time.sleep(.5)
            finally:stop_all()

if __name__=='__main__':
    try:
        if directory:=os.environ.get('FX_KIT_ISOLATED_JACK'):
            from jack_isolated import private
            with private(Path(directory)):
                main()
        else:
            main()
    except KeyboardInterrupt:pass
    except Exception as exc:
        print(str(exc),file=sys.stderr)
        if os.environ.get('DISPLAY'):subprocess.run(['notify-send','-u','critical','FX-Kit',str(exc)],check=False)
        raise SystemExit(1)
