#!/usr/bin/python3
"""One native host window containing the two applications on a private X display."""
import fcntl,json,os,re,signal,subprocess,time
from pathlib import Path
# Xephyr's parent and the embedded windows require X11 window IDs. Select
# XWayland before GTK initializes, including when launched directly or by systemd.
os.environ['GDK_BACKEND']='x11'
import gi
gi.require_version('Gtk','3.0');gi.require_version('GdkX11','3.0')
from gi.repository import Gtk,Gdk,GdkX11,GLib,Pango
from window_layout import load_geometry,save_geometry,fit_geometry
from midimix_panel import MidimixPanel
from native_pane import NativePane,normal_tonelib_window,host_visual,looper_details
from looper_panel import LooperBank
from section_style import ModuleFrame
from app_resources import APPS, application_id, application_root, app_icon
from drums_config import RUNTIME, STATUS
from multi_loop import instance
from gfx_header import GfxHeader
APP=application_id();INFO=APPS[APP];ROOT=application_root()
CONFIG=json.loads((ROOT/'config/kit.json').read_text())
STATE=RUNTIME/INFO['gui_state']
WINDOW_SETTINGS=Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/APP/'window.json'

def call(args,env=None,check=False):
 return subprocess.run(args,env=env,check=check,capture_output=True,text=True,timeout=5)

def connection_indicator(text):
 button=Gtk.Button(label=text)
 button.set_focus_on_click(False);button.set_valign(Gtk.Align.CENTER)
 button.get_style_context().add_class('tsma-bank')
 label=button.get_child();label.set_max_width_chars(48);label.set_ellipsize(Pango.EllipsizeMode.END)
 return button


def connection_details(kind,status):
 connected=status.get('editor_connected' if kind=='zoom' else 'chocolate_connected',False)
 rows=[('Collegamento MIDI','Collegato' if connected else 'Non collegato')]
 ports=status.get('midi_ports' if kind=='zoom' else 'chocolate_ports',[])
 for port in ports:
  rows.append(('Dispositivo',port.get('name','Zoom' if kind=='zoom' else 'Chocolate')))
  if port.get('port_name'):rows.append(('Porta MIDI',port['port_name']))
 if kind=='zoom' and status.get('audio_source')=='ardour':
  rows.append(('Audio USB Zoom','Disattivato: solo controllo MIDI'))
  selected=status.get('selected_input')
  if selected:rows.append(('Ingresso del looper',selected.partition(':')[2]))
  rows.append(('Audio da Ardour','Pronto' if status.get('audio_ready') else 'In attesa di un ingresso'))
 elif kind=='zoom':
  rows.append(('Audio','Pronto' if status.get('audio_ready') else 'Non disponibile'))
  device=status.get('device') or {}
  if device.get('device'):rows.append(('Interfaccia audio',device['device']))
  if device.get('rate'):rows.append(('Frequenza USB',f'{device["rate"]:,} Hz'.replace(',','.')))
  if not status.get('audio_ready') and status.get('message'):rows.append(('Dettagli',status['message']))
 return rows


