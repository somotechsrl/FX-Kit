"""Discover or start the local FX-Kit server for either Linux client."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import time
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler


def session(path):
    try:
        data = json.loads(path.read_text())
        parsed = urlsplit(data['origin'])
        if parsed.scheme != 'http' or parsed.netloc != f'127.0.0.1:{parsed.port}' or not parsed.port or parsed.path:
            return None
        request = Request(data['origin']+'/api/state', headers={'Authorization': 'Bearer '+data['token']})
        with build_opener(ProxyHandler({})).open(request, timeout=1) as response:
            if response.status == 200:
                origin = data.get('public_origin', data['origin'])
                public = urlsplit(origin)
                if (public.scheme != 'http' or not public.hostname or public.port != parsed.port
                        or public.username or public.password or public.path or public.query or public.fragment):
                    return None
                return origin+'/#'+data['token']
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


def server_url():
    runtime = Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')) / 'fx-kit'
    runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
    manifest = runtime / 'web.json'
    with (runtime / 'server-start.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        url = session(manifest)
        if url:
            return url
        subprocess.run(['/usr/bin/fx-kit', 'server'], check=True, timeout=60)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            url = session(manifest)
            if url:
                return url
            time.sleep(.2)
        raise RuntimeError('Il server locale FX-Kit non risponde.')
