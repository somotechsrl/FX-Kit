"""A compositor that advertises frame acknowledgements must not freeze FX-Kit."""
import ctypes as C,os,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if len(sys.argv)==1:
    for mode in ('baseline','fixed'):
        subprocess.run(['xvfb-run','-a',sys.executable,str(Path(__file__).resolve()),mode],check=True,timeout=10)
    raise SystemExit(0)

# Advertise Mutter's frame protocol on an isolated X server, then withhold ACKs.
x=C.CDLL('libX11.so.6');ptr=C.c_void_p;word=C.c_ulong
x.XOpenDisplay.argtypes=[C.c_char_p];x.XOpenDisplay.restype=ptr
x.XDefaultRootWindow.argtypes=[ptr];x.XDefaultRootWindow.restype=word
x.XCreateSimpleWindow.argtypes=[ptr,word,C.c_int,C.c_int,C.c_uint,C.c_uint,C.c_uint,word,word];x.XCreateSimpleWindow.restype=word
x.XInternAtom.argtypes=[ptr,C.c_char_p,C.c_int];x.XInternAtom.restype=word
x.XChangeProperty.argtypes=[ptr,word,word,word,C.c_int,C.c_int,ptr,C.c_int]
x.XSync.argtypes=[ptr,C.c_int];x.XCloseDisplay.argtypes=[ptr]
display=x.XOpenDisplay(None);assert display
root=x.XDefaultRootWindow(display);manager=x.XCreateSimpleWindow(display,root,0,0,1,1,0,0,0)
def atom(name):return x.XInternAtom(display,name.encode(),0)
def property(window,name,kind,values):
    data=(word*len(values))(*values)
    x.XChangeProperty(display,window,atom(name),atom(kind),32,0,C.cast(data,ptr),len(values))
property(root,'_NET_SUPPORTING_WM_CHECK','WINDOW',[manager])
property(manager,'_NET_SUPPORTING_WM_CHECK','WINDOW',[manager])
property(root,'_NET_SUPPORTED','ATOM',[atom('_NET_WM_FRAME_DRAWN')])
x.XSync(display,0)

sys.path.insert(0,str(ROOT/'runtime'))
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk,GLib,Gdk
if sys.argv[1]=='fixed':
    import window_paint
    window_paint.install();hook=window_paint._HOOK
    window_paint.install();assert window_paint._HOOK==hook
window=Gtk.Window(title='Frame ACK test');label=Gtk.Label();window.add(label)
updates=[];paints=[]
window.connect('draw',lambda *_:(paints.append(len(updates)),False)[1])
def tick():
    updates.append(len(updates));label.set_text(f'Position {len(updates)}');window.queue_draw();return True
def complete():Gtk.main_quit();return False
window.show_all()
assert Gdk.Screen.get_default().supports_net_wm_hint(Gdk.Atom.intern('_NET_WM_FRAME_DRAWN',False))
source=GLib.timeout_add(40,tick);GLib.timeout_add(1200,complete)
Gtk.main();GLib.source_remove(source)
window.destroy();x.XCloseDisplay(display)
assert len(updates)>20,len(updates)
if sys.argv[1]=='baseline':assert len(paints)<5,(len(updates),len(paints))
else:assert len(paints)>20,(len(updates),len(paints))
print(sys.argv[1],f'updates={len(updates)} rendered_frames={len(paints)}',flush=True)