def monitor_area():
 display=Gdk.Display.get_default();screen=Gdk.Screen.get_default()
 monitor=None
 # On first conversion preserve the monitor where ToneLib was placed.
 pids=call(['pgrep','-x',INFO['editor_process']]).stdout.split() if INFO['editor_process'] else []
 for line in call(['wmctrl','-lpG']).stdout.splitlines():
  fields=line.split(None,8)
  if len(fields)>=8 and fields[2] in pids:
   monitor=display.get_monitor_at_point(int(fields[3])+int(fields[5])//2,int(fields[4])+int(fields[6])//2);break
 if monitor is None:
  _,x,y=display.get_default_seat().get_pointer().get_position()
  monitor=display.get_monitor_at_point(x,y)
 if monitor is None:monitor=display.get_primary_monitor() or display.get_monitor(0)
 rect=monitor.get_workarea()
 return rect.x,rect.y,rect.width,rect.height

class Container(GfxHeader):
 def __init__(self):
  self.server=self.wm=None;self.keyboard_focus=None;self.env=None;self.ready=False;self.closed=False;self.last=None;self.peer=None
  self.looper_window=None;self.looper_min=(848,187);self.tone_min=(848,300)
  self.log=(ROOT/'log/gui.log').open('a')
  x,y,w,h=monitor_area();width=min(1506,w-80);height=min(920,h-130)
  self.geometry={'x':x+(w-width)//2,'y':y+12,'width':width,'height':height}
  saved=load_geometry(WINDOW_SETTINGS)
  if saved is not None:
   display=Gdk.Display.get_default();areas=[]
   for i in range(display.get_n_monitors()):
    rect=display.get_monitor(i).get_workarea();areas.append((rect.x,rect.y,rect.width,rect.height))
   self.geometry=fit_geometry(saved,areas,(x,y,w,h))
  width=self.geometry['width'];height=self.geometry['height']
  self.window=Gtk.Window(title=INFO['name'])
  self.window.get_style_context().add_class('tsma-shell')
  visual=host_visual(self.window)
  self.window.set_wmclass(APP,INFO['name'])
  self.window.set_icon_from_file(str(app_icon()))
  self.window.set_default_size(width,height);self.window.set_size_request(848,600)
  header=Gtk.HeaderBar(title=INFO['name'],show_close_button=True)
  self.window.set_titlebar(header)
  self.tone_window=None;self.editor_window=None
  self.bank_monitor=self.effect_names=None
  if APP in ('tsmega-kit','tonelib-kit'):
   from effect_bank import EffectBankMonitor
   from effect_names import EffectNameReader
   self.bank_monitor=EffectBankMonitor(ROOT/'config/pedals.conf');self.effect_names=EffectNameReader(self.log)
  indicators=Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,spacing=12)
  indicators.set_margin_start(6)
  self.bank_display=connection_indicator('Zoom · collegamento USB…')
  self.chocolate_status=connection_indicator('Chocolate · in attesa USB')
  self.status_heights=Gtk.SizeGroup(mode=Gtk.SizeGroupMode.BOTH)
  for button,kind in ((self.bank_display,'zoom'),(self.chocolate_status,'chocolate')):
   self.status_heights.add_widget(button)
   button.connect('clicked',self.connection_popup,kind)
   indicators.pack_start(button,False,False,0)
  header.pack_start(indicators)
  self.bank_status=None;self.update_bank()
  style=Gtk.CssProvider()
  style.load_from_data(b'headerbar {background:#202225;color:#f7f7f7;} headerbar .title, headerbar button {color:#f7f7f7;} headerbar button.tsma-bank {background:#30383b;font-weight:bold;} headerbar .tsma-bank {padding:6px 10px; border-radius:4px; margin:0; font-weight:bold;} headerbar .tsma-bank.effect-on {background:#21633e;} headerbar button.tsma-bank.effect-off {background:#44484b;color:#d0d0d0;} window.tsma-shell decoration {border:3px solid #52606d; border-radius:8px;}')
  Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),style,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
  self.window.move(self.geometry['x'],self.geometry['y'])
  self.editor_pane=NativePane('editor',INFO['editor_process'],INFO['window_title'],(848,300),ROOT,RUNTIME,self.log)
  self.looper_dialog,self.looper_pane=looper_details(self.window,'SooperLooper · Parametri','looper',ROOT,RUNTIME,self.log)
  self.panes=[self.editor_pane,self.looper_pane]
  self.details={1:(self.looper_dialog,self.looper_pane)};self.native_children=[]
  for pane in self.panes:pane.set_visual(visual)
  self.area=self.editor_pane
  editor_content=self.editor_pane
  if INFO['editor_process']=='ToneLib-GFX':
   overlay=Gtk.Overlay();overlay.add(self.editor_pane)
   self.menu_guard=Gtk.EventBox();self.menu_guard.set_visible_window(True);self.menu_guard.set_above_child(True)
   self.menu_guard.set_halign(Gtk.Align.START);self.menu_guard.set_valign(Gtk.Align.START);self.menu_guard.set_size_request(48,40)
   self.menu_guard.set_tooltip_text('Menu di ToneLib GFX disabilitato nel kit')
   self.menu_guard.get_style_context().add_class('gfx-menu-disabled')
   menu_icon=Gtk.Image.new_from_icon_name('open-menu-symbolic',Gtk.IconSize.MENU);menu_icon.set_sensitive(False)
   self.menu_guard.add(menu_icon)
   guard_style=Gtk.CssProvider();guard_style.load_from_data(b'.gfx-menu-disabled {background:#292929;color:#777;}')
   self.menu_guard.get_style_context().add_provider(guard_style,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
   self.menu_guard.connect('button-press-event',lambda *_:True)
   self.menu_guard.connect('button-release-event',lambda *_:True)
   self.menu_guard.connect('scroll-event',lambda *_:True)
   overlay.add_overlay(self.menu_guard);editor_content=overlay
  self.editor_frame=ModuleFrame(INFO['editor_title'],'editor',editor_content)
  self.looper_bank=LooperBank(CONFIG.get('instances',2),self.looper_command,self.show_looper_details)
  self.looper_frame=self.looper_bank
  self.looper_panel=self.looper_bank.widgets[0]
  self.scroller=Gtk.ScrolledWindow()
  self.scroller.set_policy(Gtk.PolicyType.AUTOMATIC,Gtk.PolicyType.AUTOMATIC)
  self.scroller.add(self.editor_frame)
  body=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=6)
  for side in ('top','bottom','start','end'):getattr(body,'set_margin_'+side)(6)
  from drums_bar import DrumsBar
  self.drums_bar=DrumsBar();self.drums_frame=ModuleFrame('Batteria','drums',self.drums_bar)
  body.pack_start(self.drums_frame,False,False,0)
  self.midimix_panel=MidimixPanel();self.mixer_frame=ModuleFrame('MIDImix','mixer',self.midimix_panel)
  body.pack_start(self.mixer_frame,False,False,0)
  body.pack_start(self.scroller,True,True,0)
  body.pack_start(self.looper_frame,False,False,0);self.window.add(body)
  self.window.connect('delete-event',self.close)
  self.window.connect('configure-event',self.remember_geometry)
  self.window.connect('destroy',lambda *_:Gtk.main_quit())
  self.window.show_all()
  self.looper_dialog.show_all();self.looper_dialog.hide()
  GLib.idle_add(self.start)
  GLib.timeout_add(100,self.tick)
 def looper_command(self,number,action):
  self.drums_bar.send_engine(f'select:{number}');self.drums_bar.send_engine(action)
  self.looper_bank.render_selection(number)
 def show_looper_details(self,number):
  if number in self.details:self.details[number][0].present();return
  dialog,pane=looper_details(self.window,f'SooperLooper {number} · Parametri',f'looper-{number}',ROOT,RUNTIME,self.log)
  dialog.show_all()
  try:
   pane.start(dialog)
   env=dict(pane.env,GTK_MODULES=str(ROOT/'vendor/slgui-lock.so'))
   self.native_children.append(subprocess.Popen(['slgui','-N','-n','-H','127.0.0.1','-P',str(instance(CONFIG,number)['config']['osc_port']),'-X','0:0'],env=env,stdout=self.log,stderr=subprocess.STDOUT))
   self.details[number]=(dialog,pane);self.panes.append(pane)
  except Exception as exc:
   pane.close();dialog.destroy();self.drums_bar.status.set_text(f'Parametri looper: {exc}')

 def reload_midimix(self):
  import importlib,midimix_panel
  self.midimix_panel.close()
  self.midimix_panel=importlib.reload(midimix_panel).MidimixPanel()
  self.mixer_frame.set_content(self.midimix_panel);self.mixer_frame.show_all()
  return False
 def update_bank(self):
  from hardware import ASOUND_ROOT
  try:text=(ASOUND_ROOT/'seq/clients').read_text()
  except OSError:text=''
  chocolate='"SINCO"' in text or '"Chocolate"' in text
  self.chocolate_status.set_label('Chocolate · '+('collegata' if chocolate else 'non collegata'))
  style=self.chocolate_status.get_style_context()
  if chocolate:style.add_class('effect-on')
  else:style.remove_class('effect-on')
  self.device_status={'chocolate_connected':chocolate}
  if self.bank_monitor is not None:
   self.update_gfx_bank();return
  if APP in ('glzoom-kit','tlzoom-kit'):
   try:status=json.loads((RUNTIME/(APP.removesuffix('-kit')+'-device.json')).read_text())
   except (OSError,ValueError):status={}
   self.device_status.update(status)
   connected=status.get('editor_connected',False);caption='Zoom'
  else:
   connected='"Pocket Master"' in text;caption='Pocket Master'
  self.bank_display.set_label(caption+' · '+('MIDI collegato' if connected else 'in attesa USB'))
  style=self.bank_display.get_style_context()
  if connected:style.add_class('effect-on')
  else:style.remove_class('effect-on')
 def connection_popup(self,button,kind):
  if kind=='zoom' and self.bank_monitor is not None:return self.bank_details()
  self.connection_popover=Gtk.Popover.new(button)
  grid=Gtk.Grid(column_spacing=16,row_spacing=8)
  for side in ('top','bottom','start','end'):getattr(grid,'set_margin_'+side)(12)
  for row,(caption,text) in enumerate(connection_details(kind,self.device_status)):
   key=Gtk.Label(label=caption,xalign=0);key.set_valign(Gtk.Align.START)
   value=Gtk.Label(label=text,xalign=0);value.set_line_wrap(True);value.set_max_width_chars(40)
   value.set_selectable(True);value.set_valign(Gtk.Align.START)
   grid.attach(key,0,row,1,1);grid.attach(value,1,row,1,1)
  self.connection_popover.add(grid);self.connection_popover.show_all()
 def remember_geometry(self,*_):
  native=self.window.get_window()
  if native is None or native.get_state() & Gdk.WindowState.ICONIFIED:return False
  x,y=self.window.get_position();width,height=self.window.get_size()
  self.geometry.update(x=x,y=y,width=width,height=height)
  return False
 def start(self):
  try:
   self.editor_pane.start(self.window)
   self.looper_pane.start(self.looper_dialog)
   self.env=self.editor_pane.env;self.display=self.editor_pane.display
   self.ready=True
   STATE.write_text(json.dumps({'ready':True,'display':self.display,'xauthority':self.env['XAUTHORITY'],'looper_display':self.looper_pane.display,'looper_xauthority':self.looper_pane.env['XAUTHORITY'],'pid':os.getpid()}))
   return False
  except Exception as exc:
   print('Contenitore:',exc,flush=True);self.window.destroy();return False
 def tick(self):
  if self.closed:return False
  self.update_bank();self.drums_bar.update_progress()
  try:
   status=json.loads(STATUS.read_text())
   if time.time()-status.get('updated',0)>3:status['ready']=False
  except (OSError,ValueError):status={}
  self.looper_bank.update(status.get('loops',[]),status.get('selected',1))
  if self.ready:
   if not all(pane.alive() for pane in self.panes):
    self.close();self.window.destroy();return False
   for pane in self.panes:pane.tick()
   self.tone_window=int(self.editor_pane.window_id,16) if self.editor_pane.window_id else None
   self.looper_window=self.looper_pane.window_id
  return True
 def close(self,*_):
  if self.closed:return False
  self.remember_geometry()
  self.midimix_panel.close()
  self.drums_bar.close()
  if self.bank_monitor is not None:self.bank_monitor.close();self.effect_names.close()
  try:save_geometry(WINDOW_SETTINGS,self.geometry)
  except OSError as exc:print('Salvataggio finestra:',exc,file=self.log,flush=True)
  self.closed=True;STATE.unlink(missing_ok=True)
  if self.ready:
   # Close gracefully while X is still alive so application settings can save.
   subprocess.run(['systemctl','--user','stop',INFO['editor_unit']+'.service',INFO['looper_unit']+'.service',INFO['engine_unit']+'.service'],timeout=20)
   subprocess.run(['systemctl','--user','stop',*[APP.removesuffix('-kit')+suffix+'.service' for suffix in ('-device','-pedals','-graph')]],timeout=15,stderr=subprocess.DEVNULL)
  for child in self.native_children:
   if child.poll() is None:child.terminate()
   try:child.wait(timeout=3)
   except subprocess.TimeoutExpired:child.kill();child.wait()
  for pane in self.panes:pane.close()
  for dialog,_ in self.details.values():dialog.destroy()
  self.log.close();return False

if __name__=='__main__':
 RUNTIME.mkdir(mode=0o700,parents=True,exist_ok=True)
 with open(RUNTIME/(APP+'.gui.lock'),'w') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:raise SystemExit(0)
  container=Container()
  def stop(*_):GLib.idle_add(lambda:(container.close(),container.window.destroy(),False)[-1])
  signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
  signal.signal(signal.SIGUSR1,lambda *_:GLib.idle_add(container.reload_midimix))
  try:Gtk.main()
  finally:container.close()
