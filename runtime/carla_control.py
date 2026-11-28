"""Local requests to the owned Carla editor; all engine calls run on its Qt thread."""
import json,socket
from app_resources import application_root


class CarlaControl:
    scene_format="project"
    def __init__(self,config):self.config=config
    def close(self):pass
    def execute(self,action=None):
        path=self.config.get('control_socket') or application_root()/'state/native/carla/control.sock'
        try:
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as stream:
                stream.settimeout(2);stream.connect(str(path));stream.sendall((json.dumps(action)+'\n').encode())
                data=b''
                while not data.endswith(b'\n'):
                    block=stream.recv(65536)
                    if not block:raise OSError('Carla ha chiuso il collegamento')
                    data+=block
                    if len(data)>1024*1024:raise ValueError('Risposta Carla eccessiva')
            reply=json.loads(data)
        except OSError as exc:raise RuntimeError('Avvio di Carla…') from exc
        if 'error' in reply:raise ValueError(reply['error'])
        return reply['state']
