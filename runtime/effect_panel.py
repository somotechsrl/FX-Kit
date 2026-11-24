"""Shared editor controls and command endpoint, configured by backend parameters."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import socket
import time
from gi.repository import Gtk, Pango
from multi_loop import context_socket
from zoom_control import ZoomControl

BACKENDS={'zoom-g-series':ZoomControl}


class EffectPanel(Gtk.Box):
    def __init__(self,config,runtime,command_for,status):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=3)
        self.get_style_context().add_class('effect-controls')
        self.command_for=command_for;self.status=status;self.closed=False
        self.backend=BACKENDS[config['effect_control']['backend']](config['effect_control'])
        self.path=runtime/context_socket(config,'editor')
        self.path.unlink(missing_ok=True)
        self.socket=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
        self.socket.bind(str(self.path));self.path.chmod(0o600);self.socket.setblocking(False)
        self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='FX-Kit effects')
        self.pending=deque();self.future=None;self.next_refresh=0;self.state={};self.buttons={}
        self.patch=Gtk.Label(label='Patch —',xalign=0);self.effect=Gtk.Label(label='Effetto —',xalign=0)
        for label in (self.patch,self.effect):
            label.set_ellipsize(Pango.EllipsizeMode.END);label.set_width_chars(28)
            label.set_selectable(True);self.pack_start(label,False,False,0)
        row=Gtk.Box(spacing=4);self.control_row=row
        for label,action,role in (('A · Patch ↓','record_play','transport-play'),
                                  ('A lungo · ↑','patch_previous','context-switch'),
                                  ('B · Effetto','overdub','transport-pause'),('C · On/Off','pause','transport-stop')):
            button=Gtk.Button(label=label);button.get_style_context().add_class(role)
            button.connect('clicked',lambda _,a=action:command_for('editor',a))
            row.pack_start(button,True,True,0);self.buttons[action]=button
        self.pack_start(row,False,False,0)
        self.info=Gtk.Button(label='i');self.info.set_tooltip_text('Comandi Chocolate e dati completi della selezione')
        self.info.get_accessible().set_name('Informazioni sul controllo effetti')
        self.info.connect('clicked',self.details)
        row.pack_start(self.info,False,False,0)
        self.render({})
    def details(self,button):
        popup=Gtk.Popover.new(button)
        text=Gtk.Label(label=self.describe()+'\nA breve: patch giù · A lungo (0,8 s): patch su\nB: effetto successivo, in rotazione · C: On/Off\nD: cambia contesto',xalign=0)
        text.set_line_wrap(True);text.set_max_width_chars(38);text.set_selectable(True)
        text.set_margin_top(10);text.set_margin_bottom(10);text.set_margin_start(10);text.set_margin_end(10)
        popup.add(text);popup.show_all();popup.popup()
    def describe(self):
        state=self.state
        if not state:return 'Nessuna selezione Zoom disponibile'
        return (f'Patch {state["patch_number"]}/{state["patch_count"]} · {state["patch_name"]}\n'
                f'Effetto {state["effect_number"]}/{state["effect_count"]} · {state["effect_name"]} · '+('On' if state['enabled'] else 'Off'))
    def render(self,state):
        self.state=state
        lines=self.describe().split('\n') if state else ['Patch —','Effetto —']
        for label,text in zip((self.patch,self.effect),lines):label.set_text(text);label.set_tooltip_text(text)
        for button in self.buttons.values():button.set_sensitive(bool(state))
    def poll(self,selected):
        if self.closed:return
        while True:
            try:command=self.socket.recv(512).decode()
            except BlockingIOError:break
            except (ValueError,OSError):break
            if command.startswith('editor:') and len(self.pending)<16:self.pending.append(command.partition(':')[2])
        if self.future and self.future.done():
            future=self.future;self.future=None
            try:
                state=future.result();self.render(state)
                if self.running_action:self.status.notify('Zoom · '+self.describe().replace('\n',' · '))
            except Exception as exc:
                self.render({})
                if self.running_action or selected=='editor':self.status.notify(str(exc))
        if not self.future and (self.pending or selected=='editor' and time.monotonic()>=self.next_refresh):
            self.running_action=self.pending.popleft() if self.pending else None
            self.future=self.executor.submit(self.execute,self.running_action)
            self.next_refresh=time.monotonic()+1
    def execute(self,action):
        try:return self.backend.execute(action)
        except Exception:
            self.backend.close();raise
    def close(self):
        self.closed=True;self.socket.close();self.path.unlink(missing_ok=True)
        if self.future and not self.future.done():self.future.add_done_callback(lambda _:self.backend.close())
        else:self.backend.close()
        self.executor.shutdown(wait=False,cancel_futures=True)
