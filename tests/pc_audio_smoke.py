"""Verify the PC bridge JACK ports and audio transport with synthetic endpoints."""
import os,sys,subprocess,tempfile,time
sys.path.insert(0,'/opt/fx-kit/runtime')
import gi
gi.require_version('Gst','1.0')
from gi.repository import Gst
from pc_audio import pipeline_description
from jack_graph import JackGraph
from tonelib_inputs import available_inputs,default_outputs
Gst.init(None)
os.environ['JACK_DEFAULT_SERVER']='fx_pc_'+str(os.getpid())
with tempfile.TemporaryFile() as log:
    jack=subprocess.Popen(['jackd','-r','-n',os.environ['JACK_DEFAULT_SERVER'],'-d','dummy','-r','48000','-p','256'],stdout=log,stderr=log)
    pipelines=[];graph=None
    try:
        time.sleep(1)
        for direction in ('input','output'):
            description=pipeline_description(direction,'alsa',48000).replace('alsasrc device=default','audiotestsrc is-live=true wave=sine').replace('alsasink device=default','fakesink sync=true name=consumer signal-handoffs=true')
            pipe=Gst.parse_launch(description);pipelines.append(pipe);assert pipe.set_state(Gst.State.PLAYING)!=Gst.StateChangeReturn.FAILURE
        time.sleep(1)
        graph=JackGraph('PCBridgeTest');ports=graph.read()
        sources=[names for label,names in available_inputs(ports) if label=='Ingresso PC']
        targets=default_outputs(ports)
        assert len(sources)==1 and len(sources[0])==len(targets)==2,(sources,targets,list(ports))
        seen=[]
        def received(sink,buffer,pad):
            ok,data=buffer.map(Gst.MapFlags.READ)
            if ok:
                seen.append(any(data.data));buffer.unmap(data)
        pipelines[1].get_by_name('consumer').connect('handoff',received)
        for source,target in zip(sources[0],targets):assert graph.lib.jack_connect(graph.client,source.encode(),target.encode())==0
        time.sleep(.5);assert any(seen),'No audio reached PC output'
        for pipe in pipelines:
            error=pipe.get_bus().pop_filtered(Gst.MessageType.ERROR)
            assert not error,error.parse_error() if error else None
        print('PC bridge: stereo JACK sources, PC default outputs and nonzero audio transport OK')
    finally:
        for pipe in pipelines:pipe.set_state(Gst.State.NULL)
        if graph:graph.close()
        jack.terminate();jack.wait(timeout=5)
