"""Protect a private native audio editor from accidental desktop window closure."""
import json
from pathlib import Path
import signal
import sys
import gi

gi.require_version('Gtk', '3.0')
gi.require_version('GdkX11', '3.0')
from gi.repository import GLib, Gtk
from app_resources import app_icon
from native_pane import NativePane, host_visual
from window_header import window_header


def main():
    root, runtime, metadata = map(Path, sys.argv[1:4])
    title, editor_title = sys.argv[4:6]
    window = Gtk.Window(title=title)
    window.set_default_size(1100, 760)
    window.get_style_context().add_class("fx-kit-native-shell")
    window.set_titlebar(window_header(title, app_icon(), closable=False))
    window.connect('delete-event', lambda *_: (window.iconify(), True)[1])
    window.connect('destroy', Gtk.main_quit)
    pane = NativePane('editor', None, editor_title, (640, 360), root, runtime, sys.stderr,
                      allow_untitled=True)
    pane.set_visual(host_visual(window))
    window.add(pane)
    window.show_all()
    try:
        pane.start(window)
        temporary = metadata.with_suffix('.tmp')
        temporary.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(dict(display=pane.display, xauthority=pane.env['XAUTHORITY'],
                                            window=hex(window.get_window().get_xid()))))
        temporary.replace(metadata)
        def tick():
            pane.tick()
            return GLib.SOURCE_CONTINUE
        GLib.timeout_add(100, tick)
        for sig in (signal.SIGTERM, signal.SIGINT):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, lambda: (Gtk.main_quit(), False)[1])
        Gtk.main()
    finally:
        metadata.unlink(missing_ok=True)
        pane.close()


if __name__ == '__main__':
    main()
