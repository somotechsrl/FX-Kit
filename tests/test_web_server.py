"""Exercise the actual loopback listener and its trust boundary without audio."""
import http.client
import json
import sys
import threading
import unittest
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
        self.host=SimpleNamespace(drums_bar=SimpleNamespace(status=status),looper_command=lambda *v:self.actions.append(v))
        self.controller=EngineController(self.host,{'instances':4},Path('/unused'),Path('/unused'))
    def test_loop_uses_shared_dispatch_and_preserves_values(self):
        self.controller.command({'kind':'loop','loop':3,'action':'overdub'})
        self.assertEqual(self.actions,[(3,'overdub')])
        self.controller.command({'kind':'loop-volume','loop':1,'db':-12.3456})
        self.assertEqual(json.loads(self.actions[-1][1])['db'],-12.3456)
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
    def test_effects_use_the_same_context_and_ipc_as_the_gui(self):
        self.host.effect_panel=SimpleNamespace(pending_device=None,pending=[],web_parameters=False)
        self.controller.command({'kind':'effect','command':{'op':'toggle'}})
        target,payload=self.actions[-1]
        self.assertEqual(target,'editor')
        self.assertEqual(json.loads(payload),{'action':'editor-control','command':{'op':'toggle'}})
        self.assertTrue(self.host.effect_panel.web_parameters)
        self.assertEqual(self.host.effect_panel.pending,[])


if __name__=='__main__':unittest.main()
