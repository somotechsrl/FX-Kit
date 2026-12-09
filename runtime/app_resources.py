"""Application identity, paths and artwork for shared bundle components."""
import json
import os
import sys
from pathlib import Path

PC_CAPTURE_CLIENT='FXKit_PC_in'
DEVICE_CAPTURE_CLIENT='FXKit_Device_in'
PC_PLAYBACK_CLIENT='FXKit_PC_out'
BASE=Path(__file__).resolve().parents[1]
APPS=json.loads((BASE/'apps.json').read_text())


def is_device_capture_client(client):
    return client==DEVICE_CAPTURE_CLIENT or client.startswith(DEVICE_CAPTURE_CLIENT+'_')


def application_id():
    app=os.environ.get('FX_KIT_APP')
    if app in APPS:return app
    for parent in Path(sys.argv[0]).absolute().parents:
        if parent.name in APPS:return parent.name
    return next(iter(APPS))


def application_root():
    if os.environ.get('FX_KIT_ROOT'):return Path(os.environ['FX_KIT_ROOT'])
    app=application_id()
    writable=application_data_home()/app/'kit'
    return writable if writable.exists() else BASE/'apps'/app


def application_data_home():
    return Path(os.environ.get('XDG_DATA_HOME') or Path.home()/'.local/share')/'fx-kit'


def app_icon(app=None):
    app=app or application_id()
    return BASE/'apps'/app/APPS[app]['icon']


def editor_interface(config):
    return config.get("effect_control",{}).get("interface","native")


def routing_modules():
    """Stage metadata follows the same configured clients as the audio engines."""
    from multi_loop import instance,context_name
    profile=APPS[application_id()]
    modules={name:dict(label='Effetti PRE',column=1,order=0,heading='EFFETTI PRE') for name in profile.get('editor_clients',[])}
    for client,label in (('FXKit_Guitarix','Guitarix'),('JUCEJack','ToneLib GFX'),('FXKit_Carla','Carla')):
        if client in modules:modules[client]['label']=label
    modules[profile['drums_client']]=dict(label='Batteria',column=2,order=20,heading='LOOP / BATTERIA')
    modules['FXKit_Tuner']=dict(label='Tuner',column=1,order=30,heading='EFFETTI')
    from output_level import OUTPUT_CLIENT
    modules[OUTPUT_CLIENT]=dict(label='Volume uscite',column=2,transparent=True)
    try:config=json.loads((application_root()/'config/kit.json').read_text())
    except (OSError,ValueError):return modules
    for number in range(1,config.get('instances',1)+1):
        modules[instance(config,number)['config']['jack_client']]=dict(label=context_name(number),column=2,order=number,heading='LOOP / BATTERIA',loop_number=number)
    return modules


def routing_clients():
    return {client:item['label'] for client,item in routing_modules().items()}
