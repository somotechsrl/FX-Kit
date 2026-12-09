"""Configurable HTTP transport. The injected controller owns all audio logic."""
from concurrent.futures import Future, TimeoutError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import secrets
import socket
import ipaddress
import threading
import tempfile
import shutil
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from i18n import catalog, language
from platform_info import application_title

ASSETS = Path(__file__).with_name('web')


def localized_index(code):
    from html import escape
    messages = catalog(code)
    template = (ASSETS / 'index.html').read_text()
    version = os.environ.get('FX_KIT_RUNTIME_VERSION')
    title=application_title('FX-Kit '+version if version else 'FX-Kit Web')
    template = template.replace('<title>FX-Kit Web</title>', f'<title>{escape(title)}</title>')
    template = template.replace('<h1>FX-Kit</h1>',f'<h1>{escape(application_title())}</h1>')
    template = template.replace('lang="it"', f'lang="{code}"').replace('/locale.js"', f'/locale.js?lang={code}"')
    template = re.sub(r'(aria-label|title|placeholder)="([^"]+)"',
                      lambda match: f'{match[1]}="{escape(messages.get(match[2], match[2]), quote=True)}"', template)
    return re.sub(r'>(\s*)([^<>]*?)(\s*)<',
                  lambda match: f'>{match[1]}{escape(messages[match[2]])}{match[3]}<'
                  if match[2] in messages else match[0], template)


class MainThreadController:
    """Serialize engine access on its event loop, with cancellation before execution."""
    def __init__(self, controller, schedule):
        self.controller = controller
        self.schedule = schedule

    def call(self, operation, value=None):
        result = Future()

        def execute():
            if not result.set_running_or_notify_cancel():
                return False
            try:
                result.set_result(getattr(self.controller, operation)(value))
            except Exception as exc:
                result.set_exception(exc)
            return False

        self.schedule(execute)
        try:
            return result.result(timeout=5)
        except TimeoutError:
            result.cancel()
            raise RuntimeError('Motore occupato: attendi e verifica lo stato prima di ripetere') from None


