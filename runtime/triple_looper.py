"""Three independent SooperLooper engines with the common drum/sync panel."""
import json, os, signal, socket, subprocess, sys, time
from pathlib import Path
from app_resources import application_root, app_icon, APPS, application_id
from drums_config import RUNTIME, STATUS, LOOPER_SOCKET
from multi_loop import Selection, instance, LooperPedals
from tonelib_inputs import tonelib_inputs, input_routes, load_controls, save_controls
from jack_graph import JackGraph

ROOT=application_root()
CONFIG=json.loads((ROOT/'config/kit.json').read_text())


def route_plan(graph,config,controls):
    inputs=tonelib_inputs(graph,config['ardour_track'],controls)
    wanted=set();owned_in=set();owned_out=set()
    clients=[instance(config,i)['config']['jack_client'] for i in range(1,config.get('instances',4)+1)]
    for client in clients:
        for channel in (1,2):
            target=f'{client}:common_in_{channel}';owned_in.add(target)
            for source in inputs[channel-1]:
                if source.partition(':')[0] not in clients and source.partition(':')[0]!= 'TripleLooper_Drums':wanted.add((source,target))
            source=f'{client}:common_out_{channel}';owned_out.add(source)
    for name,data in graph.items():
        if name.startswith('TripleLooper_Drums:') and data['output']:owned_out.add(name)
    for source in owned_out:
        channel=2 if source.endswith(('_2','_FR')) else 1
        # Discover Ardour's actual JACK client name (including version suffix).
        destinations=[name for name in graph if name.endswith(f':FX-Kit/audio_in {channel}')]
        for dest in destinations:wanted.add((source,dest))
    wanted={(a,b) for a,b in wanted if a in graph and b in graph}
    existing={(source,dest) for dest in owned_in if dest in graph for source in graph[dest]['connections']}
    existing|={(source,dest) for source in owned_out if source in graph for dest in graph[source]['connections']}
    return wanted-existing,existing-wanted


