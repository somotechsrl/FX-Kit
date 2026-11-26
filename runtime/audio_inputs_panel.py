"""Direct JACK capture buttons; no Ardour control connection or MIDI mixer worker."""
import json,os,socket
from pathlib import Path
from gi.repository import Gtk,GLib,Pango
from context_controls import ContextToggleButton,set_action_context
from tonelib_inputs import graph,available_inputs,selected_direct_input
import device_settings


class InputsPanel(Gtk.Box):
    def __init__(self,responsive=False,status_message=None,config=None,runtime=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.get_style_context().add_class('sonic-mixer')
        self.status_message=status_message;self.closed=False;self.context_active=True
        self.input_candidate=None;self.choices=[];self.buttons=[];self.key=None;self.syncing=False
        self.flow=Gtk.Grid(column_homogeneous=True,row_homogeneous=True,column_spacing=6,row_spacing=4)
        self.pack_start(self.flow,True,False,0)
        self.command_socket=None;self.command_path=None
        if config is not None and runtime is not None:
            from multi_loop import context_socket
            self.command_path=Path(runtime)/context_socket(config,'mixer');self.command_path.parent.mkdir(parents=True,exist_ok=True)
            self.command_path.unlink(missing_ok=True);self.command_socket=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
            self.command_socket.bind(str(self.command_path));self.command_path.chmod(0o600);self.command_socket.setblocking(False)
        self.refresh();self.timer=GLib.timeout_add(300,self.poll)
    def notice(self,text):
        if self.status_message:self.status_message.notify(text)
    def refresh(self):
        try:choices=available_inputs(graph(),selected_direct_input())
        except (OSError,ValueError):choices=[]
        self.choices=[(tuple(ports),name) for name,ports in choices]
        key=tuple(self.choices)
        if key!=self.key:
            for child in self.flow.get_children():self.flow.remove(child)
            self.buttons=[]
            for ports,name in self.choices:
                button=ContextToggleButton(label=name);button.set_context_active(self.context_active)
                button.get_style_context().add_class('standard-toggle');button.get_style_context().add_class('tonelib-solo')
                button.set_hexpand(True);button.set_size_request(-1,28);button.get_child().set_max_width_chars(24);button.get_child().set_ellipsize(Pango.EllipsizeMode.END)
                button.get_accessible().set_name('Ingresso '+name);button.set_tooltip_text('Ingresso JACK · '+' / '.join(ports))
                button.connect('toggled',self.choose,ports)
                self.flow.attach(button,len(self.buttons)%2,len(self.buttons)//2,1,1);self.buttons.append(button)
            self.flow.show_all();self.key=key
        selected=tuple(selected_direct_input());self.syncing=True
        try:
            for button,(ports,_) in zip(self.buttons,self.choices):
                button.set_active(ports==selected)
                style=button.get_style_context()
                style.add_class('input-candidate') if ports==self.input_candidate else style.remove_class('input-candidate')
        finally:self.syncing=False
    def choose(self,button,ports):
        if self.syncing:return
        self.input_candidate=ports
        if button.get_active():device_settings.save(direct_input=list(ports))
        elif tuple(selected_direct_input())==ports:device_settings.save(direct_input=[])
        self.refresh()
    def input_action(self,action):
        if not self.context_active or not self.choices:return
        keys=[ports for ports,_ in self.choices];current=self.input_candidate or tuple(selected_direct_input())
        index=keys.index(current) if current in keys else None
        if action in ('input-next','input-previous'):
            step=1 if action=='input-next' else -1;index=((index+step)%len(keys)) if index is not None else (0 if step>0 else len(keys)-1)
            self.input_candidate=keys[index]
        elif action=='solo-toggle':
            choice=keys[index if index is not None else 0]
            device_settings.save(direct_input=[] if tuple(selected_direct_input())==choice else list(choice));self.input_candidate=choice
        self.refresh()
    def set_context_active(self,active):
        self.context_active=bool(active);set_action_context(self.buttons,active)
    def poll(self):
        if self.closed:return False
        if self.command_socket:
            try:
                for _ in range(16):
                    action=self.command_socket.recv(2048).decode()
                    if action.startswith('mixer:'):self.input_action(action.partition(':')[2])
            except BlockingIOError:pass
            except (OSError,ValueError) as exc:self.notice(str(exc))
        self.refresh();return True
    def close(self):
        if self.closed:return
        self.closed=True;GLib.source_remove(self.timer)
        if self.command_socket:self.command_socket.close();self.command_path.unlink(missing_ok=True)
