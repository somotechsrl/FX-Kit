"""Per-destination output levels and telemetry shared by routing and audio."""
import hashlib,json,math,time
import device_settings
from audio_format import MAX_GAIN_DB

OUTPUT_CLIENT='FXKit_Output'
MIN_DB=-60.


def bus_ports(ports,client,output):
    return sorted(name for name,data in ports.items() if name.partition(':')[0]==client
                  and bool(data.get('output'))==output and data.get('audio',True))[:2]


def level_db(names,prefs=None):
    prefs=device_settings.load() if prefs is None else prefs
    for item in prefs.get('output_levels',[]):
        if item.get('ports')==list(names):
            value=item.get('db',0.)
            if isinstance(value,(int,float)) and math.isfinite(value):return max(MIN_DB,min(MAX_GAIN_DB,value))
    return 0.


def set_level(names,db):
    if not names or not math.isfinite(db) or not MIN_DB<=db<=MAX_GAIN_DB:raise ValueError('Volume uscita non valido')
    values=[item for item in device_settings.load().get('output_levels',[]) if item.get('ports')!=list(names)]
    values.append(dict(ports=list(names),db=float(db)));device_settings.save(output_levels=values)


def channels_reversed(names,prefs=None):
    prefs=device_settings.load() if prefs is None else prefs
    return len(names)==2 and list(names) in prefs.get('output_channel_swaps',[])


def set_channel_order(names,reverse):
    if len(names)!=2 or len(set(names))!=2 or type(reverse) is not bool:raise ValueError('Scegli un’uscita stereo')
    swaps=[pair for pair in device_settings.load().get('output_channel_swaps',[]) if pair!=list(names)]
    if reverse:swaps.append(list(names))
    device_settings.save(output_channel_swaps=swaps)


def status_path():
    from drums_config import RUNTIME
    return RUNTIME/'output-level.status.json'


def read_state():
    try:
        value=json.loads(status_path().read_text())
        return value if time.time()-value.get('updated',0)<1 else {}
    except (OSError,ValueError):return {}


def destination_client(names):
    identity=json.dumps(names,separators=(',',':')).encode()
    return OUTPUT_CLIENT+'_'+hashlib.blake2s(identity,digest_size=8).hexdigest()


def is_destination_client(client):
    return client.startswith(OUTPUT_CLIENT+'_')


def destination_routes(ports,outputs):
    sources=bus_ports(ports,OUTPUT_CLIENT,True)
    wanted=set()
    owners=set(sources)
    for names in outputs:
        client=destination_client(names)
        inputs=bus_ports(ports,client,False)
        endpoints=bus_ports(ports,client,True)
        owners.update(endpoints)
        wanted.update(zip(sources,inputs))
        ordered=list(reversed(names)) if channels_reversed(names) else names
        wanted.update(zip(endpoints,(ordered+ordered)[:2]))
    existing={(source,target) for source in owners for target in ports[source].get('connections',[])}
    return wanted-existing,existing-wanted
