"""Shared application paths and client names for the standalone drum component."""
import os
from pathlib import Path

RUNTIME = Path(os.environ.get('XDG_RUNTIME_DIR', '/tmp'))/f'jack-hooks-{os.getuid()}'
def settings_path():
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'glzoom-kit/drums.json'

SETTINGS = settings_path()
STATUS = RUNTIME/'glzoom-kit.status.json'
LOOPER_SOCKET = RUNTIME/'glzoom-looper.sock'
DRUMS_SOCKET = RUNTIME/'glzoom-drums.sock'
AUDIO_CLIENT = 'GLZoom_Drums'
MIDI_CLIENT = 'TlZoom Drum Clock'
