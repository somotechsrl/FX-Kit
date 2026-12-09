"""Independent opt-in effects racks between audio sources and the output mixer."""
import json
import os
from pathlib import Path

DRUMS='drums'


def drum_sources(graph,client):
    return [(port,2 if port.endswith(('_2','_FR')) else 1) for port,data in graph.items()
            if port.startswith(client+':') and data.get('output') and data.get('audio',True)]


class Rack:
    def __init__(self,number):
        self.number=number
        self.client=f'FXKit_PostFX_{number}'
        self.device=f'post-fx-{number}'
        self.process='fx-post-fx-dr' if number==DRUMS else f'fx-post-fx-{number}'
        from multi_loop import context_name
        self.title='Batteria' if number==DRUMS else context_name(number)
        self.label='Post FX' if number==DRUMS else f'Post FX {number}'
        self.inputs=tuple(f'{self.client}:audio-in{i}' for i in (1,2))
        self.outputs=tuple(f'{self.client}:audio-out{i}' for i in (1,2))

    def profile(self,carla):
        editor=carla['native_editor']
        return dict(native_engine=True,audio_editor={'inputs':self.inputs},
                    native_editor={**editor,'title':f'{self.title} · Post FX · Carla',
                                   'process':self.process,'window_title':self.client,'pane_kind':self.device,
                                   'separate_process_group':True,
                                   'env':{**editor.get('env',{}),'CARLA_CLIENT_NAME':self.client,
                                          'FX_KIT_POST_FX':str(self.number)}})

    def state_path(self,root):
        return root/'state/native'/(self.device+'-route.json')

    def current(self,root):
        try:
            state=json.loads(self.state_path(root).read_text())
            return state if state['pid']>0 and Path(f'/proc/{state["pid"]}').is_dir() else None
        except (OSError,ValueError,KeyError):return None

    def publish(self,root,pid,inputs,outputs):
        path=self.state_path(root);path.parent.mkdir(parents=True,exist_ok=True)
        temporary=path.with_suffix('.tmp')
        temporary.write_text(json.dumps(dict(pid=pid,inputs=inputs,outputs=outputs)))
        temporary.replace(path)

    def ports(self,active):
        if isinstance(active,dict):
            state=active.get(self.number)
            if state:return state['inputs'],state['outputs']
        return self.inputs,self.outputs

    def routes(self,graph,sources,active):
        from tonelib_inputs import output_routes
        inputs,outputs=self.ports(active)
        if sources and self.number in active and all(graph.get(port,{}).get('output') is False for port in inputs) and all(
                graph.get(port,{}).get('output') is True for port in outputs):
            return {(source,inputs[channel-1]) for source,channel in sources if source in graph}|output_routes(
                graph,list(zip(outputs,(1,2))))
        return output_routes(graph,sources)


def remove_ready_file(root):
    (root/'jack-ready').unlink(missing_ok=True)


def mark_ready(root):
    path=root/'jack-ready'
    temporary=path.with_suffix('.tmp')
    temporary.write_text(str(os.getpid()))
    temporary.replace(path)
