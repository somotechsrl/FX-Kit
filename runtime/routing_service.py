"""Read JACK away from GTK; do not start a server or change connections."""
import json,time
from jack_graph import JackGraph

def main():
    graph=None
    try:
        graph=JackGraph('FX_Kit_Routings')
        while graph.alive:
            print(json.dumps(dict(ports=graph.read())),flush=True);time.sleep(1)
    except OSError as exc:print(json.dumps(dict(error=str(exc))),flush=True)
    finally:
        if graph:graph.close()

if __name__=='__main__':main()
