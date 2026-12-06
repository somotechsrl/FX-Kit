"""Per-loop power controls and the shared effects panel in a separate window."""
import socket
import time
from pathlib import Path
from gi.repository import Gtk, GObject
from button_size import compact_button
from effect_editor import EffectEditor
from effect_panel import EffectPanel
from multi_loop import context_socket
from native_editors import NativeEditors
from post_fx_engine import DeferredBackend, PostFxRouting


class PostFxEditor(EffectEditor):
    def __init__(self,owner,config):
        self.owner=owner
        super().__init__(config,owner.runtime,self.command,owner.status,
                         context=owner.rack.device+'-editor',initial_device=owner.device)
        self.suspended=True

    def make_backend(self,profile):
        factory=super().make_backend
        return DeferredBackend(lambda:factory(profile))

    def save_device(self,device,profile):
        self.owner.select_device(device)

    def command(self,_,action):
        import json
        shorthand={'record_play':'patch-next','patch_previous':'patch-previous',
                   'overdub':'effect-next','effect_previous':'effect-previous','pause':'toggle'}
        if not self.owner.power.get_active() or len(self.pending)>=16:return
        self.pending.append(json.loads(action)['command'] if action.startswith('{') else shorthand[action])

    def open_native(self,*_):
        if self.native_available():
            if self.parameter_popup:self.parameter_popup.destroy();self.parameter_popup=None
            self.owner.editor.open()

    def native_available(self):
        return self.owner.power.get_active() and super().native_available()

    def poll(self,selected):
        self.suspended=(not self.owner.power.get_active() or self.suspended)
        EffectPanel.poll(self,selected)


class PostFxControls(Gtk.Box, PostFxRouting):
    def __init__(self,host,root,runtime,log,status,config,rack):
        super().__init__(spacing=3)
        self.host=host;self.root=root;self.runtime=runtime;self.log=log;self.status=status;self.rack=rack
        self.home=root/'state/native'/rack.device
        self.profiles=self.engine_profiles(config['effect_control']['devices'])
        self.config={**config,'effect_control':{'default_device':'carla','devices':self.profiles,'interface':'panel'}}
        try:device=(self.home/'engine').read_text().strip()
        except OSError:device='carla'
        self.device=device if device in self.profiles else 'carla'
        self.popup=None;self.panel=None;self.graph=None;self.route=None;self.retiring=None
        self.bypass_deadline=None
        self.rack.state_path(root).unlink(missing_ok=True)
        self.power,self.edit=self.add_buttons(self)
        self.power.set_tooltip_text(self.power_tooltip(False))
        self.edit.set_sensitive(False)
        self.editor=NativeEditors(host,root,runtime,log,status.notify)
        self.power.connect('toggled',self.toggle)
        self.edit.connect('clicked',self.open_panel)
        self.path=runtime/context_socket(config,rack.device)
        self.path.unlink(missing_ok=True)
        self.socket=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
        self.socket.bind(str(self.path));self.socket.setblocking(False);self.path.chmod(0o600)


    def add_buttons(self,box):
        power=compact_button(Gtk.ToggleButton(label='POST FX'))
        power.get_style_context().add_class('post-fx-compact')
        power.get_accessible().set_name(f'{self.rack.title} · Post FX On/Off')
        edit=compact_button(Gtk.Button(label='⋯'))
        edit.get_style_context().add_class('post-fx-compact')
        edit.set_tooltip_text('Apri pannello Post FX')
        edit.get_accessible().set_name(f'{self.rack.title} · Apri Post FX')
        box.pack_start(power,False,False,0);box.pack_start(edit,False,False,0)
        return power,edit

    def routing_controls(self):
        box=Gtk.Box(spacing=3);power,edit=self.add_buttons(box)
        flags=GObject.BindingFlags
        self.power.bind_property('active',power,'active',flags.BIDIRECTIONAL|flags.SYNC_CREATE)
        self.power.bind_property('tooltip-text',power,'tooltip-text',flags.SYNC_CREATE)
        self.edit.bind_property('sensitive',edit,'sensitive',flags.SYNC_CREATE)
        edit.connect('clicked',self.open_panel)
        return box

    def show_panel(self):
        if self.popup:return
        self.popup=Gtk.Window(title=f'{self.rack.title} · Post FX',transient_for=self.host,destroy_with_parent=True)
        self.popup.set_default_size(860,300)
        self.popup.connect('delete-event',self.hide_panel)
        self.panel=PostFxEditor(self,self.config)
        self.select_native()
        scroll=Gtk.ScrolledWindow();scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.panel);self.popup.add(scroll)

    def open_panel(self,*_):
        if not self.power.get_active():return
        self.show_panel();self.popup.show_all();self.popup.present()

    def hide_panel(self,*_):
        self.popup.hide()
        return True


    def stop_engine(self):
        self.bypass_deadline=None
        self.clear_route();self.editor.close()
        if self.panel:
            self.retiring=self.panel.future or self.retiring
            self.panel.close();self.popup.destroy();self.panel=None;self.popup=None

    def toggle(self,button):
        active=button.get_active()
        button.set_tooltip_text(self.power_tooltip(active))
        self.edit.set_sensitive(active)
        if active:
            if self.bypass_deadline is not None:self.route=None
            self.bypass_deadline=None
            self.show_panel()
        elif self.route is not None:
            self.rack.state_path(self.root).unlink(missing_ok=True)
            if self.popup:self.popup.hide()
            self.bypass_deadline=time.monotonic()+1.5
        else:self.stop_engine()

    def power_tooltip(self,active):
        return 'Post FX '+('On' if active else 'Off')


    def select_device(self,device):
        self.clear_route();self.editor.park()
        self.device=device
        self.home.mkdir(parents=True,exist_ok=True)
        (self.home/'engine').write_text(device+'\n')
        self.select_native()
        self.panel.suspended=True

    def select_native(self):
        key=self.rack.device if self.device=='carla' else self.rack.device+'-'+self.device
        self.editor.select(key,self.profiles[self.device],autostart=False)

    def start_engine(self):
        profile=self.profiles[self.device]
        self.select_native()
        if profile.get('native_engine'):
            if self.device=='gfx':
                if not Path(profile['native_editor']['env']['LD_PRELOAD']).is_file():
                    raise OSError('Supporto JACK per ToneLib GFX non disponibile')
                self.panel.backend.prepare()
            self.editor.open(automatic=True)
            if self.editor.dialog is None:raise RuntimeError('Editor Post FX non disponibile')
        self.panel.suspended=False
        self.panel.native_button.set_sensitive(self.panel.native_available())

    def poll(self):
        while True:
            try:message=self.socket.recv(128)
            except BlockingIOError:break
            if message==b'post-fx-toggle':self.power.set_active(not self.power.get_active())
        if self.bypass_deadline is not None:
            if self.direct_ready() or time.monotonic()>=self.bypass_deadline:self.stop_engine()
            return
        if not self.panel:return
        try:
            if self.power.get_active():
                if self.retiring is not None and not self.retiring.done():return
                self.retiring=None
                if self.panel.suspended:self.start_engine()
                elif self.profiles[self.device].get('native_engine') and self.editor.dialog is None:
                    self.power.set_active(False);return
            self.panel.poll(None)
            if self.power.get_active() and not self.panel.suspended:self.publish_route()
        except (OSError,RuntimeError,ValueError) as exc:
            self.status.notify(str(exc));self.power.set_active(False)


    def close(self):
        self.stop_engine();self.socket.close();self.path.unlink(missing_ok=True)
