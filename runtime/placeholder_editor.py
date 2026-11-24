"""A configured native editor placeholder, isolated from desktop settings."""
import os,shutil,subprocess
from gi.repository import Gtk,GLib
from native_pane import NativePane,host_visual


class PlaceholderEditor(Gtk.Box):
    def __init__(self,config,host,root,runtime,log,notify,enabled=True):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.config=config;self.host=host;self.root=root;self.log=log;self.notify=notify;self.process=None;self.closed=False
        self.pane=NativePane('editor',config.get('process'),config['title'],tuple(config.get('minimum',[480,180])),root,runtime,log)
        self.pane.set_visual(host_visual(host));self.pack_start(self.pane,True,True,0)
        self.timer=GLib.timeout_add(100,self.tick)
        if enabled:GLib.idle_add(self.start)
    def start(self):
        if self.closed:return False
        try:
            command=self.config['command']
            if not shutil.which(command[0]):raise RuntimeError('Editor non disponibile: '+command[0])
            self.pane.start(self.host)
            settings=self.root/'state/placeholder-editor';settings.mkdir(parents=True,exist_ok=True)
            env=dict(self.pane.env,QT_QPA_PLATFORM='xcb',QT_AUTO_SCREEN_SCALE_FACTOR='0',QT_SCALE_FACTOR=str(self.config.get('scale',1)),XDG_CONFIG_HOME=str(settings))
            self.process=subprocess.Popen(command,env=env,stdout=self.log,stderr=subprocess.STDOUT)
        except Exception as exc:self.notify(str(exc))
        return False
    def tick(self):
        if self.closed:return False
        if self.pane.ready:self.pane.tick()
        return True
    def close(self):
        self.closed=True;GLib.source_remove(self.timer)
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:self.process.kill();self.process.wait()
        self.pane.close()
