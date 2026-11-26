"""Shared editor controls and command endpoint, configured by backend parameters."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import socket
import json
import time
import os
from pathlib import Path
import device_settings
from gi.repository import Gtk, Pango
from multi_loop import context_socket
from zoom_control import ZoomControl
from pocket_control import PocketControl
from guitarix_control import GuitarixControl
from gfx_control import GfxControl
from carla_control import CarlaControl
from app_resources import editor_interface
from context_controls import ContextButton,set_action_context

BACKENDS={'zoom-g-series':ZoomControl,'pocket-master':PocketControl,'guitarix':GuitarixControl,'tonelib-gfx':GfxControl,'carla':CarlaControl}


class NoEffects:
    def execute(self,action=None):return {}
    def close(self):pass


BACKENDS['none']=NoEffects


class EffectPanel(Gtk.Box):
    def __init__(self,config,runtime,command_for,status):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=3)
        self.get_style_context().add_class('effect-controls')
        control=config['effect_control']
        self.profiles=control.get('devices',{})
        self.device_file=device_settings.settings_path()
        self.device_id=device_settings.load().get('device',control.get('default_device','zoom'))
        if self.device_id=='none' and 'carla' in self.profiles:self.device_id='carla';device_settings.save(device='carla',audio_source='mixer')
        if self.profiles and self.device_id not in self.profiles:self.device_id=control.get('default_device',next(iter(self.profiles)))
        self.pending_device=None
        active=self.profiles.get(self.device_id,control)
        self.label=active.get('label','Zoom')
        self.custom=editor_interface(config)=='panel'
        self.command_for=command_for;self.status=status;self.closed=False
        self.backend=self.make_backend(active)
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
        row=Gtk.Box(spacing=4);row.set_halign(Gtk.Align.START);self.control_row=row
        for label,action,role in (('A · Patch ↓','record_play','transport-play'),
                                  ('A lungo · ↑','patch_previous','context-switch'),
                                  ('B · Effetto','overdub','transport-pause'),('C · On/Off','pause','transport-stop')):
            button=ContextButton(label=label);button.get_style_context().add_class(role)
            button.connect('clicked',lambda _,a=action:command_for('editor',a))
            row.pack_start(button,False,False,0);self.buttons[action]=button
        from compact_fields import dock_controls
        dock_controls(self,row)
        self.info=Gtk.Button(label='i');self.info.set_tooltip_text('Comandi Chocolate e dati completi della selezione')
        self.info.get_accessible().set_name('Informazioni sul controllo effetti')
        self.info.connect('clicked',self.details)
        row.pack_start(self.info,False,False,0)
        self.render({})
    def make_backend(self,profile):
        return NoEffects() if profile['backend']=='none' else BACKENDS[profile['backend']](profile)
    def choose_device(self,device):
        if device not in self.profiles or device==self.device_id and self.pending_device is None:return
        self.pending_device=device;self.pending.clear()
        self.render({})
    def apply_device(self):
        device=self.pending_device;profile=self.profiles[device]
        backend=self.make_backend(profile)
        self.backend.close();self.backend=backend
        self.device_id=device;self.label=profile.get('label',device);self.pending_device=None
        self.pending.clear()
        device_settings.save(device=device,audio_source='auto' if profile.get('audio_mode')=='usb' else 'mixer')
        self.next_refresh=0;self.render({})
        self.status.notify(self.label+' · selezionato')
    def details(self,button):
        popup=Gtk.Popover.new(button)
        text=Gtk.Label(label=self.describe()+'\nA breve: patch giù · A lungo (0,8 s): patch su\nB: effetto successivo, in rotazione · C: On/Off\nD breve: avanti · D lungo: indietro',xalign=0)
        text.set_line_wrap(True);text.set_max_width_chars(38);text.set_selectable(True)
        text.set_margin_top(10);text.set_margin_bottom(10);text.set_margin_start(10);text.set_margin_end(10)
        popup.add(text);popup.show_all();popup.popup()
    def describe(self):
        state=self.state
        if not state:return 'Nessuna selezione disponibile'
        return (f'Patch {state["patch_number"]}/{state["patch_count"]} · {state["patch_name"]}\n'
                f'Effetto {state["effect_number"]}/{state["effect_count"]} · {state["effect_name"]} · '+('On' if state['enabled'] else 'Off'))
    def render(self,state):
        self.state=state
        lines=self.describe().split('\n') if state else ['Patch —','Effetto —']
        for label,text in zip((self.patch,self.effect),lines):label.set_text(text);label.set_tooltip_text(text)
        for button in self.buttons.values():button.set_sensitive(bool(state))
        if state:
            for action in ('record_play','patch_previous'):self.buttons[action].set_sensitive(state['patch_count']>1)
            for action in ('overdub','pause'):self.buttons[action].set_sensitive(state['effect_count']>0)
            selected=next((e for e in state.get('effects',[]) if e['slot']==state.get('effect_slot')),None)
            if selected and not selected.get('toggle_available',True):self.buttons['pause'].set_sensitive(False)
    def poll(self,selected):
        if self.closed:return
        set_action_context(self.buttons.values(),selected=='editor')
        while True:
            try:command=self.socket.recv(65536).decode()
            except BlockingIOError:break
            except (ValueError,OSError):break
            if self.pending_device is not None or self.device_id=='none':continue
            if len(self.pending)>=16:continue
            if command.startswith('editor:'):self.pending.append(command.partition(':')[2])
            elif command.startswith('{'):
                try:data=json.loads(command)
                except ValueError:continue
                if data.get('action')=='editor-control' and isinstance(data.get('command'),dict):self.pending.append(data['command'])
        if self.future and self.future.done():
            future=self.future;self.future=None
            try:
                state=future.result()
                if self.pending_device is None:self.render(state)
                if self.running_action and self.pending_device is None:
                    op=self.running_action.get('op','') if isinstance(self.running_action,dict) else self.running_action
                    text=f'Patch {state["patch_number"]:03d} · {state["patch_name"]}' if op.startswith('patch') else state['effect_name']+' · '+('On' if state['enabled'] else 'Off')
                    self.status.notify(self.label+' · '+('Parametri aggiornati' if op=='set-parameters' else text))
            except Exception as exc:
                self.render({})
                if self.pending_device is None and (self.running_action or selected=='editor'):self.status.notify(str(exc))
        if self.pending_device is not None and self.future is None:
            self.apply_device()
        if self.device_id=='none' and self.profiles:return
        if not self.future and not getattr(self,'suspended',False) and (self.pending or not getattr(self,'suspended',False) and (self.custom or selected=='editor') and time.monotonic()>=self.next_refresh):
            self.running_action=self.pending.popleft() if self.pending else None
            self.future=self.executor.submit(self.execute,self.running_action)
            self.next_refresh=time.monotonic()+1
    def execute(self,action):
        try:return self.backend.execute(action)
        except OSError:
            getattr(self.backend,'reset',self.backend.close)();raise
    def close(self):
        self.closed=True;self.socket.close();self.path.unlink(missing_ok=True)
        if self.future and not self.future.done():self.future.add_done_callback(lambda _:self.backend.close())
        else:self.backend.close()
        self.executor.shutdown(wait=False,cancel_futures=True)
