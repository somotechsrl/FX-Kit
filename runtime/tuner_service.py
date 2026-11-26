"""Capture only the explicitly selected PLAY source while the tuner is open."""
import json,signal,time
from jack_capture import JackCapture
from pitch_tracker import PitchTracker
from tonelib_inputs import tonelib_inputs,load_controls


def main():
    running=[True]
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:running.__setitem__(0,False))
    capture=None;tracker=PitchTracker()
    try:
        while running[0]:
            try:
                if capture is None:capture=JackCapture('FXKit_Tuner')
                if not capture.graph.alive:capture.close();capture=None;tracker.reset();continue
                graph=capture.graph.read();controls=load_controls();sources=tonelib_inputs(graph,controls=controls)
                if capture.route(sources,graph):tracker.reset()
                samples=capture.samples() if any(sources) else None
                pitch=tracker.update(samples,capture.rate,time.monotonic()) if samples is not None else None
                result=dict(pitch=pitch,input=controls.get('solo') or ' / '.join(sorted(set().union(*sources))),selected=bool(any(sources)))
            except (OSError,ValueError) as exc:
                result=dict(pitch=None,selected=False,error=str(exc))
            print(json.dumps(result),flush=True);time.sleep(.08)
    except BrokenPipeError:pass
    finally:
        if capture:capture.close()

if __name__=='__main__':main()
