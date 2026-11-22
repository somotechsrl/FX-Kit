"""One shared native application viewport for each framed performance module."""
import os,re,secrets,subprocess,time
from pathlib import Path
from gi.repository import Gtk,Gdk,GdkX11
from window_layout import minimum_size
from app_resources import application_id


def call(args,env=None,check=False):
 return subprocess.run(args,env=env,check=check,capture_output=True,text=True,timeout=5)


def normal_tonelib_window(window,env):
 return '_NET_WM_WINDOW_TYPE_NORMAL' in call(['xprop','-id',window,'_NET_WM_WINDOW_TYPE'],env=env).stdout


def host_visual(window):
 """Match Xephyr's opaque host visual, including desktops with alpha visuals."""
 root=call(['xwininfo','-root']).stdout
 match=re.search(r'Visual: (0x[0-9a-fA-F]+)',root)
 visual=GdkX11.X11Screen.lookup_visual(Gdk.Screen.get_default(),int(match[1],16)) if match else Gdk.Screen.get_default().get_system_visual()
 window.set_visual(visual)
 return visual


class NativePane(Gtk.DrawingArea):
 def __init__(self,kind,process,title,minimum,root,runtime,log):
  super().__init__()
  self.kind=kind;self.process=process;self.title=title;self.minimum=minimum
  self.root=root;self.runtime=runtime;self.log=log
  self.server=self.wm=self.keyboard_focus=None;self.peer=None;self.env=None
  self.window_id=None;self.ready=False;self.last=None
  # Native keyboard focus is handled by EmbeddedFocus. A GTK focusable
  # viewport would scroll the other module back into view after a resize.
  self.set_can_focus(False);self.set_hexpand(True)
  self.update_minimum(minimum)
 def update_minimum(self,minimum):
  self.minimum=minimum;scale=self.get_scale_factor()
  request=tuple((v+scale-1)//scale for v in minimum)
  if self.get_size_request()!=request:self.set_size_request(*request)
 def start(self,host):
  xid=self.get_window().get_xid()
  width=self.get_allocated_width();height=self.get_allocated_height()
  auth=self.runtime/f'{application_id()}-{self.kind}.auth';auth.touch(mode=0o600,exist_ok=True);auth.chmod(0o600)
  for number in range(90,110):
   if Path(f'/tmp/.X11-unix/X{number}').exists() or Path(f'/tmp/.X{number}-lock').exists():continue
   self.display=f':{number}'
   call(['xauth','-f',str(auth),'add',self.display,'.',secrets.token_hex(16)],check=True)
   title=application_id()+'-'+self.kind
   self.server=subprocess.Popen(['Xephyr',self.display,'-parent',str(xid),'-screen',f'{width}x{height}','-resizeable','-no-host-grab','-nolisten','tcp','-auth',str(auth),'-noreset','-title',title],stdout=self.log,stderr=subprocess.STDOUT)
   self.env=os.environ.copy();self.env.update(DISPLAY=self.display,XAUTHORITY=str(auth),GDK_BACKEND='x11')
   deadline=time.monotonic()+4
   while time.monotonic()<deadline and self.server.poll() is None:
    if call(['xprop','-root'],env=self.env).returncode==0:break
    time.sleep(.1)
   else:
    if self.server.poll() is None:self.server.terminate();self.server.wait(timeout=3)
    continue
   self.wm=subprocess.Popen(['openbox','--sm-disable','--config-file',str(self.root/'config/openbox.xml')],env=self.env,stdout=self.log,stderr=subprocess.STDOUT)
   deadline=time.monotonic()+4
   while time.monotonic()<deadline:
    if call(['wmctrl','-m'],env=self.env).returncode==0:break
    if self.wm.poll() is not None:raise RuntimeError('Openbox non è partito')
    time.sleep(.1)
   else:raise RuntimeError('Gestore delle finestre non pronto')
   children=call(['xwininfo','-id',str(xid),'-children']).stdout
   match=re.search(r'(?m)^\s+(0x[0-9a-fA-F]+) "'+re.escape(title)+'":',children)
   if match:
    peer_id=int(match[1],16)
    self.peer=GdkX11.X11Window.foreign_new_for_display(Gdk.Display.get_default(),peer_id)
    self.keyboard_focus=subprocess.Popen([os.environ.get('TSMA_PYTHON','/usr/bin/python3'),str(Path(__file__).with_name('keyboard_focus.py')),str(host.get_window().get_xid()),str(peer_id),str(os.getpid()),self.display,str(auth)],stdout=self.log,stderr=subprocess.STDOUT)
   self.ready=True;return
  raise RuntimeError('Display grafico non disponibile: '+self.kind)
 def alive(self):
  return self.ready and self.server.poll() is None and self.wm.poll() is None
 def tick(self):
  if not self.alive():return
  pids=call(['pgrep','-x',self.process]).stdout.split() if self.process else None
  self.window_id=None
  for row in call(['wmctrl','-lpG'],env=self.env).stdout.splitlines():
   fields=row.split(None,8)
   if len(fields)<9 or (pids is not None and fields[2] not in pids):continue
   title=fields[8]
   matches=(title=='N/A' or title.startswith(self.title)) if self.kind=='editor' else title.startswith(self.title)
   if not matches or not normal_tonelib_window(fields[0],self.env):continue
   self.window_id=fields[0]
   hints=call(['xprop','-id',fields[0],'WM_NORMAL_HINTS'],env=self.env).stdout
   self.update_minimum(minimum_size(hints,self.minimum))
   break
  width=self.get_allocated_width();height=self.get_allocated_height();scale=self.get_scale_factor()
  if self.last!=(width,height):
   if self.peer:self.peer.move_resize(0,0,width,height);Gdk.flush()
   self.last=(width,height)
  width*=scale;height*=scale
  root=call(['xwininfo','-root'],env=self.env).stdout
  match=re.search(r'Width:\s*(\d+)\s+Height:\s*(\d+)',root)
  if not self.window_id or match is None or tuple(map(int,match.groups()))!=(width,height):return
  if width<self.minimum[0] or height<self.minimum[1]:return
  # Decoration rules apply to the separate private display, leaving this
  # module's GTK frame, title and colored border outside the native client.
  actual=tuple(map(int,(fields[3],fields[4],fields[5],fields[6])))
  if actual!=(0,0,width,height):
   call(['wmctrl','-ir',self.window_id,'-b','remove,maximized_vert,maximized_horz'],env=self.env)
   call(['wmctrl','-ir',self.window_id,'-e',f'0,0,0,{width},{height}'],env=self.env)
 def close(self):
  for child in (self.keyboard_focus,self.wm,self.server):
   if child is not None and child.poll() is None:
    child.terminate()
    try:child.wait(timeout=3)
    except subprocess.TimeoutExpired:child.kill();child.wait()
  self.ready=False


def looper_details(host,title,kind,root,runtime,log):
 """Shared separate original UI, leaving the compact host freely resizable."""
 dialog=Gtk.Window(title=title)
 dialog.set_transient_for(host);dialog.set_default_size(900,260)
 visual=host_visual(dialog)
 viewport=Gtk.ScrolledWindow()
 viewport.set_policy(Gtk.PolicyType.AUTOMATIC,Gtk.PolicyType.AUTOMATIC)
 pane=NativePane(kind,'slgui','SooperLooper v ',(850,187),root,runtime,log)
 pane.set_visual(visual);viewport.add(pane);dialog.add(viewport)
 def hide(window,*_):
  window.hide();return True
 dialog.connect('delete-event',hide)
 return dialog,pane
