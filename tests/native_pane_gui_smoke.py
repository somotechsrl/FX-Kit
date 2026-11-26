"""Embedded clients lose decorations once and settle without repeated resizing."""
import os,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
import gi
gi.require_version('Gtk','3.0');gi.require_version('GdkX11','3.0')
from gi.repository import Gtk
import native_pane
from native_editors import NativeEditors
with tempfile.TemporaryDirectory(prefix='fx-pane-test-') as directory:
 root=Path(directory);(root/'config').mkdir();(root/'run').mkdir(mode=0o700)
 (root/'config/openbox.xml').write_bytes((ROOT/'apps/tlzoom-kit/config/openbox.xml').read_bytes())
 window=Gtk.Window();window.show_all();errors=[];calls=[];original=native_pane.call
 def observe(args,**kwargs):
  calls.append(args);return original(args,**kwargs)
 native_pane.call=observe
 def pump(seconds):
  until=time.monotonic()+seconds
  while time.monotonic()<until:
   while Gtk.events_pending():Gtk.main_iteration_do(False)
   time.sleep(.01)
 with (root/'log').open('w') as log:
  manager=NativeEditors(window,root,root/'run',log,errors.append)
  try:
   profile={'native_editor':{'title':'FXKit Native Smoke','command':['/usr/bin/python3','-c',"import gi;gi.require_version('Gtk','3.0');from gi.repository import Gtk;w=Gtk.Window(title='FXKit Native Smoke');w.show_all();Gtk.main()"]}}
   manager.select('smoke',profile);manager.open();pump(3)
   assert manager.pane and manager.pane.window_id,(errors,(root/'log').read_text())
   for width in (1050,848):
    manager.dialog.resize(width,650);pump(.7);calls.clear();pump(.7)
    assert not any('-e' in call for call in calls),calls
    extents=original(['xprop','-id',manager.pane.window_id,'_NET_FRAME_EXTENTS'],env=manager.pane.env).stdout
    assert '= 0, 0, 0, 0' in extents,extents
   assert not errors,errors
   print('Native pane: no decorations and no repeated resizes at 1050/848px OK')
  finally:manager.close();window.destroy();native_pane.call=original
