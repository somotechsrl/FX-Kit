"""Standalone editors retain one native window and working desktop controls."""
import ctypes as C,json,os,re,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
import gi
gi.require_version('Gtk','3.0');gi.require_version('GdkX11','3.0')
from gi.repository import Gtk,Gdk
from native_editors import NativeEditors
from native_pane import call,iconify_window

with tempfile.TemporaryDirectory(prefix='fx-standalone-') as directory:
 root=Path(directory)
 for name in ('state','run','home','config'):(root/name).mkdir()
 os.environ.update(HOME=str(root/'home'),XDG_CONFIG_HOME=str(root/'home/.config'))
 host=Gtk.Window(title='FXKit host');host.show_all();errors=[]
 def pump(seconds=.2):
  until=time.monotonic()+seconds
  while time.monotonic()<until:
   while Gtk.events_pending():Gtk.main_iteration_do(False)
   time.sleep(.01)
 def wait(predicate):
  until=time.monotonic()+12
  while time.monotonic()<until:
   pump(.1)
   if predicate():return
   assert not errors,errors
  raise AssertionError(('timeout',errors))
 if '--sonicmaster' in sys.argv:
  profile=json.loads((ROOT/'apps/tlzoom-kit/config/kit.json').read_text())['effect_control']['devices']['pocket']
 else:
  code="import gi;gi.require_version('Gtk','3.0');from gi.repository import Gtk;w=Gtk.Window(title='Native window');w.connect('destroy',lambda *_:Gtk.main_quit());w.show_all();Gtk.main()"
  profile=dict(native_editor=dict(title='Native window',command=[sys.executable,'-c',code],embedded=False))
 with (root/'editor.log').open('w') as log:
  manager=NativeEditors(host,root,root/'run',log,errors.append)
  try:
   manager.select('standalone',profile);manager.open();manager.park()
   wait(lambda:manager.window_id and not manager.visible())
   manager.open()
   wait(lambda:manager.window_id and manager.visible())
   assert manager.dialog is None and manager.pane is None
   pid=manager.process.pid;window=manager.window_id;env=manager.editor_env
   def click_control(offset):
    info=call(['xwininfo','-id',window],env=env).stdout
    x=int(re.search(r'Absolute upper-left X:\s*(-?\d+)',info)[1])
    y=int(re.search(r'Absolute upper-left Y:\s*(-?\d+)',info)[1])
    width=int(re.search(r'Width:\s*(\d+)',info)[1])
    lib=C.CDLL('libX11.so.6');test=C.CDLL('libXtst.so.6');ptr=C.c_void_p
    lib.XOpenDisplay.argtypes=[C.c_char_p];lib.XOpenDisplay.restype=ptr
    lib.XFlush.argtypes=[ptr];lib.XCloseDisplay.argtypes=[ptr]
    test.XTestFakeMotionEvent.argtypes=[ptr,C.c_int,C.c_int,C.c_int,C.c_ulong]
    test.XTestFakeButtonEvent.argtypes=[ptr,C.c_uint,C.c_int,C.c_ulong]
    display=lib.XOpenDisplay(None);assert display
    try:
     test.XTestFakeMotionEvent(display,-1,x+width-offset,y+29,0)
     test.XTestFakeButtonEvent(display,1,1,0);test.XTestFakeButtonEvent(display,1,0,0);lib.XFlush(display)
    finally:lib.XCloseDisplay(display)
   rows=call(['wmctrl','-lpG'],env=env).stdout.splitlines()
   assert len([row for row in rows if row.split()[2]==str(pid)])==1,rows
   for width,height in ((1050,650),(848,600)):
    call(['wmctrl','-ir',window,'-e',f'0,-1,-1,{width},{height}'],env=env,check=True)
    pump(.4)
    fields=next(row.split(None,8) for row in call(['wmctrl','-lpG'],env=env).stdout.splitlines() if row.split()[0]==window)
    assert tuple(map(int,fields[5:7]))==(width,height),fields
   if '--sonicmaster' in sys.argv:click_control(57)
   else:call(['wmctrl','-ir',window,'-b','add,maximized_vert,maximized_horz'],env=env,check=True)
   pump(.5)
   state=call(['xprop','-id',window,'_NET_WM_STATE'],env=env).stdout
   assert '_NET_WM_STATE_MAXIMIZED_VERT' in state and '_NET_WM_STATE_MAXIMIZED_HORZ' in state,state
   if '--sonicmaster' in sys.argv:click_control(57)
   else:call(['wmctrl','-ir',window,'-b','remove,maximized_vert,maximized_horz'],env=env,check=True)
   pump(.4)
   state=call(['xprop','-id',window,'_NET_WM_STATE'],env=env).stdout
   assert '_NET_WM_STATE_MAXIMIZED_VERT' not in state and '_NET_WM_STATE_MAXIMIZED_HORZ' not in state,state
   if '--sonicmaster' in sys.argv:click_control(85)
   else:iconify_window(window,env)
   wait(lambda:not manager.visible())
   manager.open();wait(manager.visible)
   manager.park();wait(lambda:not manager.visible())
   manager.open();wait(manager.visible)
   assert manager.process.pid==pid and manager.window_id==window
   if '--sonicmaster' in sys.argv:
    native=manager.external_window
    info=call(['xwininfo','-id',window],env=env).stdout
    width=int(re.search(r'Width:\s*(\d+)',info)[1]);height=int(re.search(r'Height:\s*(\d+)',info)[1])
    Gdk.pixbuf_get_from_window(native,0,0,width,height).savev(str(ROOT/'.cache-build/sonicmaster-single-window.png'),'png',[],[])
   if '--sonicmaster' in sys.argv:click_control(29)
   else:call(['wmctrl','-ic',window],env=env,check=True)
   wait(lambda:manager.process is None)
   assert errors==['Editor nativo chiuso'],errors
   print('PASS: one native window, resize, maximize/restore, minimize/reopen, park/reopen and close')
  finally:manager.close();host.destroy()
