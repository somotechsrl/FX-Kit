"""Shared native editor dialog, using the existing embedded X11 viewport."""
import json,os,shutil,signal,subprocess,time
from pathlib import Path
import cairo
from gi.repository import Gtk,GLib
from native_pane import NativePane,host_visual


class NativeEditors:
    def __init__(self,host,root,runtime,log,notify,*,on_close=None):
        self.host=host;self.root=root;self.runtime=runtime;self.log=log;self.notify=notify
        self.auto_hide=False;self.device=None;self.profile={};self.dialog=None;self.process=None;self.pane=None;self.timer=None;self.session_file=None
        self.on_close=on_close
        self.start_pending=None
    def select(self,device,profile,*,autostart=True):
        if device==self.device:return
        self.close();self.device=device;self.profile=profile
        if autostart and profile.get('native_engine'):GLib.idle_add(lambda:self.open(automatic=True) if self.device==device else False)
    def open(self,*_,automatic=False):
        if self.dialog:
            if not automatic:
                self.auto_hide=False
                self.dialog.get_window().shape_combine_region(None,0,0)
                self.dialog.set_opacity(1.)
                self.dialog.set_decorated(True)
                self.dialog.set_focus_on_map(True)
                self.dialog.present()
            return False
        self.auto_hide=automatic
        config=self.profile.get('native_editor')
        if not config:self.notify('Editor nativo non previsto');return False
        command=config['command']
        if not shutil.which(command[0]):self.notify('Editor nativo non disponibile');return False
        self.dialog=Gtk.Dialog(title=config['title'],transient_for=self.host,destroy_with_parent=True)
        if automatic:
            self.dialog.set_decorated(False)
            self.dialog.set_skip_taskbar_hint(True)
            self.dialog.set_opacity(0.)
            self.dialog.set_focus_on_map(False)
        self.dialog.add_button('Chiudi',Gtk.ResponseType.CLOSE);self.dialog.set_default_size(1050,650)
        self.dialog.connect('response',self.hide);self.dialog.connect('delete-event',lambda *_:(self.hide(),True)[1])
        self.pane=NativePane(config.get('pane_kind','editor'),config.get('process'),config.get('window_title',config['title']),tuple(config.get('minimum',[848,350])),self.root,self.runtime,self.log,allow_untitled=config.get('allow_untitled',False))
        self.pane.set_visual(host_visual(self.dialog));self.dialog.get_content_area().pack_start(self.pane,True,True,0)
        if automatic:
            # Xephyr needs a mapped parent, including on X11 without compositing.
            self.dialog.realize()
            self.dialog.get_window().shape_combine_region(cairo.Region(),0,0)
        self.dialog.show_all();self.start_pending=GLib.idle_add(self.start)
        return False
    def start(self):
        self.start_pending=None
        if not self.dialog:return False
        try:
            process_name=self.profile['native_editor'].get('process')
            if self.profile.get('native_engine') and process_name and not self.profile.get('parallel_native'):
                existing=subprocess.run(['pgrep','-x',process_name],capture_output=True,text=True)
                if existing.stdout.strip():raise RuntimeError('Chiudi l’editor esterno prima di avviare quello del kit')
            if self.profile.get('native_engine'):
                from jack_graph import JackGraph
                graph=JackGraph('FXKit_NativeCheck')
                try:ports=graph.read()
                finally:graph.close()
                if any(port in ports for port in self.profile.get('audio_editor',{}).get('inputs',[])):
                    raise RuntimeError('Le porte audio dell’editor sono già in uso')
            self.pane.start(self.dialog)
            settings=Path(self.profile.get('engine_home',self.root/'state/native'/self.device));settings.mkdir(parents=True,exist_ok=True)
            env=dict(self.pane.env);env.update(self.profile['native_editor'].get('env',{}));env['FX_KIT_USER_HOME']=str(Path.home())
            if self.profile.get('native_engine'):env.update(HOME=str(settings),XDG_CONFIG_HOME=str(settings/'.config'))
            editor=self.profile['native_editor']
            self.process=subprocess.Popen(editor['command'],env=env,stdout=self.log,stderr=subprocess.STDOUT,
                                          start_new_session=editor.get('separate_process_group',False))
            if self.auto_hide:self.dialog.hide()
            self.session_file=self.root/'state/native'/(self.device+'.json')
            self.timer=GLib.timeout_add(150,self.tick)
        except Exception as exc:self.notify(str(exc));self.close()
        return False
    def tick(self):
        if not self.dialog:return False
        self.pane.tick()
        if self.process.poll() is not None:
            self.notify('Editor nativo chiuso');self.close();return False
        if not self.pane.alive():
            self.notify('Finestra dell’editor non disponibile');self.close();return False
        if self.pane.window_id:
            status=dict(updated=time.time(),visible=self.dialog.get_visible(),display=self.pane.env['DISPLAY'],xauthority=self.pane.env['XAUTHORITY'],window=int(self.pane.window_id,16),pid=self.process.pid)
            temporary=self.session_file.with_suffix('.tmp');temporary.write_text(json.dumps(status));temporary.replace(self.session_file)
        return True
    def hide(self,*_):
        if self.profile.get('native_engine') and self.dialog:self.dialog.hide()
        else:self.close()
    def visible(self):return bool(self.dialog and self.dialog.get_visible())
    def close(self):
        if self.start_pending:GLib.source_remove(self.start_pending);self.start_pending=None
        if self.timer:GLib.source_remove(self.timer);self.timer=None
        if self.session_file:self.session_file.unlink(missing_ok=True);self.session_file=None
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:self.process.wait(timeout=4)
            except subprocess.TimeoutExpired:self.process.kill();self.process.wait()
        if self.process and self.profile['native_editor'].get('separate_process_group'):
            try:os.killpg(self.process.pid,signal.SIGKILL)
            except ProcessLookupError:pass
        self.process=None
        if self.pane:self.pane.close();self.pane=None
        if self.dialog:
            dialog=self.dialog;self.dialog=None;dialog.destroy()
            if self.on_close:self.on_close()