def persistent_token(path):
    """Keep a paired LAN browser valid across service and appliance restarts."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        token = path.read_text().strip()
    else:
        token = secrets.token_urlsafe(32)
        with os.fdopen(fd, 'w') as stream:
            stream.write(token + '\n')
    if not re.fullmatch(r'[A-Za-z0-9_-]{43}', token):
        raise ValueError('Token Web non valido: ' + str(path))
    path.chmod(0o600)
    return token


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 8

    def __init__(self, controller, port=17890, host='127.0.0.1', token=None):
        address = ipaddress.IPv4Address(host)
        if str(address) not in ('127.0.0.1', '0.0.0.0'):
            raise ValueError('Indirizzo Web non valido: usa 127.0.0.1 oppure 0.0.0.0')
        self.controller = controller
        self.token = token or secrets.token_urlsafe(32)
        self.slots = threading.BoundedSemaphore(8)
        super().__init__((str(address), port), Handler)
        self.origin = 'http://127.0.0.1:' + str(self.server_port)
        self.public_host = socket.gethostname() + '.local' if address.is_unspecified else str(address)
        self.public_origin = 'http://' + self.public_host + ':' + str(self.server_port)

    @property
    def url(self):
        return self.public_origin + '/#' + self.token

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            request.close()
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(8)
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    server_version = 'FX-Kit-Web'

    def log_message(self, *_):
        pass  # URLs and authorization headers must never enter logs.

    def reply(self, status, value, content_type='application/json; charset=utf-8'):
        payload = json.dumps(value, allow_nan=False).encode() if content_type.startswith('application/json') else value
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(payload)

    def permitted(self, authenticated=False):
        authority = self.headers.get('Host')
        allowed = {self.connection.getsockname()[0] + ':' + str(self.server.server_port),
                   self.server.public_host + ':' + str(self.server.server_port)}
        if authority not in allowed:
            self.reply(403, {'error': 'Host non consentito'})
            return False
        origin = self.headers.get('Origin')
        if origin is not None and origin != 'http://' + authority:
            self.reply(403, {'error': 'Origine non consentita'})
            return False
        if authenticated:
            supplied = self.headers.get('Authorization', '')
            if not secrets.compare_digest(supplied.encode(), ('Bearer ' + self.server.token).encode()):
                self.reply(401, {'error': 'Apri FX-Kit Web dal collegamento locale'})
                return False
        return True

    def do_GET(self):
        request = urlsplit(self.path)
        path = request.path
        if not self.permitted(path.startswith('/api/')):
            return
        operations = {'/api/state': 'snapshot', '/api/catalog': 'catalog', '/api/routing': 'routing'}
        if path in operations:
            self.invoke(operations[path], path == '/api/routing' and
                        parse_qs(request.query).get('matrix') == ['1'])
            return
        if path in ('/', '/locale.js'):
            code = language(parse_qs(request.query).get('lang', [''])[0],
                            self.headers.get('Accept-Language', ''))
            if path == '/':
                self.reply(200, localized_index(code).encode(), 'text/html; charset=utf-8')
            else:
                locale = json.dumps(dict(language=code, messages=catalog(code)))
                self.reply(200, f'window.fxKitLocale = {locale};'.encode(), 'text/javascript; charset=utf-8')
            return
        files = {'/app.js': ('app.js', 'text/javascript; charset=utf-8'),
                 '/app.css': ('app.css', 'text/css; charset=utf-8'),
                 '/icon.png': ('../fx-kit.png', 'image/png')}
        if path not in files:
            self.reply(404, {'error': 'Risorsa non disponibile'})
            return
        name, kind = files[path]
        self.reply(200, (ASSETS / name).read_bytes(), kind)

    def do_POST(self):
        if not self.permitted(True):
            return
        if self.path in ('/api/scene/import', '/api/scene/export'):
            self.scene_transfer()
            return
        if self.path != '/api/command':
            self.reply(404, {'error': 'Comando non disponibile'})
            return
        try:
            if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                raise ValueError('Usa un comando JSON')
            if self.headers.get('Transfer-Encoding'):
                raise ValueError('Trasferimento non supportato')
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 65536:
                raise ValueError('Dimensione comando non valida')
            value = json.loads(self.rfile.read(length), parse_constant=lambda _: None)
            if not isinstance(value, dict):
                raise ValueError('Comando non valido')
        except (ValueError, UnicodeError) as exc:
            self.reply(400, {'error': str(exc)})
            return
        self.invoke('command', value)

    def scene_transfer(self):
        from scene_archive import MAX_ARCHIVE_BYTES
        path=None
        try:
            if self.headers.get('Transfer-Encoding'):
                raise ValueError('Trasferimento non supportato')
            length=int(self.headers.get('Content-Length','0'))
            importing=self.path.endswith('/import')
            if not 0 < length <= (MAX_ARCHIVE_BYTES if importing else 65536):
                raise ValueError('Dimensione archivio non valida')
            expected='application/octet-stream' if importing else 'application/json'
            if self.headers.get('Content-Type','').split(';')[0]!=expected:
                raise ValueError('Formato trasferimento non valido')
            if importing:
                if shutil.disk_usage(tempfile.gettempdir()).free < length+64*1024**2:
                    raise ValueError('Spazio insufficiente per importare')
                with tempfile.NamedTemporaryFile(prefix='fx-kit-import-',suffix='.fxloop',delete=False) as upload:
                    path=Path(upload.name)
                    remaining=length
                    while remaining:
                        block=self.rfile.read(min(1024**2,remaining))
                        if not block:raise ValueError('Trasferimento incompleto')
                        upload.write(block);remaining-=len(block)
                result=self.server.controller.call('scene_import',str(path))
                path=None  # The shared scene worker now owns cleanup.
                self.reply(200,result)
            else:
                value=json.loads(self.rfile.read(length))
                if not isinstance(value,dict):raise ValueError('Comando non valido')
                with tempfile.TemporaryDirectory(prefix='fx-kit-export-') as directory:
                    value['path']=str(Path(directory)/'master-loop.fxloop')
                    future=self.server.controller.call('scene_export',value)
                    try:archive=future.result(timeout=120)
                    except TimeoutError:
                        # Do not remove the destination while its worker is writing.
                        future.result()
                        raise RuntimeError('Esportazione scaduta: riprova') from None
                    self.send_response(200)
                    self.send_header('Content-Type','application/octet-stream')
                    self.send_header('Content-Disposition','attachment; filename="master-loop.fxloop"')
                    self.send_header('Content-Length',str(archive.stat().st_size))
                    self.send_header('Cache-Control','no-store')
                    self.end_headers()
                    with archive.open('rb') as source:shutil.copyfileobj(source,self.wfile)
        except (ValueError,TypeError,KeyError) as exc:self.reply(400,{'error':str(exc)})
        except (OSError,RuntimeError) as exc:self.reply(409,{'error':str(exc)})
        finally:
            if path is not None:path.unlink(missing_ok=True)

    def invoke(self, operation, value=None):
        try:
            self.reply(200, self.server.controller.call(operation, value))
        except (ValueError, KeyError, TypeError) as exc:
            self.reply(400, {'error': str(exc)})
        except (OSError, RuntimeError) as exc:
            self.reply(409, {'error': str(exc)})
        except Exception:
            self.reply(500, {'error': 'Operazione non riuscita: controlla il motore locale'})


def start(controller, schedule, manifest, port=17890, host='127.0.0.1'):
    token = None
    if host == '0.0.0.0':
        config = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')
        token = persistent_token(config/'fx-kit/web-token')
    server = LocalServer(MainThreadController(controller, schedule), port, host, token)
    thread = threading.Thread(target=server.serve_forever, name='FX-Kit HTTP', daemon=True)
    thread.start()
    manifest = Path(manifest)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    # Session metadata, never application persistence; private to this local user.
    temporary = manifest.with_suffix('.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump({'origin': server.origin, 'public_origin': server.public_origin,
                   'token': server.token, 'pid': os.getpid()}, stream)
    temporary.replace(manifest)
    return server
