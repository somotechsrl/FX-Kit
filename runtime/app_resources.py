"""Application identity, paths and artwork for shared bundle components."""
import json
import os
import sys
from pathlib import Path

PC_CAPTURE_CLIENT='FXKit_PC_in'
PC_PLAYBACK_CLIENT='FXKit_PC_out'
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


def routing_clients():
    """Names owned by this kit, from the same configuration as its audio engines."""
    from multi_loop import instance
    profile=APPS[application_id()]
    clients={name:'Effetti' for name in profile.get('editor_clients',[])}
    clients[profile['drums_client']]='Batteria'
    clients['FXKit_Tuner']='Tuner'
    try:config=json.loads((application_root()/'config/kit.json').read_text())
    except (OSError,ValueError):return clients
    for number in range(1,config.get('instances',1)+1):clients[instance(config,number)['config']['jack_client']]=f'Loop {number}'
    return clients
