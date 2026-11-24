"""Application identity, paths and artwork for shared bundle components."""
import json
import os
import sys
from pathlib import Path

BASE=Path(__file__).resolve().parents[1]
APPS=json.loads((BASE/'apps.json').read_text())


def application_id():
    app=os.environ.get('FX_KIT_APP')
    if app in APPS:return app
    for parent in Path(sys.argv[0]).absolute().parents:
        if parent.name in APPS:return parent.name
    return next(iter(APPS))


def application_root():
    if os.environ.get('FX_KIT_ROOT'):return Path(os.environ['FX_KIT_ROOT'])
    app=application_id()
    writable=Path.home()/'.local/share/fx-kit'/app/'kit'
    return writable if writable.exists() else BASE/'apps'/app


def app_icon(app=None):
    app=app or application_id()
    return BASE/'apps'/app/APPS[app]['icon']


def editor_interface(config):
    return config.get("effect_control",{}).get("interface","native")
