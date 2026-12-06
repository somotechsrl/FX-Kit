"""Supervise the native JACK output stage and persist per-destination gain."""
import argparse,json,math,signal,time
from app_resources import application_root
from jack_graph import JackGraph
from output_engine import OutputEngine,library_path
from output_level import MIN_DB,level_db,status_path,destination_routes,destination_client
from tonelib_inputs import selected_outputs


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--library',default=str(library_path()))
    args=parser.parse_args();running=[True];engine=None;graph=None;retry=0;issue=''
    destinations={};publish=0
    config=json.loads((application_root()/'config/kit.json').read_text())
    target=status_path();target.parent.mkdir(parents=True,exist_ok=True)
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:running.__setitem__(0,False))
    try:
        while running[0]:
            now=time.monotonic()
            try:
                if engine is None and now>=retry:
                    engine=OutputEngine(args.library);engine.gain(1.)
                    graph=JackGraph('FXKit_Output_Control');issue=''
                if engine is not None:
                    if not graph.alive or not engine.alive:raise OSError('JACK non disponibile')
                    ports=graph.read()
                    selected=selected_outputs(ports,config)
                    keys={tuple(names) for names in selected}
                    for names in destinations.keys()-keys:destinations.pop(names).close()
                    for names in keys-destinations.keys():
                        destinations[names]=OutputEngine(args.library,destination_client(names))
                    for names,stage in destinations.items():
                        if not stage.alive:raise OSError('Uscita JACK non disponibile')
                        db=level_db(names)
                        stage.gain(0. if db<=MIN_DB else 10**(db/20))
                    add,remove=destination_routes(graph.read(),selected)
                    for fn,edges in ((graph.lib.jack_disconnect,remove),(graph.lib.jack_connect,add)):
                        for source,dest in edges:fn(graph.client,source.encode(),dest.encode())
            except (OSError,ValueError,RuntimeError) as exc:
                issue=str(exc);retry=now+1
                for stage in destinations.values():stage.close()
                destinations.clear()
                if engine is not None:engine.close();engine=None
                if graph is not None:graph.close();graph=None
            if now-publish>=.1:
                outputs=[dict(ports=list(names),peaks=[20*math.log10(peak) if peak>1e-6 else -121.
                                                     for peak in stage.peaks()])
                         for names,stage in sorted(destinations.items())]
                data=dict(ready=engine is not None,outputs=outputs,error=issue,updated=time.time())
                if graph is not None and graph.alive:
                    data['jack']=graph.timing()
                temporary=target.with_suffix('.tmp');temporary.write_text(json.dumps(data));temporary.replace(target);publish=now
            time.sleep(.03)
    finally:
        for stage in destinations.values():stage.close()
        if engine is not None:engine.close()
        if graph is not None:graph.close()
        target.unlink(missing_ok=True)


if __name__=='__main__':main()
