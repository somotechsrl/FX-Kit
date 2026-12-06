"""Shared device/audio selection and USB capture discovery."""
import json,os,re,tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from hardware import ASOUND_ROOT

_override=ContextVar('device_settings_path',default=None)


@contextmanager
def using(path):
    token=_override.set(path)
    try:yield
    finally:_override.reset(token)


def isolated_jack():return bool(os.environ.get('FX_KIT_ISOLATED_JACK'))


def settings_path():
    if path:=_override.get():return path
    if path:=os.environ.get('FX_KIT_DEVICE_SETTINGS'):return Path(path)
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'fx-kit/device.json'


def desktop_routing_path():
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'fx-kit/device-desktop-routing.json'


def load():
    try:
        value=json.loads(settings_path().read_text())
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):return {}


def save(**changes):
    path=settings_path();path.parent.mkdir(parents=True,exist_ok=True)
    value=load();value.update(changes)
    with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False) as stream:
        temporary=Path(stream.name);json.dump(value,stream);stream.write('\n')
    try:temporary.replace(path)
    finally:temporary.unlink(missing_ok=True)

def monitor_enabled():
    return load().get('monitor_enabled',True)


def capture_label():
    """Name the shared USB capture bridge from the selected device profile."""
    from app_resources import application_root
    try:
        config=json.loads((application_root()/'config/kit.json').read_text())
        controls=config.get('effect_control',{})
        device=load().get('device',controls.get('default_device'))
        profile=controls.get('devices',{}).get(device,{})
        return profile.get('label','Dispositivo USB')
    except (OSError,ValueError):return 'Dispositivo USB'


def bypassed_sources():
    sources=load().get('bypassed_sources',[])
    return {source for source in sources if isinstance(source,str)} if isinstance(sources,list) else set()


def set_source_bypass(client, bypassed):
    sources=bypassed_sources()
    if bypassed:sources.add(client)
    else:sources.discard(client)
    save(bypassed_sources=sorted(sources))


def capture_device(profile,base=ASOUND_ROOT):
    """Read stable ALSA card IDs and the actual capture sample rate after hotplug."""
    matches=[];names=profile.get('audio_names',[])
    if not names:return None
    for card in base.glob('card[0-9]*'):
        try:
            stream=(card/'stream0').read_text()
            if not any(name.casefold() in stream.splitlines()[0].casefold() for name in names):continue
            capture=stream.partition('Capture:')[2]
            rates=re.search(r'Rates:\s*(\d+)',capture);channels=re.search(r'Channels:\s*(\d+)',capture)
            if not rates or not channels:continue
            matches.append(dict(device='hw:CARD='+(card/'id').read_text().strip()+',DEV=0',rate=int(rates[1]),channels=min(2,int(channels[1]))))
        except OSError:continue
    return matches[0] if len(matches)==1 else None
