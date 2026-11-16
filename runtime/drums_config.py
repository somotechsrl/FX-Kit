"""Per-kit names and locations used by the common drums and looper engine."""
import os
from pathlib import Path
from app_resources import APPS, application_id

APP=application_id();INFO=APPS[APP]
RUNTIME=Path(os.environ.get('XDG_RUNTIME_DIR','/tmp'))/('sonicmaster-kit' if APP=='sonicmaster-kit' else f'jack-hooks-{os.getuid()}')


def settings_path():
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/APP/'drums.json'


SETTINGS=settings_path()
STATUS=RUNTIME/('kit.status.json' if APP=='sonicmaster-kit' else APP+'.status.json')
LOOPER_SOCKET=RUNTIME/INFO['looper_socket']
DRUMS_SOCKET=RUNTIME/('drums.sock' if APP=='sonicmaster-kit' else APP.removesuffix('-kit')+'-drums.sock')
AUDIO_CLIENT=INFO['drums_client']
MIDI_CLIENT=INFO['name']+' Drum Clock'
