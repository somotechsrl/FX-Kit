"""Supervise the native JACK output stage and persist per-destination gain."""
import argparse,json,math,signal,time
from app_resources import application_root
from jack_graph import JackGraph
from output_engine import OutputEngine,library_path
from output_level import MIN_DB,level_db,status_path,destination_routes
from tonelib_inputs import selected_outputs


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--library',default=str(library_path()))
    args=parser.parse_args();running=[True];engine=None;graph=None;retry=0;issue='';peaks=[None,None]
    selected=[];last_selected=None;publish=0
    config=json.loads((application_root()/'config/kit.json').read_text())
    target=status_path();target.parent.mkdir(parents=True,exist_ok=True)
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:running.__setitem__(0,False))
    try:
        while running[0]:
            now=time.monotonic()
            try:
                if engine is None and now>=retry:
                    engine=OutputEngine(args.library);graph=JackGraph('FXKit_Output_Control');issue='';last_selected=None
                if engine is not None:
                    if not graph.alive or not engine.alive:raise OSError('JACK non disponibile')
                    ports=graph.read();selected=selected_outputs(ports,config)
                    db=level_db(selected);desired=0. if not selected or db<=MIN_DB else 10**(db/20)
                    changed=selected!=last_selected
                    if changed:peaks=[None,None];last_selected=list(selected)
                    engine.gain(desired,reset=changed)
                    add,remove=destination_routes(ports,config)
                    for fn,edges in ((graph.lib.jack_disconnect,remove),(graph.lib.jack_connect,add)):
                        for source,dest in edges:fn(graph.client,source.encode(),dest.encode())
                    if now-publish>=.1:
                        peaks=[20*math.log10(peak) if peak>1e-6 else -121. for peak in engine.peaks()]
            except (OSError,ValueError,RuntimeError) as exc:
                issue=str(exc);peaks=[None,None];retry=now+1
                if engine is not None:engine.close();engine=None
                if graph is not None:graph.close();graph=None
            if now-publish>=.1:
                data=dict(ready=engine is not None,ports=selected,peaks=peaks,error=issue,updated=time.time())
                temporary=target.with_suffix('.tmp');temporary.write_text(json.dumps(data));temporary.replace(target);publish=now
            time.sleep(.03)
    finally:
        if engine is not None:engine.close()
        if graph is not None:graph.close()
        target.unlink(missing_ok=True)


if __name__=='__main__':main()
