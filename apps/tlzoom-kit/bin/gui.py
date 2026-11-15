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
from native_pane import NativePane,normal_tonelib_window
from section_style import ModuleFrame
ROOT=Path(__file__).resolve().parents[1]
RUNTIME=Path(os.environ.get('XDG_RUNTIME_DIR','/tmp'))/f'jack-hooks-{os.getuid()}'
STATE=RUNTIME/'tlzoom-gui.json'
WINDOW_SETTINGS=Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'tlzoom-kit/window.json'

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
 pids=call(['pgrep','-x','ToneLib-Zoom']).stdout.split()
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

class Container:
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
  self.window=Gtk.Window(title='TlZoom-kit')
  self.window.get_style_context().add_class('tsma-shell')
  root_info=call(['xwininfo','-root']).stdout
  visual_id=int(re.search(r'Visual: (0x[0-9a-fA-F]+)',root_info)[1],16)
  visual=GdkX11.X11Screen.lookup_visual(Gdk.Screen.get_default(),visual_id)
  self.window.set_visual(visual)
  self.window.set_wmclass('tlzoom-kit','TlZoom-kit')
  self.window.set_icon_from_file(str(ROOT/'tlzoom-icon.png'))
  self.window.set_default_size(width,height);self.window.set_size_request(848,600)
  header=Gtk.HeaderBar(title='TlZoom-kit',show_close_button=True)
  self.window.set_titlebar(header)
  self.tone_window=None;self.editor_window=None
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
  self.check_window=None
  style=Gtk.CssProvider()
  style.load_from_data(b'headerbar {background:#202225;color:#f7f7f7;} headerbar .title, headerbar button {color:#f7f7f7;} headerbar button.tsma-bank {background:#30383b;font-weight:bold;} headerbar .tsma-bank {padding:6px 10px; border-radius:4px; margin:0; font-weight:bold;} headerbar .tsma-bank.effect-on {background:#21633e;} headerbar button.tsma-bank.effect-off {background:#44484b;color:#d0d0d0;} .tsma-lock {background:#272727;color:#c8c8c8;} window.tsma-shell decoration {border:3px solid #52606d; border-radius:8px;}')
  Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),style,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
  self.window.move(self.geometry['x'],self.geometry['y'])
  self.editor_pane=NativePane('editor','ToneLib-Zoom','ToneLib Zoom',(848,300),ROOT,RUNTIME,self.log)
  self.looper_pane=NativePane('looper','slgui','SooperLooper v ',(848,187),ROOT,RUNTIME,self.log)
  self.panes=(self.editor_pane,self.looper_pane)
  for pane in self.panes:pane.set_visual(visual)
  self.area=self.editor_pane
  editor_overlay=Gtk.Overlay();editor_overlay.add(self.editor_pane)
  self.lock=Gtk.EventBox();self.lock.set_visible_window(True);self.lock.set_above_child(True)
  self.lock.set_halign(Gtk.Align.START);self.lock.set_valign(Gtk.Align.START);self.lock.set_size_request(64,44)
  self.lock.get_style_context().add_class('tsma-lock')
  self.lock.add(Gtk.Image.new_from_icon_name('changes-prevent-symbolic',Gtk.IconSize.BUTTON))
  self.lock.set_tooltip_text('Preferenze bloccate per l’uso dal vivo')
  self.lock.connect('button-press-event',lambda *_:True);self.lock.connect('scroll-event',lambda *_:True)
  editor_overlay.add_overlay(self.lock)
  self.editor_frame=ModuleFrame('ToneLib Zoom','editor',editor_overlay)
  self.looper_frame=ModuleFrame('SooperLooper','looper',self.looper_pane)
  native=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=6)
  native.pack_start(self.editor_frame,True,True,0)
  native.pack_start(self.looper_frame,False,False,0)
  self.scroller=Gtk.ScrolledWindow()
  self.scroller.set_policy(Gtk.PolicyType.AUTOMATIC,Gtk.PolicyType.AUTOMATIC)
  self.scroller.add(native)
  body=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=6)
  for side in ('top','bottom','start','end'):getattr(body,'set_margin_'+side)(6)
  from drums_bar import DrumsBar
  self.drums_bar=DrumsBar();self.drums_frame=ModuleFrame('Batteria','drums',self.drums_bar)
  body.pack_start(self.drums_frame,False,False,0)
  self.midimix_panel=MidimixPanel();self.mixer_frame=ModuleFrame('MIDImix','mixer',self.midimix_panel)
  body.pack_start(self.mixer_frame,False,False,0)
  body.pack_start(self.scroller,True,True,0);self.window.add(body)
  self.window.connect('delete-event',self.close)
  self.window.connect('configure-event',self.remember_geometry)
  self.window.connect('destroy',lambda *_:Gtk.main_quit())
  self.window.show_all()
  GLib.idle_add(self.start)
  GLib.timeout_add(250,self.tick)
 def reload_midimix(self):
  import importlib,midimix_panel
  self.midimix_panel.close()
  self.midimix_panel=importlib.reload(midimix_panel).MidimixPanel()
  self.mixer_frame.set_content(self.midimix_panel);self.mixer_frame.show_all()
  return False
 def update_bank(self):
  try:
   status=json.loads((RUNTIME/'tlzoom-device.json').read_text())
   if time.time()-status.get('updated',0)>4:status={}
  except (OSError,ValueError):status={}
  self.device_status=status
  midi=status.get('editor_connected',False);audio=status.get('audio_ready',False)
  chocolate=status.get('chocolate_connected',False)
  self.chocolate_status.set_label('Chocolate · '+('collegata' if chocolate else 'non collegata'))
  chocolate_style=self.chocolate_status.get_style_context()
  if chocolate:chocolate_style.add_class('effect-on')
  else:chocolate_style.remove_class('effect-on')
  self.chocolate_status.set_tooltip_text('Chocolate/SINCO collegata al looper' if chocolate else 'Collega e accendi Chocolate via USB.')
  label='Zoom · '+('MIDI collegato' if midi else 'in attesa USB')
  self.bank_display.set_label(label+(' · solo MIDI' if status.get('audio_source')=='ardour' else ' · '+('audio pronto' if audio else 'audio in attesa')))
  self.bank_display.set_tooltip_text(status.get('message','Collega e accendi la pedaliera Zoom via USB.'))
  style=self.bank_display.get_style_context()
  if midi:style.add_class('effect-on')
  else:style.remove_class('effect-on')
 def connection_popup(self,button,kind):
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
 def check_pedals(self,*_):
  if self.check_window is not None:
   self.check_window.present();return
  try:
   from pedal_check import PedalCheck
   self.check_window=PedalCheck(self.window)
   self.check_window.connect('destroy',lambda *_:setattr(self,'check_window',None))
  except Exception as exc:
   notice=Gtk.MessageDialog(parent=self.window,message_type=Gtk.MessageType.INFO,buttons=Gtk.ButtonsType.CLOSE,text=str(exc))
   notice.run();notice.destroy()
 def start(self):
  try:
   for pane in self.panes:pane.start(self.window)
   self.env=self.editor_pane.env;self.display=self.editor_pane.display
   self.ready=True
   STATE.write_text(json.dumps({'ready':True,'display':self.display,'xauthority':self.env['XAUTHORITY'],'looper_display':self.looper_pane.display,'looper_xauthority':self.looper_pane.env['XAUTHORITY'],'pid':os.getpid()}))
   return False
  except Exception as exc:
   print('Contenitore:',exc,flush=True);self.window.destroy();return False
 def tick(self):
  if self.closed:return False
  self.update_bank();self.drums_bar.update_progress()
  if self.ready:
   if not all(pane.alive() for pane in self.panes):
    self.close();self.window.destroy();return False
   for pane in self.panes:pane.tick()
   self.tone_window=int(self.editor_pane.window_id,16) if self.editor_pane.window_id else None
   self.looper_window=self.looper_pane.window_id
  return True
 def close(self,*_):
  if self.closed:return False
  if self.check_window is not None and self.check_window.busy:
   self.check_window.present();self.check_window.log('Finish the pedal configuration transaction before closing the kit.');return True
  if self.check_window is not None:self.check_window.destroy()
  self.remember_geometry()
  self.midimix_panel.close()
  self.drums_bar.close()
  try:save_geometry(WINDOW_SETTINGS,self.geometry)
  except OSError as exc:print('Salvataggio finestra:',exc,file=self.log,flush=True)
  self.closed=True;STATE.unlink(missing_ok=True)
  if self.ready:
   # Close gracefully while X is still alive so application settings can save.
   subprocess.run(['systemctl','--user','stop','tlzoom-editor.service','tlzoom-looper-gui.service','tlzoom-kit.service'],timeout=20)
   subprocess.run(['systemctl','--user','stop','tlzoom-device.service','tlzoom-pedals.service','tlzoom-graph.service'],timeout=15,stderr=subprocess.DEVNULL)
  for pane in self.panes:pane.close()
  self.log.close();return False

if __name__=='__main__':
 RUNTIME.mkdir(mode=0o700,parents=True,exist_ok=True)
 with open(RUNTIME/'tlzoom-gui.lock','w') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:raise SystemExit(0)
  container=Container()
  def stop(*_):GLib.idle_add(lambda:(container.close(),container.window.destroy(),False)[-1])
  signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
  signal.signal(signal.SIGUSR1,lambda *_:GLib.idle_add(container.reload_midimix))
  try:Gtk.main()
  finally:container.close()
