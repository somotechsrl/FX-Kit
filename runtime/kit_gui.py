#!/usr/bin/python3
"""One native host window containing the two applications on a private X display."""
import fcntl,json,os,re,signal,subprocess,time
from pathlib import Path
# Xephyr's parent and the embedded windows require X11 window IDs. Select
# XWayland before GTK initializes, including when launched directly or by systemd.
os.environ['GDK_BACKEND']='x11'
import gi
gi.require_version('Gtk','3.0');gi.require_version('GdkX11','3.0')
from gi.repository import Gtk,Gdk,GdkX11,GLib,Pango,GdkPixbuf
from window_layout import load_geometry,save_geometry,fit_geometry,content_window_height
from midimix_panel import MidimixPanel
from native_pane import NativePane,normal_tonelib_window,host_visual
from looper_panel import LooperBank
from section_style import ModuleFrame
from app_resources import APPS, application_id, application_root, app_icon, editor_interface
from drums_config import RUNTIME, STATUS
from gfx_header import GfxHeader
APP=application_id();INFO=APPS[APP];ROOT=application_root()
CONFIG=json.loads((ROOT/'config/kit.json').read_text())
STATE=RUNTIME/INFO['gui_state']
WINDOW_SETTINGS=Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/APP/'window.json'

def call(args,env=None,check=False):
 return subprocess.run(args,env=env,check=check,capture_output=True,text=True,timeout=5)

def connection_indicator(text):
 from section_style import ConnectionIndicator
 return ConnectionIndicator(text)


