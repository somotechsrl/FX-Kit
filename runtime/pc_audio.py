"""Bridge the PC default devices to internal JACK without changing desktop routing."""
import os,signal,time
from pathlib import Path
from app_resources import PC_CAPTURE_CLIENT,PC_PLAYBACK_CLIENT
import gi
gi.require_version('Gst','1.0')
from gi.repository import Gst


def backend(runtime):
    if (runtime/'pulse/native').exists():return 'pulse'
    if (runtime/'pipewire-0').exists():return 'pipewire'
    return 'alsa'


def pipeline_description(direction,driver,rate):
    caps=f'audio/x-raw,rate={rate},channels=2'
    source={'pulse':'pulsesrc','pipewire':'pipewiresrc','alsa':'alsasrc device=default'}[driver]
    sink={'pulse':'pulsesink','pipewire':'pipewiresink','alsa':'alsasink device=default'}[driver]
    if direction=='input':return f'{source} ! audioconvert ! audioresample ! {caps} ! jackaudiosink connect=none client-name={PC_CAPTURE_CLIENT}'
    return f'jackaudiosrc connect=none client-name={PC_PLAYBACK_CLIENT} ! {caps} ! queue ! audioconvert ! audioresample ! {sink}'


def main():
    Gst.init(None);running=[True];pipes={};retry={};current=None
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:running.__setitem__(0,False))
    runtime=Path(os.environ.get('XDG_RUNTIME_DIR','/tmp'))
    from app_resources import application_root
    import json
    rate=json.loads((application_root()/'config/kit.json').read_text())['sample_rate']
    if backend(runtime)=='alsa':
        from jack_graph import JackGraph
        try:
            graph=JackGraph('FXKit_PC_Check')
            try:ports=graph.read()
            finally:graph.close()
            # Native JACK already owns the sound card. Reuse its hardware ports.
            hardware=[ports.get(f'system:playback_{i}') for i in (1,2)]
            if all(port is not None and not port.get('dummy') for port in hardware):return
        except OSError:pass
    try:
        while running[0]:
            driver=backend(runtime)
            if driver!=current:
                for pipe in pipes.values():pipe.set_state(Gst.State.NULL)
                pipes.clear();retry.clear();current=driver
            for direction in ('input','output'):
                pipe=pipes.get(direction)
                if pipe:
                    message=pipe.get_bus().pop_filtered(Gst.MessageType.ERROR|Gst.MessageType.EOS)
                    if message:
                        if message.type==Gst.MessageType.ERROR:print(direction,message.parse_error(),flush=True)
                        pipe.set_state(Gst.State.NULL);del pipes[direction];retry[direction]=time.monotonic()+3
                elif time.monotonic()>=retry.get(direction,0):
                    try:
                        pipe=Gst.parse_launch(pipeline_description(direction,driver,rate));pipes[direction]=pipe
                        pipe.set_state(Gst.State.PLAYING)
                    except Exception as exc:print(direction,exc,flush=True);retry[direction]=time.monotonic()+3
            time.sleep(.2)
    finally:
        for pipe in pipes.values():pipe.set_state(Gst.State.NULL)


if __name__=='__main__':main()
