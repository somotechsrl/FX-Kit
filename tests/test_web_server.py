"""Exercise the actual loopback listener and its trust boundary without audio."""
import http.client
import json
import sys
import threading
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from web_server import LocalServer
from web_controller import EngineController
from types import SimpleNamespace


class Controller:
    def __init__(self):self.actions=[]
    def call(self,op,value=None):
        if op=='command':self.actions.append(value)
        return {'ok':True}


class LoopbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.controller=Controller();cls.server=LocalServer(cls.controller,0)
        cls.thread=threading.Thread(target=cls.server.serve_forever);cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join()
    def request(self,path,method='GET',body=None,**headers):
        client=http.client.HTTPConnection('127.0.0.1',self.server.server_port)
        try:
            client.request(method,path,body=body,headers=headers)
            response=client.getresponse();data=response.read()
            return response.status,data,dict(response.headers)
        finally:client.close()
    def test_only_loopback(self):
        self.assertEqual(self.server.server_address[0],'127.0.0.1')
    def test_static_assets_and_no_remote_dependencies(self):
        for path in ('/','/app.js','/app.css','/icon.png'):
            status,body,headers=self.request(path)
            self.assertEqual(status,200);self.assertTrue(body)
            self.assertEqual(headers['Cache-Control'],'no-store')
            self.assertIn("frame-ancestors 'none'",headers['Content-Security-Policy'])
        self.assertEqual(self.request('/../../README.md')[0],404)
    def test_state_requires_session_token(self):
        self.assertEqual(self.request('/api/state')[0],401)
        self.assertEqual(self.request('/api/state',Authorization='Bearer '+self.server.token)[0],200)
    def test_rebinding_and_foreign_origin_never_mutate(self):
        count=len(self.controller.actions)
        args=dict(Authorization='Bearer '+self.server.token,**{'Content-Type':'application/json'})
        self.assertEqual(self.request('/api/command','POST','{}',Host='evil.example',**args)[0],403)
        self.assertEqual(self.request('/api/command','POST','{}',Origin='https://evil.example',**args)[0],403)
        self.assertEqual(len(self.controller.actions),count)
    def test_command_is_json_bounded_and_authenticated(self):
        args=dict(Authorization='Bearer '+self.server.token,**{'Content-Type':'application/json'})
        count=len(self.controller.actions)
        for body in ('[]','null','{','x'*65537):
            self.assertEqual(self.request('/api/command','POST',body,**args)[0],400)
        self.assertEqual(len(self.controller.actions),count)
        body=json.dumps({'kind':'master','action':'pause'})
        self.assertEqual(self.request('/api/command','POST',body,Origin=self.server.origin,**args)[0],200)
        self.assertEqual(self.controller.actions[-1],json.loads(body))


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.messages=[];self.actions=[]
        status=SimpleNamespace(notify=self.messages.append)
        self.host=SimpleNamespace(drums=SimpleNamespace(status=status),looper_command=lambda *v:self.actions.append(v))
        self.controller=EngineController(self.host,{'instances':4},Path('/unused'),Path('/unused'))
    def test_loop_uses_shared_dispatch_and_preserves_values(self):
        self.controller.command({'kind':'loop','loop':3,'action':'overdub'})
        self.assertEqual(self.actions,[(3,'overdub')])
        self.controller.command({'kind':'loop-volume','loop':1,'db':-12.3456})
        self.assertEqual(json.loads(self.actions[-1][1])['db'],-12.3456)
    def test_chocolate_uses_configured_actions_and_rejects_unassigned_gestures(self):
        from unittest.mock import Mock
        config=json.loads((Path(__file__).resolve().parents[1]/'apps/tlzoom-kit/config/kit.json').read_text())
        self.host.drums.send_engine=Mock()
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'status.json'
            controller=EngineController(self.host,config,directory,path)
            for context,letter,held,action in [(1,'A',True,'loop-record-toggle'),
                    ('editor','A',True,'patch_previous'),('drums','B',False,'overdub'),
                    (0,'D',False,'next'),(0,'D',True,'previous')]:
                path.write_text(json.dumps(dict(selected=context)))
                controller.command(dict(kind='chocolate',letter=letter,held=held))
                self.host.drums.send_engine.assert_called_with(action)
            count=self.host.drums.send_engine.call_count
            with self.assertRaises(ValueError):
                controller.command(dict(kind='chocolate',context=1,letter='C',held=True))
            with self.assertRaises(ValueError):
                controller.command(dict(kind='chocolate',context=False,letter='A',held=False))
            controller.command(dict(kind='chocolate',context=0,letter='A',held=False))
            self.host.drums.send_engine.assert_called_with('record_play')
            count=self.host.drums.send_engine.call_count
            for letter,held in [('A',True),('E',False),('A','false')]:
                with self.assertRaises(ValueError):
                    controller.command(dict(kind='chocolate',letter=letter,held=held))
            self.assertEqual(self.host.drums.send_engine.call_count,count)
    def test_invalid_requests_do_not_reach_engine(self):
        for command in ({'kind':'loop','loop':True,'action':'clear'},
                        {'kind':'loop','loop':5,'action':'clear'},
                        {'kind':'loop','loop':1,'action':'rm -rf'},
                        {'kind':'loop-volume','loop':1,'db':float('nan')},
                        {'kind':'loop-record-mode','loop':1,'enabled':'false'},
                        {'kind':'context','context':False},
                        {'kind':'shell','command':'anything'}):
            with self.assertRaises((ValueError,TypeError)):self.controller.command(command)
        self.assertEqual(self.actions,[])
    def test_routing_serializes_connected_graph_with_bypass_edges(self):
        from routing_model import routing_layout

        ports = {
            'Input:out': {'audio': True, 'output': True, 'connections': ['Output:in']},
            'Output:in': {'audio': True, 'output': False, 'connections': ['Input:out']},
        }
        layout = routing_layout(ports, modules={'Output': {'label': 'Loop', 'column': 2}})
        self.assertTrue(layout['bypasses'])
        self.host.routing_layout = lambda ports: (layout, [])
        self.controller.graph = SimpleNamespace(alive=True, read=lambda: ports)
        with patch('tonelib_inputs.routing_endpoints', return_value=[]), \
             patch('device_settings.load', return_value={}), \
             patch('output_level.read_state', return_value={}):
            payload = json.loads(json.dumps(self.controller.routing()))
        self.assertTrue(payload['layout']['edges'])
        self.assertIsInstance(payload['layout']['edges'][0][3], (int, float))

    def test_effects_use_the_looper_context_ipc(self):
        self.host.effects=SimpleNamespace(pending_device=None,pending=[])
        self.controller.command({'kind':'effect','command':{'op':'toggle'}})
        target,payload=self.actions[-1]
        self.assertEqual(target,'editor')
        self.assertEqual(json.loads(payload),{'action':'editor-control','command':{'op':'toggle'}})
        self.assertEqual(self.host.effects.pending,[])


if __name__=='__main__':unittest.main()