class Window:
    def __init__(self,workers=True,native=True):
        import gi
        gi.require_version('Gtk','3.0');gi.require_version('GdkX11','3.0')
        from gi.repository import Gtk, GLib, Gdk
        from drums_bar import DrumsBar
        from section_style import ModuleFrame
        from native_pane import host_visual
        from looper_panel import LooperBank
        from window_layout import content_geometry
        self.Gtk=Gtk;self.GLib=GLib;self.closed=False
        self.count=CONFIG['instances'];self.selection=Selection(self.count);self.children=[];self.graph=None;self.seq=None;self.source=None;self.scan=0
        self.pedals=LooperPedals(self.selection,self.command,self.command_for,'Quad Looper Chocolate')
        self.run_workers=workers;self.native=native;self.ready=False;self.native_children=[];self.panes=[];self.starting=0;self.native_retry=0;self.native_poll_at=0
        RUNTIME.mkdir(parents=True,exist_ok=True)
        for name in ('state','log'):(ROOT/name).mkdir(exist_ok=True)
        self.log=(ROOT/'log/triple-looper.log').open('a')
        self.control=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
        LOOPER_SOCKET.unlink(missing_ok=True);self.control.bind(str(LOOPER_SOCKET));LOOPER_SOCKET.chmod(0o600)
        self.control.setblocking(False)
        self.watch=GLib.io_add_watch(self.control,GLib.IO_IN,self.receive)
        self.window=Gtk.Window(title=APPS[application_id()]['name']);self.window.set_wmclass(application_id(),APPS[application_id()]['name'])
        self.window.set_icon_from_file(str(app_icon()))
        self.visual=host_visual(self.window) if native else None
        self.details={};self.compact_panels=[]
        display=Gdk.Display.get_default()
        monitor=display.get_monitor_at_point(*display.get_default_seat().get_pointer().get_position()[1:])
        monitor=monitor or display.get_primary_monitor() or display.get_monitor(0)
        work=monitor.get_workarea();area=(work.x,work.y,work.width,work.height)
        geometry=content_geometry(980,780,area)
        self.window.set_default_size(geometry['width'],geometry['height'])
        self.window.move(geometry['x'],geometry['y'])
        self.fit_width=geometry['width'];self.fit_area=area;self.refit_queued=False
        self.window.connect('destroy',lambda *_:self.close())
        self.outer=outer=Gtk.ScrolledWindow();outer.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC);self.window.add(outer)
        self.body=box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4);box.set_border_width(6);outer.add(box)
        self.drums=DrumsBar(responsive=True)
        self.drums.player.save()
        box.pack_start(ModuleFrame('Batteria · Sync condiviso','drums',self.drums),False,False,0)
        from midimix_panel import MidimixPanel
        self.midimix=MidimixPanel(responsive=True)
        box.pack_start(ModuleFrame('Ingressi Ardour · MIDImix','mixer',self.midimix),False,False,0)
        self.looper_bank=LooperBank(self.count,self.command_for,self.show_details)
        box.pack_start(self.looper_bank,False,False,0)
        self.selected=self.looper_bank.selected;self.looper_grid=self.looper_bank.flow
        self.panels=self.looper_bank.panels;self.compact_panels=self.looper_bank.widgets
        if workers:
            for number in range(1,self.count+1):
                env=dict(os.environ,FX_KIT_LOOPER_INSTANCE=str(number))
                self.children.append(subprocess.Popen([sys.executable,str(Path(__file__).with_name('looper_service.py'))],env=env,stdout=self.log,stderr=subprocess.STDOUT,start_new_session=True))
        self.timer=GLib.timeout_add(100,self.tick)
        self.window.show_all();self.tick()
        self.fit_pending=GLib.timeout_add(500,self.fit_window)

    def fit_window(self):
        # Only fit once at startup. Subsequent user resizing must stay in place.
        if not self.closed:
            width=self.window.get_size().width
            height=self.body.get_preferred_height_for_width(max(1,width-16))[1]
            from window_layout import content_geometry
            geometry=content_geometry(width,height,self.fit_area)
            self.window.resize(geometry['width'],geometry['height'])
        return False

    def show_details(self,number):
        if not self.native:return
        if number in self.details:
            self.details[number][0].present();return
        from native_pane import looper_details
        dialog,pane=looper_details(self.window,f'SooperLooper {number} · Parametri',f'looper-{number}',ROOT,RUNTIME,self.log)
        self.details[number]=(dialog,pane);self.panes.append(pane)
        dialog.show_all()

    def start_interfaces(self,states):
        if not self.native or self.closed:return
        now=time.monotonic()
        if now<self.native_retry:return
        try:
            for number,(dialog,pane) in self.details.items():
                if not states[number-1].get('ready'):continue
                if not pane.ready:
                    pane.start(dialog)
                    env=dict(pane.env)
                    lock=ROOT/'vendor/slgui-lock.so'
                    if lock.exists():env['GTK_MODULES']=str(lock)
                    command=['slgui','-N','-n','-H','127.0.0.1','-P',str(instance(CONFIG,number)['config']['osc_port']),'-X','0:0']
                    child=subprocess.Popen(command,env=env,stdout=self.log,stderr=subprocess.STDOUT)
                    self.native_children.append(child)
            for pane in self.panes:
                if pane.ready:pane.tick()
        except Exception as exc:
            self.drums.status.set_text(f'Interfaccia SooperLooper: {exc}')
            print('Interfaccia SooperLooper:',exc,file=self.log,flush=True)
            self.native_retry=now+2

    def command_for(self,number,action):
        self.selection.dispatch(f'select:{number}');self.command(action)

    def command(self,text):
        try:
            for number,action in self.selection.dispatch(text):
                self.control.sendto(action.encode(),str(RUNTIME/instance(CONFIG,number)['socket']))
        except (OSError,ValueError) as exc:self.drums.status.set_text(str(exc))
        self.render_selection()

    def render_selection(self):self.looper_bank.render_selection(self.selection.selected)

    def receive(self,*_):
        try:self.command(self.control.recv(4096).decode())
        except (OSError,ValueError):pass
        return True

    def tick(self):
        if self.closed:return False
        states=[]
        for number,(_,_,label) in enumerate(self.panels,1):
            try:
                state=json.loads((RUNTIME/instance(CONFIG,number)['status']).read_text())
                if time.time()-state.get('updated',0)>3:state['ready']=False
            except (OSError,ValueError):state={'ready':False}
            states.append(state)
            self.compact_panels[number-1].update(state)
        self.ready=all(s.get('ready') for s in states)
        tmp=STATUS.with_suffix('.tmp');tmp.write_text(json.dumps(dict(ready=all(s['ready'] for s in states),engine_pid=[s.get('engine_pid') for s in states],selected=self.selection.selected)));tmp.replace(STATUS)
        (RUNTIME/'triple-looper-gui.json').write_text(json.dumps(dict(ready=True,pid=os.getpid())))
        self.render_selection();self.drums.update_progress()
        if time.monotonic()>=self.native_poll_at:
            self.start_interfaces(states);self.native_poll_at=time.monotonic()+.5
        if not self.run_workers:return True
        try:
            if self.graph is None:self.graph=JackGraph('TripleLooper_Routing')
            if not self.graph.alive:self.graph.close();self.graph=None;return True
            graph=self.graph.read()
            connect,disconnect=route_plan(graph,CONFIG,load_controls())
            for fn,edges in ((self.graph.lib.jack_disconnect,disconnect),(self.graph.lib.jack_connect,connect)):
                for source,target in edges:fn(self.graph.client,source.encode(),target.encode())
            self.midi()
        except (OSError,ValueError) as exc:self.drums.status.set_text(str(exc))
        return True

    def midi(self):self.pedals.poll()

    def close(self):
        if self.closed:return
        self.closed=True;self.GLib.source_remove(self.timer);self.GLib.source_remove(self.watch)
        # Close original UIs before their engines and private displays.
        for child in self.native_children:
            if child.poll() is None:child.terminate()
        for child in self.native_children:
            try:child.wait(timeout=3)
            except subprocess.TimeoutExpired:child.kill();child.wait()
        # Save while engines and drum clock still exist, then let Kit shut down.
        for child in self.children:
            if child.poll() is None:child.terminate()
        deadline=time.monotonic()+5
        for child in self.children:
            try:child.wait(timeout=max(.1,deadline-time.monotonic()))
            except subprocess.TimeoutExpired:child.kill();child.wait()
        self.drums.close();self.midimix.close()
        for pane in self.panes:pane.close()
        for dialog,_ in self.details.values():dialog.destroy()
        self.pedals.close()
        if self.graph:self.graph.close()
        self.control.close();LOOPER_SOCKET.unlink(missing_ok=True);STATUS.unlink(missing_ok=True)
        (RUNTIME/'triple-looper-gui.json').unlink(missing_ok=True)
        self.log.close()
        if self.Gtk.main_level():self.Gtk.main_quit()


def main():
    import gi
    gi.require_version('Gtk','3.0')
    from gi.repository import Gtk,GLib
    from units import start
    if Path(sys.argv[0]).stem=='launch':
        if subprocess.run(['jack_control','status'],stdout=subprocess.DEVNULL).returncode:
            subprocess.run(['jack_control','ds','dummy','dps','rate',str(CONFIG['sample_rate']),'dps','period',str(CONFIG['buffer_size']),'start'],check=True)
        start(['--unit=triple-looper-gui','--working-directory='+str(ROOT),sys.executable,str(ROOT/'bin/gui.py')]);return
    window=Window()
    for sig in (signal.SIGTERM,signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT,sig,lambda: (window.window.destroy(),False)[1])
    Gtk.main()
