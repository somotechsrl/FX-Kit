"""Own optional vendor editor processes without a GTK window in the server."""
import json
import os
import re
from pathlib import Path
import secrets
import signal
import subprocess
import time

from native_process import close_process
from x11_windows import call, editor_windows, has_title, iconify_window, remove_decorations


class EditorProcess:
    def __init__(self, device, profile, root, runtime, log):
        self.device = device
        self.profile = profile
        self.root, self.runtime, self.log = root, runtime, log
        self.config = profile['native_editor']
        self.process = self.display = self.wm = None
        self.window = self.outer_window = self.auth = None
        self.session = root / 'state/native' / (device + '.json')
        self.desktop = dict(os.environ)
        self.env = self.desktop.copy()
        self.want_visible = False
        self.screen_size = None
        self.next_resize = 0
        self.display_title = f'FX-Kit · {self.config["title"]} ({os.getpid()}/{device})'
        self.private = profile.get('backend') == 'tonelib-gfx' or not self.desktop.get('DISPLAY')

    @property
    def alive(self):
        return self.process is not None and self.process.poll() is None and (
            self.display is None or self.display.poll() is None)

    def private_display(self):
        desktop = bool(self.desktop.get('DISPLAY'))
        if desktop:
            viewport = self.session.with_name(self.device + '-viewport.json')
            viewport.unlink(missing_ok=True)
            self.display = subprocess.Popen([
                '/usr/bin/python3', str(Path(__file__).with_name('native_editor_shell.py')),
                str(self.root), str(self.runtime), str(viewport), self.display_title,
                self.config.get('window_title', self.config['title']),
            ], env=dict(self.desktop, GDK_BACKEND='x11'), stdout=self.log, stderr=subprocess.STDOUT)
            deadline = time.monotonic() + 10
            while self.display.poll() is None and time.monotonic() < deadline:
                try:
                    data = json.loads(viewport.read_text())
                    self.env.update(DISPLAY=data['display'], XAUTHORITY=data['xauthority'])
                    self.outer_window = data['window']
                    self.present()
                    return
                except (OSError, ValueError, KeyError):
                    time.sleep(.05)
            raise OSError('Finestra protetta dell’editor non disponibile')
        for number in range(90, 150):
            if Path(f'/tmp/.X{number}-lock').exists() or Path(f'/tmp/.X11-unix/X{number}').exists():
                continue
            display = f':{number}'
            self.auth = self.runtime / f'{self.device}-{os.getpid()}.auth'
            self.auth.touch(mode=0o600)
            call(['xauth', '-f', str(self.auth), 'add', display, '.', secrets.token_hex(16)], check=True)
            command = (['Xephyr', display, '-screen', '1100x720', '-resizeable', '-no-host-grab',
                        '-title', self.display_title] if desktop else
                       ['Xvfb', display, '-screen', '0', '1200x800x24'])
            self.display = subprocess.Popen(
                [*command, '-nolisten', 'tcp', '-auth', str(self.auth), '-noreset'],
                stdout=self.log, stderr=subprocess.STDOUT,
            )
            self.env.update(DISPLAY=display, XAUTHORITY=str(self.auth))
            deadline = time.monotonic() + 3
            while self.display.poll() is None and time.monotonic() < deadline:
                if call(['xprop', '-root'], env=self.env).returncode == 0:
                    self.wm = subprocess.Popen(['openbox', '--sm-disable'], env=self.env,
                                               stdout=self.log, stderr=subprocess.STDOUT)
                    return
                time.sleep(.05)
            close_process(self.display, timeout=1)
        raise OSError('Display privato dell’editor non disponibile')

    def open(self, automatic=False):
        if not automatic and not self.desktop.get('DISPLAY'):
            raise RuntimeError('Editor disponibile da una sessione grafica locale')
        self.want_visible = not automatic
        if self.alive:
            self.present()
            return
        self.close()
        if self.profile.get('native_engine'):
            from jack_graph import JackGraph
            graph = JackGraph('FXKit_NativeCheck')
            try:
                if any(port in graph.read() for port in self.profile.get('audio_editor', {}).get('inputs', ())):
                    raise RuntimeError('Le porte audio dell’editor sono già in uso')
            finally:
                graph.close()
        try:
            if self.private:
                self.private_display()
            self.env.update(self.config.get('env', {}), FX_KIT_USER_HOME=str(Path.home()))
            if self.profile.get('native_engine'):
                settings = Path(self.profile.get('engine_home', self.root / 'state/native' / self.device))
                settings.mkdir(parents=True, exist_ok=True)
                self.env.update(HOME=str(settings), XDG_CONFIG_HOME=str(settings / '.config'))
            self.process = subprocess.Popen(self.config['command'], env=self.env, stdout=self.log,
                                            stderr=subprocess.STDOUT, start_new_session=True)
            if self.profile.get('native_engine'):
                from processor_ownership import register
                register(self.root, self.process.pid, self.profile.get('audio_editor', {}))
        except Exception:
            self.close()
            raise

    def present(self):
        window = self.outer_window if self.private else self.window
        if window and self.want_visible:
            call(['wmctrl', '-ia', window], env=self.desktop)
        elif window:
            iconify_window(window, self.desktop)

    def park(self):
        self.want_visible = False
        self.present()

    def fit_private_window(self):
        now = time.monotonic()
        if now < self.next_resize:
            return
        self.next_resize = now + .25
        root = call(['xwininfo', '-root'], env=self.env).stdout
        size = re.search(r'Width:\s*(\d+)\s+Height:\s*(\d+)', root)
        if not size or size.groups() == self.screen_size:
            return
        window = call(['xwininfo', '-id', self.window], env=self.env).stdout
        actual = re.search(r'Width:\s*(\d+)\s+Height:\s*(\d+)', window)
        if actual and actual.groups() == size.groups() and '-geometry ' + 'x'.join(size.groups()) + '+0+0' in window:
            self.screen_size = size.groups()
            return
        width, height = size.groups()
        call(['wmctrl', '-ir', self.window, '-e', f'0,0,0,{width},{height}'], env=self.env)

    def poll(self):
        if not self.alive:
            if self.process is not None:
                self.close()
            return
        if self.private and self.desktop.get('DISPLAY') and self.outer_window is None:
            for row in call(['wmctrl', '-lpG'], env=self.desktop).stdout.splitlines():
                fields = row.split(None, 8)
                if len(fields) == 9 and has_title(fields, self.display_title, self.desktop):
                    self.outer_window = fields[0]
                    self.present()
                    break
        if self.window is None:
            title = self.config.get('window_title', self.config['title'])
            match = next(editor_windows(title, self.env, pids=(str(self.process.pid),),
                                        allow_untitled=self.config.get('allow_untitled', False)), None)
            if match:
                self.window = match[0]
                if self.private and self.desktop.get('DISPLAY'):
                    remove_decorations(self.window, self.env)
                elif not self.private:
                    self.present()
        if self.window and (self.private or self.profile.get('native_engine')):
            if self.private and self.desktop.get('DISPLAY') and (self.want_visible or self.screen_size is None):
                self.fit_private_window()
            self.session.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.session.with_suffix('.tmp')
            temporary.write_text(json.dumps(dict(
                updated=time.time(), visible=self.want_visible, display=self.env['DISPLAY'],
                xauthority=self.env.get('XAUTHORITY'), window=int(self.window, 16), pid=self.process.pid,
            )))
            temporary.replace(self.session)

    def close(self):
        self.session.unlink(missing_ok=True)
        window = None if self.profile.get('backend') == 'carla' else self.window
        close_process(self.process, window=window, env=self.env)
        if self.process:
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        for child in (self.wm, self.display):
            close_process(child, timeout=5)
        if self.auth:
            self.auth.unlink(missing_ok=True)
        self.process = self.wm = self.display = None
        self.window = self.outer_window = self.auth = self.screen_size = None
        self.next_resize = 0
        self.env = self.desktop.copy()


class EditorProcesses:
    def __init__(self, root, runtime, log):
        self.args = (root, runtime, log)
        self.editors = {}
        self.current = None

    def select(self, device, profile):
        if self.current and self.current.device != device:
            self.current.park()
        if not profile.get('native_editor'):
            self.current = None
            return
        if device not in self.editors:
            self.editors[device] = EditorProcess(device, profile, *self.args)
        self.current = self.editors[device]

    def open(self, automatic=False):
        if self.current is None:
            raise ValueError('Editor nativo non previsto')
        self.current.open(automatic=automatic)

    def poll(self):
        for editor in self.editors.values():
            editor.poll()

    def close(self):
        for editor in self.editors.values():
            editor.close()
        self.editors.clear()
        self.current = None
