"""Shared device/audio selection and USB capture discovery."""
import json,os,re,tempfile
from pathlib import Path
from hardware import ASOUND_ROOT


def settings_path():return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'fx-kit/device.json'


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


def audio_inputs(graph,config):
    """External JACK output pairs; never offer the kit's own returns as inputs."""
    from multi_loop import instance
    from app_resources import APPS,application_id
    excluded={instance(config,i)['config']['jack_client'] for i in range(1,config.get('instances',1)+1)}
    excluded.update((APPS[application_id()]['drums_client'],'FXKit_Device_in'))
    available={p for p,data in graph.items() if data.get('output') and p.partition(':')[0] not in excluded
               and not re.search(r'(?i)ardour.*:FX-Kit/',p)}
    used=set();result=[]
    for port in sorted(available):
        if port in used:continue
        companion=None
        for left,right in (('_1','_2'),('_FL','_FR'),(' 1',' 2'),('_L','_R')):
            if port.endswith(left):companion=port[:-len(left)]+right;break
        ports=[port,companion] if companion in available else [port,port]
        used.update(ports);result.append(dict(id='jack:'+port,label=port,ports=ports))
    return result
