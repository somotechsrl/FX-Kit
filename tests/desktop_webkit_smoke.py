"""Exercise the desktop renderer and crash recovery without audio or user data.

Run: GDK_BACKEND=x11 xvfb-run -a /usr/bin/python3 tests/desktop_webkit_smoke.py
"""
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
loader = importlib.machinery.SourceFileLoader('fx_kit_desktop', str(ROOT/'bin/fx-kit-gui'))
spec = importlib.util.spec_from_loader(loader.name, loader)
app = importlib.util.module_from_spec(spec)
loader.exec_module(app)
GLib, Gtk, WebKit2 = app.GLib, app.Gtk, app.WebKit2


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        page = b'''<!doctype html><title>Renderer probe</title>
        <style>body{margin:0;height:420px}</style>
        <nav id="chocolate-legend"><button>A</button><button>A</button><button>B</button><button>B</button><button>C</button><button>C</button><button>D</button><button>D</button></nav>
        <button id="control" onclick="window.clicked=true">Control</button>
        <script>window.framesSeen=0;function frame(){framesSeen++;requestAnimationFrame(frame)}frame()</script>'''
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.send_header('Content-Length', str(len(page)))
        self.end_headers()
        self.wfile.write(page)

    def log_message(self, *_):
        pass


server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
app.server_url = lambda: f'http://127.0.0.1:{server.server_port}/#probe'
state = dict(stage=0, pending=False, done=False, error=None, view=None)


def fail(error):
    state['error'] = str(error)
    Gtk.main_quit()


def inspect(view, result, _):
    state['pending'] = False
    try:
        ready = view.evaluate_javascript_finish(result).to_boolean()
        if not ready:
            return
        assert view.get_settings().get_hardware_acceleration_policy() == WebKit2.HardwareAccelerationPolicy.NEVER
        assert os.environ['WEBKIT_SKIA_ENABLE_CPU_RENDERING'] == '1'
        if state['stage'] == 0:
            if view.get_toplevel().get_size()[1] > 500:
                return
            print('PASS: initial desktop height follows compact content without empty footer space', flush=True)
            state['stage'] = 1
            view.evaluate_javascript("window.open('/?panel=help#probe', 'fx-kit-help', 'popup')", -1, None, None, None, None, None)
        elif state['stage'] == 1:
            children = [w for w in Gtk.Window.list_toplevels() if w.get_visible() and w.get_child() != view]
            if not children:
                return
            assert len(children) == 1 and not children[0].get_modal()
            assert children[0].get_transient_for().get_child() == view
            children[0].destroy()
            print('PASS: first-level popup is an independent non-modal GTK window; Main remains interactive', flush=True)
            state['stage'] = 2
            view.terminate_web_process()
            print('PASS: software renderer, live animation and interactive control', flush=True)
        else:
            state['done'] = True
            print('PASS: renderer termination automatically reloads a working interface', flush=True)
            Gtk.main_quit()
    except GLib.Error:
        # Navigation cancels outstanding script evaluation during recovery.
        pass
    except Exception as error:
        fail(error)


def poll():
    windows = [window for window in Gtk.Window.list_toplevels() if window.get_visible()]
    if windows and not state['pending']:
        if state['view'] is None:
            state['view'] = windows[0].get_child()
        view = state['view']
        if isinstance(view, WebKit2.WebView) and not view.is_loading():
            state['pending'] = True
            view.evaluate_javascript(
                "Boolean(window.framesSeen > 2 && document.getElementById('control') && "
                "(document.getElementById('control').click(), window.clicked))",
                -1, None, None, None, inspect, None)
    return GLib.SOURCE_CONTINUE


GLib.timeout_add(250, poll)
GLib.timeout_add_seconds(25, lambda: fail('Desktop renderer recovery timed out'))
try:
    app.main()
finally:
    server.shutdown()
    server.server_close()
assert state['done'] and not state['error'], state
