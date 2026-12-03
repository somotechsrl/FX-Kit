"""Shared desktop-audio transport discovery and user-facing bridge identity."""
import os
from pathlib import Path


def runtime_directory():
    return Path(os.environ.get('XDG_RUNTIME_DIR','/tmp'))


def backend(runtime):
    runtime=Path(runtime)
    if (runtime/'pulse/native').exists():return 'pulse'
    if (runtime/'pipewire-0').exists():return 'pipewire'
    return 'alsa'


def bridge_label(runtime=None):
    runtime=runtime_directory() if runtime is None else Path(runtime)
    driver=backend(runtime)
    # PipeWire's Pulse-compatible transport still belongs to the desktop
    # PipeWire bridge. JACK client names remain stable for saved routings.
    if driver=='pipewire' or driver=='pulse' and (runtime/'pipewire-0').exists():return 'PipeWire'
    return 'PulseAudio' if driver=='pulse' else 'PC'
