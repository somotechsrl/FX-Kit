import json,socket,unittest
from pathlib import Path
from clock_transport import OscClock,osc_targets
from osc import decode
from multi_loop import instance

class ClockTransportTests(unittest.TestCase):
 def test_clock_messages_arrive_at_only_the_selected_loop(self):
  with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as receiver:
   receiver.bind(('127.0.0.1',0));receiver.settimeout(1)
   transport=OscClock()
   try:
    for value,path in ((0xFA,'/sl/midi_start'),(0xF8,'/sl/midi_tick'),(0xFC,'/sl/midi_stop')):
     transport.send_clock({'port':receiver.getsockname()[1]},value)
     self.assertEqual(decode(receiver.recv(1024)),(path,[]))
    with self.assertRaises(ValueError):transport.send_clock({},0x90)
   finally:transport.close()
 def test_targets_follow_shared_instance_configuration(self):
  config=json.loads((Path(__file__).resolve().parents[1]/'apps/tlzoom-kit/config/kit.json').read_text())
  names=[instance(config,i)['config']['jack_client'] for i in (2,config['instances'])]
  self.assertEqual(osc_targets(config,names),[{'port':config['osc_port']+1},{'port':config['osc_port']+config['instances']-1}])
  with self.assertRaises(ValueError):osc_targets(config,['unknown'])
  self.assertEqual(osc_targets({'jack_client':'single','osc_port':1234},['single']),[{'port':1234}])
