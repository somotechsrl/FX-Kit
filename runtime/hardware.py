"""Shared host ALSA discovery location, separate from device access."""
import os
import re
from pathlib import Path

ASOUND_ROOT = Path(os.environ.get('FX_KIT_ASOUND_ROOT', '/proc/asound'))


def usb_pcm_path(client, command):
    """Identify hot-pluggable guitar PCM endpoints without ALSA card numbers."""
    if not client.startswith(('TSMEGA_', 'PocketMaster_')) or '-d' not in command:return None
    match=re.fullmatch(r'hw:CARD=([^,]+),DEV=(\d+)',command[command.index('-d')+1])
    if match is None:return None
    direction='c' if Path(command[0]).name in ('zita-a2j','alsa_in') else 'p'
    return ASOUND_ROOT/match[1]/('pcm'+match[2]+direction)
