"""Exercise the shared desktop surface with a stopped, disposable Rust engine."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading

ROOT = Path(__file__).resolve().parents[1]
binary = Path(sys.argv[1]).resolve() if len(sys.argv)>1 else ROOT/'target/debug/fx-kit-native'
with tempfile.TemporaryDirectory(prefix='fx-kit-desktop-') as tmp:
    root=Path(tmp)
    env=dict(os.environ,HOME=tmp,XDG_CONFIG_HOME=str(root/'config'),XDG_RUNTIME_DIR=str(root/'run'),GSK_RENDERER='cairo')
    manifest=root/'run/web.json'
    with (root/'engine.log').open('w') as log:
        engine=subprocess.Popen([str(binary.with_name('fx-kit-engine')),'--no-start','--resources',str(ROOT),'--root',str(root/'kit'),'--runtime',str(root/'run'),'--port','0'],env=env,stdout=log,stderr=log)
        try:
            for _ in range(100):
                if manifest.exists():break
                assert engine.poll() is None,(root/'engine.log').read_text()
                time.sleep(.1)
            assert manifest.exists()
            session=json.loads(manifest.read_text())
            class Preview(BaseHTTPRequestHandler):
                def do_GET(self):
                    headers={'Authorization':'Bearer '+session['token']}
                    # The page must start even when its style sheet arrives late.
                    if self.path=='/app.css':time.sleep(1)
                    if self.path.startswith('/api/routing'):
                        body=json.dumps(dict(ports={},matrix={},endpoints=[],candidate=[],monitor=False,bypass_sources=[],bypassed=[],matrix_volumes=[],layout=dict(width=948,height=400,nodes=[],edges=[],headings={},column_x={}))).encode();content='application/json'
                    else:
                        with urllib.request.urlopen(urllib.request.Request(session['origin']+self.path,headers=headers)) as response:
                            body=response.read();content=response.headers.get('Content-Type','application/octet-stream')
                    if self.path=='/api/state':
                        value=json.loads(body);value['engine']['phase']='running'
                        body=json.dumps(value).encode()
                    self.send_response(200);self.send_header('Content-Type',content);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
                def do_POST(self):
                    self.send_error(403,'Read-only fixture')
                def log_message(self,*_):pass
            preview=ThreadingHTTPServer(('127.0.0.1',0),Preview)
            threading.Thread(target=preview.serve_forever,daemon=True).start()
            preview_manifest=root/'preview.json'
            preview_manifest.write_text(json.dumps(dict(origin=f'http://127.0.0.1:{preview.server_port}',token=session['token'])))
            for width in (1500,1180,981,720,390,320):
                subprocess.run(['xvfb-run','-a','-s','-screen 0 1600x1000x24 -nolisten tcp',str(binary),'--session',str(preview_manifest),'--smoke-live',*(['--smoke-popups'] if width==1180 else []),'--width',str(width),'--screenshot',str(ROOT/f'.cache-build/rust-native-{width}.png')],env=env,check=True,timeout=30)
            with urllib.request.urlopen(urllib.request.Request(session['origin']+'/api/state',headers={'Authorization':'Bearer '+session['token']})) as reply:
                assert json.load(reply)['engine']['phase']=='stopped'
        finally:
            if 'preview' in locals():preview.shutdown()
            engine.terminate()
            engine.wait(timeout=10)