def connection_details(kind,status):
 connected=status.get('editor_connected' if kind=='zoom' else 'chocolate_connected',False)
 rows=[('Collegamento MIDI','Collegato' if connected else 'Non collegato')]
 ports=status.get('midi_ports' if kind=='zoom' else 'chocolate_ports',[])
 for port in ports:
  rows.append(('Dispositivo',port.get('name','Zoom' if kind=='zoom' else 'Chocolate')))
  if port.get('port_name'):rows.append(('Porta MIDI',port['port_name']))
 if kind=='zoom' and status.get('audio_source')=='ardour':
  rows.append(('Ingresso audio',status.get('audio_label','Mixer · PLAY')))
  selected=status.get('selected_input')
  if selected:rows.append(('Ingresso del looper',selected.partition(':')[2]))
  rows.append(('Ingresso','Pronto' if status.get('audio_ready') else 'In attesa di un ingresso'))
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
  self.fit_width=None;self.fit_pending=False;self.height_limit=h-48
  self.window.set_default_size(width,600 if editor_interface(CONFIG)=='panel' else height);self.window.set_size_request(848,600)
  header=Gtk.HeaderBar(title=INFO['name'],show_close_button=True)
  brand=Gtk.Box(spacing=6)
  logo=Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(app_icon()),30,30,True))
  logo.get_accessible().set_name('Icona FX-Kit')
  brand.pack_start(logo,False,False,0)
  name=Gtk.Label(label=INFO['name']);name.get_style_context().add_class('title')
  brand.pack_start(name,False,False,0);header.set_custom_title(brand)
  self.window.set_titlebar(header)
  self.tone_window=None;self.editor_window=None
  self.bank_monitor=self.effect_names=None
  if APP in ('tsmega-kit','tonelib-kit'):
   from effect_bank import EffectBankMonitor
   from effect_names import EffectNameReader
   self.bank_monitor=EffectBankMonitor(ROOT/'config/pedals.conf');self.effect_names=EffectNameReader(self.log)
  from status_message import ConnectionIndicators
  indicators=ConnectionIndicators()
  self.bank_display=connection_indicator('Zoom · collegamento USB…')
  self.chocolate_status=connection_indicator('Chocolate · in attesa USB')
  self.status_heights=Gtk.SizeGroup(mode=Gtk.SizeGroupMode.BOTH)
  for button,kind in ((self.bank_display,'zoom'),(self.chocolate_status,'chocolate')):
   self.status_heights.add_widget(button)
   button.connect('clicked',self.connection_popup,kind)
   indicators.add(button)
  self.bank_status=None;self.update_bank()
  style=Gtk.CssProvider()
  style.load_from_data(b'headerbar {background:#202225;color:#f7f7f7;} headerbar .title, headerbar button {color:#f7f7f7;} window.tsma-shell decoration {border:3px solid #52606d; border-radius:8px;}')
  Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),style,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
  self.window.move(self.geometry['x'],self.geometry['y'])
  self.custom_editor=editor_interface(CONFIG)=='panel'
  self.editor_pane=None
  editor_content=Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
  if not self.custom_editor:
   self.editor_pane=NativePane('editor',INFO['editor_process'],INFO['window_title'],tuple(INFO.get('editor_minimum',(848,300))),ROOT,RUNTIME,self.log)
   self.editor_pane.set_visual(visual)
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
  self.effect_panel=None
  self.editor_frame=ModuleFrame(CONFIG['effect_control'].get('title','Effetti') if self.custom_editor else INFO['editor_title'],'editor',editor_content)
  self.looper_bank=LooperBank(CONFIG['instances'],self.looper_command,columns=CONFIG['looper_columns'],include_master=False,config=CONFIG)
  self.looper_frame=self.looper_bank
  self.scroller=Gtk.ScrolledWindow()
  self.scroller.set_policy(Gtk.PolicyType.AUTOMATIC,Gtk.PolicyType.AUTOMATIC)
  self.scroller.add(self.editor_frame)
  body=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=6)
  for side in ('top','bottom','start','end'):getattr(body,'set_margin_'+side)(6)
  from drums_bar import DrumsBar
  self.drums_bar=DrumsBar(responsive=True,external_status=True);self.drums_frame=ModuleFrame('Batteria','drums',self.drums_bar)
  self.drums_frame.set_heading_detail(self.drums_bar.cycle)
  if CONFIG.get('effect_control'):
   if self.custom_editor:
    from effect_editor import EffectEditor
    self.effect_panel=EffectEditor(CONFIG,RUNTIME,self.looper_command,self.drums_bar.status)
    self.effect_panel.configure_native(self.window,ROOT,RUNTIME,self.log)
    self.editor_frame.set_content(self.effect_panel);self.editor_frame.set_heading_detail(self.effect_panel.patch);self.area=self.effect_panel
   else:
    from effect_panel import EffectPanel
    self.effect_panel=EffectPanel(CONFIG,RUNTIME,self.looper_command,self.drums_bar.status)
    editor_layout=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4)
    self.editor_frame.remove(editor_content)
    editor_layout.pack_start(self.effect_panel,False,False,0);editor_layout.pack_start(editor_content,True,True,0)
    self.editor_frame.add(editor_layout);self.editor_frame.content=editor_layout
  self.midimix_panel=MidimixPanel(responsive=True,status_message=self.drums_bar.status,config=CONFIG,runtime=RUNTIME);self.mixer_frame=ModuleFrame('Ingressi','mixer',self.midimix_panel)
  from setlist_panel import SetlistPanel
  self.setlist=SetlistPanel(ROOT,CONFIG,RUNTIME,self.drums_bar,self.midimix_panel,self.effect_panel,switch_context=self.looper_bank.change_context)
  self.looper_bank.master_panel.pack_start(self.setlist.scene_controls,False,False,0)
  from compact_fields import PerformanceHeader
  self.performance_panels=PerformanceHeader(self.drums_frame,self.mixer_frame,self.setlist.frame,self.looper_bank.master)
  body.pack_start(self.performance_panels,False,False,0)
  from compact_fields import performance_row
  if self.custom_editor:
   self.scroller.set_propagate_natural_height(True);self.scroller.set_min_content_height(CONFIG['effect_control'].get('panel_height',180));self.scroller.set_max_content_height(220)
  self.editor_row=performance_row(self.scroller,self.looper_bank.master)
  body.pack_start(self.editor_row,not self.custom_editor,not self.custom_editor,0)
  self.looper_bank.attach_contexts({'drums':self.drums_frame,'mixer':self.mixer_frame,'editor':self.editor_frame,'setlists':self.setlist.frame})
  body.pack_start(self.looper_frame,False,False,0);self.body=body
  self.viewport=None
  if self.custom_editor:
   self.viewport=Gtk.ScrolledWindow();self.viewport.set_shadow_type(Gtk.ShadowType.NONE)
   self.viewport.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
   self.viewport.add(body)
  from status_message import with_status_bar
  self.window.add(with_status_bar(self.viewport if self.viewport is not None else body,self.drums_bar.status,indicators))
  self.window.connect('delete-event',self.close)
  self.window.connect('configure-event',self.remember_geometry)
  self.window.connect('size-allocate',lambda *_:self.schedule_height_fit())
  self.window.connect('destroy',lambda *_:Gtk.main_quit())
  self.window.show_all()
  if not INFO.get('device_indicator',True):self.bank_display.hide()
  GLib.idle_add(self.start)
  self.schedule_height_fit()
  GLib.timeout_add(100,self.tick)
 def looper_command(self,number,action):
  self.drums_bar.send_engine(f'select:{number}');self.drums_bar.send_engine(action)
  self.looper_bank.render_selection(number)
 def reload_midimix(self):
  import importlib,midimix_panel,section_style
  importlib.reload(section_style).apply_section_style()
  self.midimix_panel.close()
  self.midimix_panel=importlib.reload(midimix_panel).MidimixPanel(responsive=True,status_message=self.drums_bar.status,config=CONFIG,runtime=RUNTIME)
  self.setlist.mixer=self.midimix_panel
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
  if not INFO.get('device_indicator',True):return
  if self.bank_monitor is not None:
   self.update_gfx_bank();return
  if APP=='tlzoom-kit':
   try:status=json.loads((RUNTIME/(APP.removesuffix('-kit')+'-device.json')).read_text())
   except (OSError,ValueError):status={}
   self.device_status.update(status)
   connected=status.get('editor_connected',False);caption='Zoom'
   if editor_interface(CONFIG)=='panel':
    panel=getattr(self,'effect_panel',None);connected=bool(panel and panel.state.get('connected'));self.device_status['editor_connected']=connected
    if panel:caption=panel.label
  else:
   connected='"Pocket Master"' in text;caption='Pocket Master'
  software=bool(getattr(self,'effect_panel',None) and not self.effect_panel.profiles.get(self.effect_panel.device_id,{}).get('external_device',True))
  self.bank_display.set_label(caption+' · '+(('pronto' if connected else 'avvio motore…') if software else ('MIDI collegato' if connected else 'in attesa USB')))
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
 def schedule_height_fit(self):
  if editor_interface(CONFIG)!='panel' or self.fit_pending:return
  self.fit_pending=True;GLib.timeout_add(100,self.fit_height)
 def fit_height(self):
  self.fit_pending=False
  if self.closed:return False
  native=self.window.get_window()
  if native is None or native.get_state() & (Gdk.WindowState.MAXIMIZED|Gdk.WindowState.FULLSCREEN):return False
  width,height=self.window.get_size();self.fit_width=width
  target=content_window_height(self.window,self.body,viewport=self.viewport,maximum=self.height_limit)
  if abs(height-target)>2:self.window.resize(width,target)
  return False
 def remember_geometry(self,*_):
  native=self.window.get_window()
  if native is None or native.get_state() & Gdk.WindowState.ICONIFIED:return False
  x,y=self.window.get_position();width,height=self.window.get_size()
  self.geometry.update(x=x,y=y,width=width,height=height)
  if hasattr(self,'body'):self.schedule_height_fit()
  return False
 def start(self):
  try:
   if self.custom_editor:
    self.ready=True;STATE.write_text(json.dumps(dict(ready=True,display=None,xauthority=None,pid=os.getpid(),interface='panel')));return False
   self.editor_pane.start(self.window)
   self.env=self.editor_pane.env;self.display=self.editor_pane.display
   self.ready=True
   STATE.write_text(json.dumps({'ready':True,'display':self.display,'xauthority':self.env['XAUTHORITY'],'pid':os.getpid()}))
   return False
  except Exception as exc:
   print('Contenitore:',exc,flush=True);self.window.destroy();return False
 def tick(self):
  if self.closed:return False
  self.update_bank()
  try:
   status=json.loads(STATUS.read_text())
   if time.time()-status.get('updated',0)>3:status['ready']=False
  except (OSError,ValueError):status={}
  self.drums_bar.update_progress(status.get('loops',[]))
  if self.effect_panel:self.effect_panel.poll(status.get('selected',1))
  self.looper_bank.update(status.get('loops',[]),status.get('selected',1),self.drums_bar.transport_state(status.get('loops',[])))
  if self.ready and self.editor_pane is not None:
   if not self.editor_pane.alive():
    self.close();self.window.destroy();return False
   self.editor_pane.tick()
   self.tone_window=int(self.editor_pane.window_id,16) if self.editor_pane.window_id else None
  return True
 def close(self,*_):
  if self.closed:return False
  self.remember_geometry()
  self.setlist.close()
  if self.effect_panel:self.effect_panel.close()
  self.midimix_panel.close()
  self.drums_bar.close()
  if self.bank_monitor is not None:self.bank_monitor.close();self.effect_names.close()
  try:save_geometry(WINDOW_SETTINGS,self.geometry)
  except OSError as exc:print('Salvataggio finestra:',exc,file=self.log,flush=True)
  self.closed=True;STATE.unlink(missing_ok=True)
  if self.ready:
   # Close gracefully while X is still alive so application settings can save.
   if INFO.get('editor_close_window') and self.editor_pane.window_id:
    call(['wmctrl','-ic',self.editor_pane.window_id],env=self.editor_pane.env)
    from units import active
    deadline=time.monotonic()+4
    while active(INFO['editor_unit']) and time.monotonic()<deadline:time.sleep(.05)
   subprocess.run(['systemctl','--user','stop',INFO['editor_unit']+'.service',INFO['engine_unit']+'.service'],timeout=20)
   subprocess.run(['systemctl','--user','stop',*[APP.removesuffix('-kit')+suffix+'.service' for suffix in ('-device','-pedals','-graph')]],timeout=15,stderr=subprocess.DEVNULL)
  if self.editor_pane:self.editor_pane.close()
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
