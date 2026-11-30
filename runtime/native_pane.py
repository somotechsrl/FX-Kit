"""One shared native application viewport for each framed performance module."""
import ctypes as C
import os,re,secrets,subprocess,time
from pathlib import Path
from gi.repository import Gtk,Gdk,GdkX11
from window_layout import minimum_size
from app_resources import application_id


def call(args,env=None,check=False):
 return subprocess.run(args,env=env,check=check,capture_output=True,text=True,timeout=5)


def normal_tonelib_window(window,env):
 return '_NET_WM_WINDOW_TYPE_NORMAL' in call(['xprop','-id',window,'_NET_WM_WINDOW_TYPE'],env=env).stdout


def editor_windows(title,env,*,pids=None,allow_untitled=False):
 """Find owned normal editor windows on either the host or private display."""
 for row in call(['wmctrl','-lpG'],env=env).stdout.splitlines():
  fields=row.split(None,8)
  if len(fields)<9 or pids is not None and fields[2] not in pids:continue
  if not (fields[8].startswith(title) or allow_untitled and fields[8]=='N/A'):continue
  if normal_tonelib_window(fields[0],env):yield fields


def remove_decorations(window,env):
 """Set Motif hints with their required atom type, on the private display."""
 # XOpenDisplay takes a display name but reads authentication from the
 # environment. GDK already has the host connection; never change its auth.
 # Run the operation in a child so concurrent host/editor work is unaffected.
 script=Path(__file__).resolve()
 call([os.environ.get('TSMA_PYTHON','/usr/bin/python3'),str(script),
       '--undecorate',window],env=env,check=True)


def iconify_window(window,env):
 call([os.environ.get('TSMA_PYTHON','/usr/bin/python3'),str(Path(__file__).resolve()),
       '--iconify',window],env=env,check=True)


def configure_display_window(window,action):
 x=C.CDLL('libX11.so.6');ptr=C.c_void_p;word=C.c_ulong
 x.XOpenDisplay.argtypes=[C.c_char_p];x.XOpenDisplay.restype=ptr
 x.XInternAtom.argtypes=[ptr,C.c_char_p,C.c_int];x.XInternAtom.restype=word
 x.XChangeProperty.argtypes=[ptr,word,word,word,C.c_int,C.c_int,ptr,C.c_int]
 x.XCloseDisplay.argtypes=[ptr]
 display=x.XOpenDisplay(None)
 if not display:raise RuntimeError('Display grafico non disponibile')
 try:
  if action=='--iconify':
   x.XDefaultScreen.argtypes=[ptr];x.XDefaultScreen.restype=C.c_int
   x.XIconifyWindow.argtypes=[ptr,word,C.c_int]
   x.XIconifyWindow(display,int(window,16),x.XDefaultScreen(display))
  else:
   atom=x.XInternAtom(display,b'_MOTIF_WM_HINTS',0)
   hints=(word*5)(2,0,0,0,0)
   x.XChangeProperty(display,int(window,16),atom,atom,32,0,hints,5)
 finally:x.XCloseDisplay(display)


def host_visual(window):
 """Match Xephyr's opaque host visual, including desktops with alpha visuals."""
 root=call(['xwininfo','-root']).stdout
 match=re.search(r'Visual: (0x[0-9a-fA-F]+)',root)
 visual=GdkX11.X11Screen.lookup_visual(Gdk.Screen.get_default(),int(match[1],16)) if match else Gdk.Screen.get_default().get_system_visual()
 window.set_visual(visual)
 return visual


class NativePane(Gtk.DrawingArea):
 def __init__(self,kind,process,title,minimum,root,runtime,log,*,allow_untitled=False):
  super().__init__()
  self.kind=kind;self.process=process;self.title=title;self.minimum=minimum
  self.allow_untitled=allow_untitled or kind=='editor'
  self.root=root;self.runtime=runtime;self.log=log
  self.server=self.wm=self.keyboard_focus=None;self.peer=None;self.env=None
  self.window_id=None;self.ready=False;self.last=None;self.frameless_window=None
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
  for fields in editor_windows(self.title,self.env,pids=pids,allow_untitled=self.allow_untitled):
   self.window_id=fields[0]
   if self.frameless_window!=self.window_id:
    # Each editor uses the same viewport, irrespective of the kit's Openbox
    # application rules. Remove only the embedded client's decorations;
    # auxiliary windows keep their own controls. A decorated client never
    # reaches (0, 0), causing endless move/resize requests on every tick.
    remove_decorations(self.window_id,self.env)
    self.frameless_window=self.window_id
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


if __name__=='__main__':
 import sys
 if len(sys.argv)==3 and sys.argv[1] in ('--undecorate','--iconify'):configure_display_window(sys.argv[2],sys.argv[1])
