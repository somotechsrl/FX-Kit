"""Per-destination output levels and telemetry shared by routing and audio."""
import json,math,time
import device_settings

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
            if isinstance(value,(int,float)) and math.isfinite(value):return max(MIN_DB,min(0.,value))
    return 0.


def set_level(names,db):
    if not names or not math.isfinite(db) or not MIN_DB<=db<=0:raise ValueError('Volume uscita non valido')
    values=[item for item in device_settings.load().get('output_levels',[]) if item.get('ports')!=list(names)]
    values.append(dict(ports=list(names),db=float(db)));device_settings.save(output_levels=values)


def status_path():
    from drums_config import RUNTIME
    return RUNTIME/'output-level.status.json'


def read_state():
    try:
        value=json.loads(status_path().read_text())
        return value if time.time()-value.get('updated',0)<1 else {}
    except (OSError,ValueError):return {}


def destination_routes(ports,config):
    from tonelib_inputs import selected_outputs
    outputs=selected_outputs(ports,config);channels=(outputs+outputs)[:2]
    sources=bus_ports(ports,OUTPUT_CLIENT,True)
    wanted={(source,target) for source,target in zip(sources,channels)}
    existing={(source,target) for source in sources for target in ports[source].get('connections',[])}
    return wanted-existing,existing-wanted
