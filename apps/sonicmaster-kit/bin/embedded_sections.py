"""Persistent section frames on the private Xephyr root, behind embedded apps.

The root background pixmap survives exposures. No overlay obscures the apps or
intercepts their keyboard/pointer input. All outer widths match the GTK panels.
"""
import ctypes as C
import os
from window_layout import framed_sections


class EmbeddedSections:
    def __init__(self, display, authority=None):
        self.x=x=C.CDLL('libX11.so.6')
        ptr,window=C.c_void_p,C.c_ulong
        signatures={
            'XOpenDisplay':([C.c_char_p],ptr),
            'XDefaultRootWindow':([ptr],window),
            'XDefaultScreen':([ptr],C.c_int),
            'XDefaultDepth':([ptr,C.c_int],C.c_int),
            'XCreatePixmap':([ptr,window,C.c_uint,C.c_uint,C.c_uint],window),
            'XCreateGC':([ptr,window,C.c_ulong,ptr],ptr),
            'XSetForeground':([ptr,ptr,C.c_ulong],C.c_int),
            'XFillRectangle':([ptr,window,ptr,C.c_int,C.c_int,C.c_uint,C.c_uint],C.c_int),
            'XSetWindowBackgroundPixmap':([ptr,window,window],C.c_int),
            'XClearWindow':([ptr,window],C.c_int),
            'XFreePixmap':([ptr,window],C.c_int),
            'XFreeGC':([ptr,ptr],C.c_int),
            'XFlush':([ptr],C.c_int),
            'XCloseDisplay':([ptr],C.c_int),
        }
        for name,(args,result) in signatures.items():
            method=getattr(x,name);method.argtypes=args;method.restype=result
        previous=os.environ.get('XAUTHORITY')
        try:
            if authority is not None:os.environ['XAUTHORITY']=str(authority)
            self.display=x.XOpenDisplay(display.encode())
        finally:
            if previous is None:os.environ.pop('XAUTHORITY',None)
            else:os.environ['XAUTHORITY']=previous
        if not self.display:raise RuntimeError('Display delle sezioni non disponibile')
        self.root=x.XDefaultRootWindow(self.display)
        self.depth=x.XDefaultDepth(self.display,x.XDefaultScreen(self.display))
        self.gc=x.XCreateGC(self.display,self.root,0,None)
        self.last=None

    def paint(self,width,height,minimum):
        key=(width,height,minimum)
        if key==self.last:return
        self.last=key
        d,x=self.display,self.x
        pixmap=x.XCreatePixmap(d,self.root,width,height,self.depth)
        def fill(rect,color):
            rx,ry,rw,rh=rect
            x.XSetForeground(d,self.gc,color)
            x.XFillRectangle(d,pixmap,self.gc,rx,ry,max(1,rw),max(1,rh))
        fill((0,0,width,height),0x202225)
        layout=framed_sections(width,height,minimum)
        for name,bg,border,accent in (('editor',0x352d3b,0x786084,0xb29abf),
                                    ('looper',0x393426,0x89774c,0xc2ac72)):
            rx,ry,rw,rh=layout[name]
            fill((rx,ry,rw,rh),border)
            fill((rx+2,ry+2,rw-4,rh-4),bg)
            fill((rx,ry+2,3,rh-4),accent)
        x.XSetWindowBackgroundPixmap(d,self.root,pixmap)
        x.XClearWindow(d,self.root)
        x.XFreePixmap(d,pixmap)
        x.XFlush(d)

    def close(self):
        if self.display:
            self.x.XFreeGC(self.display,self.gc)
            self.x.XCloseDisplay(self.display)
            self.display=None
