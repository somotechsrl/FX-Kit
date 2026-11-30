"""Shared native editor dialog, using the existing embedded X11 viewport."""
import json,os,shutil,signal,subprocess,time
from pathlib import Path
import cairo
from gi.repository import Gtk,GLib,Gdk,GdkX11
from native_pane import NativePane,host_visual,editor_windows,call,iconify_window
from native_process import close_process


class NativeEditor:
    def __init__(self,host,root,runtime,log,notify,*,on_close=None):
        self.host=host;self.root=root;self.runtime=runtime;self.log=log;self.notify=notify
        self.auto_hide=False;self.device=None;self.profile={};self.dialog=None;self.process=None;self.pane=None;self.timer=None;self.session_file=None
        self.on_close=on_close
        self.start_pending=None;self.parked=False
        self.embedded=True;self.window_id=None;self.external_window=None;self.editor_env=None;self.present_pending=False
        self.external_visible=False
    def select(self,device,profile,*,autostart=True):
        if device==self.device:return
        self.close();self.device=device;self.profile=profile
        if autostart and profile.get('native_engine'):GLib.idle_add(lambda:self.open(automatic=True) if self.device==device else False)
    def park(self):
        self.parked=True
        self.present_pending=False
        if self.dialog:self.dialog.hide()
        if self.window_id and not self.embedded:iconify_window(self.window_id,self.editor_env);self.external_visible=False
    def open(self,*_,automatic=False):
        self.parked=False
        if not self.embedded and self.process and self.process.poll() is None:
            if not automatic:self.present_pending=True;self.present_external()
            return False
        if self.dialog:
            if not automatic:
                self.auto_hide=False
                self.dialog.get_window().shape_combine_region(None,0,0)
                self.dialog.set_opacity(1.)
                self.dialog.set_decorated(True)
                self.dialog.set_focus_on_map(True)
                self.dialog.present()
            return False
        if self.start_pending:
            if not automatic:self.auto_hide=False;self.present_pending=True
            return False
        self.auto_hide=automatic
        config=self.profile.get('native_editor')
        if not config:self.notify('Editor nativo non previsto');return False
        command=config['command']
        if not shutil.which(command[0]):self.notify('Editor nativo non disponibile');return False
        self.embedded=config.get('embedded',True)
        if not self.embedded:
            self.present_pending=not automatic
            self.start_pending=GLib.idle_add(self.start)
            return False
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
        if self.embedded and not self.dialog:return False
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
            if self.pane:self.pane.start(self.dialog)
            settings=Path(self.profile.get('engine_home',self.root/'state/native'/self.device));settings.mkdir(parents=True,exist_ok=True)
            env=dict(self.pane.env if self.pane else os.environ);env.update(self.profile['native_editor'].get('env',{}));env['FX_KIT_USER_HOME']=str(Path.home())
            self.editor_env=env
            if self.profile.get('native_engine'):env.update(HOME=str(settings),XDG_CONFIG_HOME=str(settings/'.config'))
            editor=self.profile['native_editor']
            self.process=subprocess.Popen(editor['command'],env=env,stdout=self.log,stderr=subprocess.STDOUT,
                                          start_new_session=editor.get('separate_process_group',False))
            if self.profile.get('native_engine'):
                from processor_ownership import register
                register(self.root,self.process.pid,self.profile.get('audio_editor',{}))
            if self.auto_hide and self.dialog:self.dialog.hide()
            self.session_file=self.root/'state/native'/(self.device+'.json')
            self.timer=GLib.timeout_add(150,self.tick)
        except Exception as exc:self.notify(str(exc));self.close()
        return False
    def tick(self):
        if self.embedded and not self.dialog:return False
        if self.pane and not self.parked:self.pane.tick()
        if self.process.poll() is not None:
            self.notify('Editor nativo chiuso');self.close();return False
        if self.pane and not self.pane.alive():
            self.notify('Finestra dell’editor non disponibile');self.close();return False
        if self.pane:self.window_id=self.pane.window_id
        else:
            config=self.profile['native_editor']
            for fields in editor_windows(config.get('window_title',config['title']),self.editor_env,pids=(str(self.process.pid),),allow_untitled=config.get('allow_untitled',False)):
                self.window_id=fields[0]
                if self.external_window is None:
                    self.external_window=GdkX11.X11Window.foreign_new_for_display(Gdk.Display.get_default(),int(self.window_id,16))
                    if self.parked or self.auto_hide:iconify_window(self.window_id,self.editor_env)
                break
            self.present_external()
            if self.window_id:self.external_visible='Map State: IsViewable' in call(['xwininfo','-id',self.window_id],env=self.editor_env).stdout
        if self.window_id:
            status=dict(updated=time.time(),visible=self.visible(),display=self.editor_env['DISPLAY'],xauthority=self.editor_env.get('XAUTHORITY'),window=int(self.window_id,16),pid=self.process.pid)
            temporary=self.session_file.with_suffix('.tmp');temporary.write_text(json.dumps(status));temporary.replace(self.session_file)
        return True
    def hide(self,*_):
        if self.profile.get('native_engine') and self.dialog:self.dialog.hide()
        elif self.profile.get('native_engine') and self.external_window:self.park()
        else:self.close()
    def present_external(self):
        if self.present_pending and self.window_id:
            self.auto_hide=False;self.present_pending=False
            call(['wmctrl','-ia',self.window_id],env=self.editor_env)
    def visible(self):
        return bool(self.dialog.get_visible() if self.dialog else self.external_visible)
    def close(self):
        opened=self.dialog is not None or self.process is not None
        if self.start_pending:GLib.source_remove(self.start_pending);self.start_pending=None
        if self.timer:GLib.source_remove(self.timer);self.timer=None
        if self.session_file:self.session_file.unlink(missing_ok=True);self.session_file=None
        close_process(self.process,window=self.pane.window_id if self.pane else self.window_id,
                      env=self.editor_env)
        if self.process and self.profile['native_editor'].get('separate_process_group'):
            try:os.killpg(self.process.pid,signal.SIGKILL)
            except ProcessLookupError:pass
        self.process=None
        self.external_window=None;self.window_id=None;self.editor_env=None;self.present_pending=False
        self.external_visible=False
        if self.pane:self.pane.close();self.pane=None
        if self.dialog:
            dialog=self.dialog;self.dialog=None;dialog.destroy()
        if opened and self.on_close:self.on_close()


class NativeEditors:
    """Keep device engines alive while selecting another audio route."""
    def __init__(self,*args,**kwargs):
        self.args=args;self.kwargs=kwargs;self.editors={};self.current=None
    def __getattr__(self,name):
        current=self.__dict__.get('current')
        if current is not None:return getattr(current,name)
        if name in ('device','dialog','process','pane','timer','session_file'):return None
        if name=='profile':return {}
        raise AttributeError(name)
    def select(self,device,profile,*,autostart=True):
        if self.current is not None and self.current.device==device:return
        self.park()
        editor=self.editors.get(device)
        if editor is None:
            editor=self.editors[device]=NativeEditor(*self.args,**self.kwargs)
            editor.select(device,profile,autostart=autostart)
        elif autostart and profile.get('native_engine') and editor.dialog is None:
            GLib.idle_add(lambda:editor.open(automatic=True) if self.current is editor else False)
        self.current=editor
    def park(self):
        if self.current is not None:self.current.park()
    def open(self,*args,**kwargs):
        if self.current is not None:return self.current.open(*args,**kwargs)
    def visible(self):return bool(self.current and self.current.visible())
    def close(self):
        for editor in self.editors.values():editor.close()
        self.editors.clear();self.current=None
