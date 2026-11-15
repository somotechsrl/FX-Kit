"""Shared application paths and client names for the standalone drum component."""
import os
from pathlib import Path

RUNTIME = Path(os.environ.get('XDG_RUNTIME_DIR', '/tmp'))/f'jack-hooks-{os.getuid()}'
def settings_path():
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'tonelib-kit/drums.json'

SETTINGS = settings_path()
STATUS = RUNTIME/'tonelib-kit.status.json'
LOOPER_SOCKET = RUNTIME/'tsma-looper.sock'
DRUMS_SOCKET = RUNTIME/'tonelib-drums.sock'
AUDIO_CLIENT = 'Tonelib_Drums'
MIDI_CLIENT = 'Tonelib Drum Clock'
