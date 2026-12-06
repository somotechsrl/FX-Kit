"""X11 window operations shared by native editor launchers."""
import ctypes as C
import os
from pathlib import Path
import subprocess


def call(args,env=None,check=False):
 return subprocess.run(args,env=env,check=check,capture_output=True,text=True,timeout=5)


def normal_tonelib_window(window,env):
 return '_NET_WM_WINDOW_TYPE_NORMAL' in call(['xprop','-id',window,'_NET_WM_WINDOW_TYPE'],env=env).stdout


def has_title(fields, title, env):
 # Some JUCE and X11 windows set WM_NAME without publishing _NET_WM_NAME.
 if fields[8].startswith(title):return True
 if fields[8]!='N/A':return False
 prop=call(['xprop','-id',fields[0],'WM_NAME'],env=env).stdout.partition(' = ')[2]
 return prop.startswith('"'+title)


def editor_windows(title,env,*,pids=None,allow_untitled=False):
 """Find owned normal editor windows on either the host or private display."""
 for row in call(['wmctrl','-lpG'],env=env).stdout.splitlines():
  fields=row.split(None,8)
  if len(fields)<9 or pids is not None and fields[2] not in pids:continue
  if not (has_title(fields,title,env) or allow_untitled and fields[8]=='N/A'):continue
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




if __name__=='__main__':
 import sys
 if len(sys.argv)==3 and sys.argv[1] in ('--undecorate','--iconify'):configure_display_window(sys.argv[2],sys.argv[1])
