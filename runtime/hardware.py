"""Shared host ALSA discovery location, separate from device access."""
import os
import re
import shutil
import json
from pathlib import Path

ASOUND_ROOT = Path(os.environ.get('FX_KIT_ASOUND_ROOT', '/proc/asound'))


def audio_input_inventory():
    path=Path(os.environ.get('XDG_RUNTIME_DIR',f'/run/user/{os.getuid()}'))/'fx-kit/audio-inputs.json'
    try:return json.loads(path.read_text()).get('inputs',[])
    except (OSError,ValueError):return []


def capture_stream_format(stream, preferred_rate=None, channels=2):
    capture=stream.partition('Capture:')[2]
    rate_lines=re.findall(r'Rates:\s*([^\n]+)',capture)
    counts=[int(value) for value in re.findall(r'Channels:\s*(\d+)',capture)]
    rates=[int(value) for line in rate_lines for value in re.findall(r'\b\d+\b',line)]
    if not rates or not counts:return None
    continuous=any('continuous' in line for line in rate_lines)
    rate=preferred_rate if preferred_rate and (preferred_rate in rates or continuous and min(rates)<=preferred_rate<=max(rates)) else rates[0]
    return dict(rate=rate,channels=min(channels,max(counts)))


def alsa_capture_format(device, preferred_rate=48000, channels=1, base=None):
    base=ASOUND_ROOT if base is None else Path(base)
    match=re.match(r'^(?:plug)?hw:(?:CARD=)?([^,]+)',device)
    if match:
        for card in base.glob('card[0-9]*'):
            try:
                if match[1] not in (card.name[4:],(card/'id').read_text().strip()):continue
                result=capture_stream_format((card/'stream0').read_text(),preferred_rate,channels)
                if result:return result
            except OSError:continue
    return dict(rate=preferred_rate or 48000,channels=channels)


def alsa_device_label(device, base=None):
    """Resolve a configured ALSA endpoint to its actual sound-card name."""
    base = ASOUND_ROOT if base is None else Path(base)
    match = re.match(r'^(?:plug)?hw:(?:CARD=)?([^,]+)', device)
    if not match:
        return device
    card = match[1]
    try:
        for line in (base/'cards').read_text().splitlines():
            row = re.match(r'\s*(\d+)\s+\[([^]]+)\]\s*:\s*.*?\s+-\s+(.+)', line)
            if row and card in (row[1], row[2].strip()):
                return row[3].strip()
    except OSError:
        pass
    return card


def available_effect_devices(profiles, midi_text=None):
    """Use each profile's hardware names and installed engine command."""
    from alsa_midi import devices
    if midi_text is None:
        try:midi_text=(ASOUND_ROOT/'seq/clients').read_text()
        except OSError:midi_text=''
    result=[]
    for key,profile in profiles.items():
        if profile.get('external_device'):
            available=bool(devices(text=midi_text,names=tuple(profile.get('midi_names',()))))
        else:
            command=profile.get('native_editor',{}).get('command',[])
            available=not command or bool(shutil.which(command[0]))
        if available:result.append(key)
    return result


def usb_pcm_path(client, command):
    """Identify configured hardware PCM endpoints without ALSA card numbers."""
    if '-d' not in command:return None
    match=re.fullmatch(r'hw:CARD=([^,]+),DEV=(\d+)',command[command.index('-d')+1])
    if match is None:return None
    direction='c' if Path(command[0]).name in ('zita-a2j','alsa_in') else 'p'
    return ASOUND_ROOT/match[1]/('pcm'+match[2]+direction)
