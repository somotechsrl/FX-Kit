"""Selection and Chocolate commands shared by the live routing tree."""
import os,socket
from pathlib import Path
from tonelib_inputs import graph,available_inputs,selected_direct_input,select_endpoint


class RoutingSelection:
    def __init__(self,config,runtime):
        from multi_loop import context_socket
        self.config=config;self.context_active=False;self.candidate=None
        self.path=Path(runtime)/context_socket(config,'routing')
        self.path.parent.mkdir(parents=True,exist_ok=True);self.path.unlink(missing_ok=True)
        self.socket=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
        self.socket.bind(str(self.path));os.chmod(self.path,0o600);self.socket.setblocking(False)

    def input_action(self,action,ports):
        if not self.context_active:return
        selected=selected_direct_input(ports);keys=[tuple(names) for _,names in available_inputs(ports,selected)]
        if not keys:return
        current=self.candidate or tuple(selected);index=keys.index(current) if current in keys else None
        if action in ('input-next','input-previous'):
            step=1 if action=='input-next' else -1
            index=(index+step)%len(keys) if index is not None else (0 if step>0 else len(keys)-1)
            self.candidate=keys[index]
        elif action=='input-toggle':
            choice=keys[index if index is not None else 0]
            select_endpoint(ports,'input',[] if tuple(selected)==choice else choice,self.config)
            self.candidate=choice

    def poll(self):
        changed=False
        for _ in range(16):
            try:command=self.socket.recv(2048).decode()
            except BlockingIOError:break
            if command.startswith('routing:'):
                from device_settings import isolated_jack
                from isolated_routing import read_desktop_graph, routing_settings
                ports=read_desktop_graph().get('ports',{}) if isolated_jack() else graph()
                with routing_settings():
                    self.input_action(command.partition(':')[2],ports)
                changed=True
        return changed

    def close(self):
        self.socket.close();self.path.unlink(missing_ok=True)
