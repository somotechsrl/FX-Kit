"""Zoom protocol regression tests with fragmented replies and real wire layouts."""
import binascii
import struct
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from zoom_control import MidiFrames,ZoomControl,decode_patch

PREFIX=b'\xf0\x52\x00\x6e'
TARGET=dict(client=24,port=0,name='ZOOM G Series',port_name='MIDI')


def patch_reply(enabled=True,identities=(2,1,0,5),values=None):
    # Two effects separated by a continuation record and an empty slot.
    records=bytearray()
    for slot,identity in enumerate(identities):
        record=(identity<<1)|int(enabled);shift=30
        for index,width in enumerate((12,12,12,12,12,8,8,8,12,12,12,12)):
            record|=((values[index] if slot==0 and values and index<len(values) else 0)<<shift);shift+=width
        records.extend(record.to_bytes(24,'little'))
    body=b'EDTB'+struct.pack('<I',len(records))+records+b'PPRM'+struct.pack('<I',12)+bytes(12)
    data=b'PTCF'+struct.pack('<IIII',52+len(body),1,4,1)+bytes(6)+b'TEST PATCH'+struct.pack('<IIII',2,1,0,5)+body
    packed=bytearray()
    for start in range(0,len(data),7):
        block=data[start:start+7];packed.append(sum((value>>7)<<(6-bit) for bit,value in enumerate(block)))
        packed.extend(value&127 for value in block)
    crc=binascii.crc32(data)^0xffffffff
    return PREFIX+b'\x64\x12\x01'+bytes((len(data)&127,len(data)>>7))+packed+bytes((crc>>i)&127 for i in (0,7,14,21,28))+b'\xf7'


class FakeMidi:
    def __init__(self,name):self.queue=[];self.writes=[];self.programs=[];self.number=3;self.enabled=True;self.closed=False;self.identities=(2,1,0,5);self.values=[70,1,57,67]+[0]*8;self.editor_mode=False
    def connect(self,target):pass
    def close(self):self.closed=True
    def discard_pending(self):self.queue=[]
    def pending(self):
        queue=self.queue;self.queue=[];return [((24,0),raw) for raw in queue]
    def reply(self,raw):
        self.queue.extend(raw[i:i+17] for i in range(0,len(raw),17))
    def send(self,target,raw):
        self.writes.append(raw);body=raw[4:-1]
        if body==b'\x50':self.editor_mode=True
        elif body==b'\x44':self.reply(PREFIX+b'\x43\x08\0\x60\x05\0\0\x04\0\xf7')
        elif body==b'\x33' and self.editor_mode:
            bank,index=divmod(self.number,4);self.queue.extend((bytes((0xb0,32,bank)),bytes((0xc0,index))))
        elif body==b'\x64\x13':self.reply(patch_reply(self.enabled,self.identities,self.values))
        elif body[:1]==b'\x46':
            current=patch_reply(self.enabled,self.identities,self.values)
            self.reply(PREFIX+b'\x45'+body[1:]+current[7:])
        elif body[:2]==b'\x64\x02':
            slot=body[2];self.reply(PREFIX+bytes((0x64,1,slot,1,0,0))+f'FX {slot+1}'.encode().ljust(10,b'\0')+b'\xf7')
        elif body[:3]==b'\x64\x03\0':
            if body[4]==0:self.enabled=bool(body[5])
            else:self.values[body[4]-2]=sum(value<<(7*i) for i,value in enumerate(body[5:10]))
    def send_program(self,target,bank,program):self.programs.append((bank,program));self.number=bank*4+program


class ZoomTests(unittest.TestCase):
    def setUp(self):
        self.midi=FakeMidi('test')
        self.driver=ZoomControl(dict(midi_names=['ZOOM G Series'],device_id=110,max_effect_slots=9,timeout_seconds=.02),
                                sequencer=lambda _:self.midi,discover=lambda **_: [TARGET])
        self.addCleanup(self.driver.close)
    def test_vendor_editor_owns_midi_without_any_direct_queries(self):
        from unittest.mock import patch
        self.driver.config['exclusive_midi_clients']=['ToneLib Zoom']
        self.driver.execute()
        writes=len(self.midi.writes)
        with patch('zoom_control.clients_present',return_value=True):
            with self.assertRaisesRegex(RuntimeError,'editor desktop'):self.driver.execute()
        self.assertTrue(self.midi.closed)
        self.assertIsNone(self.driver.seq)
        self.assertEqual(len(self.midi.writes),writes)

    def test_patch_reads_initialize_editor_session_without_changing_patches(self):
        self.driver.config['page_size']=4
        state=self.driver.execute()
        self.assertTrue(state['connected'])
        self.assertEqual(state['patch_number'],4)
        self.assertTrue(all(p['name'] for p in state['patches'][:4]))
        self.assertEqual(self.midi.writes[0],PREFIX+b'\x50\xf7')
        self.assertEqual(self.midi.programs,[])
        self.assertFalse(any(raw[4] in (0x45,0x28,0x60) or raw[4:6]==b'\x64\x03' for raw in self.midi.writes))
    def test_all_live_parameters_and_value_readback(self):
        self.midi.identities=(16777280,1,0,5)  # ZNR, four actual parameter fields.
        state=self.driver.execute({'op':'parameters','slot':0})
        params=state['parameter_editor']['parameters']
        self.assertEqual(len(params),4)
        result=self.driver.execute({'op':'set-parameters','patch':4,'slot':0,'effect_id':16777280,'values':{'2':58}})
        self.assertEqual(result['parameter_editor']['parameters'][2]['value'],58)
        self.assertEqual(self.midi.values[2],58)
    def test_buffer_decode_skips_continuation_and_empty_and_checks_crc(self):
        reply=patch_reply();patch=decode_patch(reply,9)
        self.assertEqual(patch['name'],'TEST PATCH')
        self.assertEqual([e['slot'] for e in patch['effects']],[0,3])
        damaged=bytearray(reply);damaged[-2]^=1
        with self.assertRaisesRegex(ValueError,'Checksum'):decode_patch(damaged,9)
        with self.assertRaises(ValueError):decode_patch(reply,3)
    def test_frames_survive_arbitrary_fragmentation_and_interleaved_channel_data(self):
        parser=MidiFrames();reply=patch_reply();found=[]
        for value in reply:
            found.extend(parser.feed(bytes((value,))))
            if value==0xf0:self.assertEqual(parser.feed(b'\xb0\x20\0'),[b'\xb0\x20\0'])
        self.assertEqual(found,[reply])
    def test_bank_boundary_short_down_long_up_and_patch_limits(self):
        self.assertEqual(self.driver.execute()['patch_number'],4)
        self.assertEqual(self.driver.execute('patch-next')['patch_number'],5)
        self.assertEqual(self.midi.programs[-1],(1,0))
        self.assertEqual(self.driver.execute('patch-previous')['patch_number'],4)
        self.midi.number=0
        self.assertEqual(self.driver.execute('patch-previous')['patch_number'],1)
    def test_effect_rotation_and_toggle_use_physical_slot_and_confirm_readback(self):
        self.driver.execute()
        state=self.driver.execute('effect-next')
        self.assertEqual((state['effect_number'],state['effect_slot'],state['effect_name']),(2,3,'FX 4'))
        self.assertFalse(self.driver.execute('toggle')['enabled'])
        edits=[raw for raw in self.midi.writes if raw[4:7]==b'\x64\x03\0']
        self.assertEqual(edits,[PREFIX+b'\x64\x03\0\x03\0\0\0\0\0\0\xf7'])
        self.assertEqual(self.driver.execute('effect-next')['effect_slot'],0)
        self.assertEqual(self.driver.execute('effect-previous')['effect_slot'],3)
        self.assertEqual(self.driver.execute({'op':'effect-previous'})['effect_slot'],0)
        self.assertFalse(any(raw[4] in (0x45,0x28,0x60) for raw in self.midi.writes))
    def test_external_patch_change_blocks_toggle_until_selection_is_refreshed(self):
        self.driver.execute();self.midi.number+=1
        with self.assertRaisesRegex(ValueError,'Patch cambiata'):self.driver.execute('toggle')
        self.assertTrue(self.midi.enabled)
    def test_patch_pages_read_g5n_reply_without_switching_or_writing_patches(self):
        self.driver.config['page_size']=4
        state=self.driver.execute()
        self.assertEqual([p['number'] for p in state['patches']],list(range(1,9)))
        self.assertTrue(all(p['name'] for p in state['patches'][:4]))
        self.assertEqual(self.midi.programs,[])
        state=self.driver.execute()
        self.assertTrue(all(p['name'] for p in state['patches']))
        self.assertEqual(self.midi.programs,[])
        self.assertFalse(any(raw[4] in (0x45,0x28,0x60) for raw in self.midi.writes))

    def test_old_replies_and_partial_sysex_are_discarded_before_query(self):
        self.driver.connect()
        self.midi.queue=[bytes((0xc0,127))]
        self.driver.frames.feed(PREFIX+b'\x64')
        self.assertEqual(self.driver.execute()['patch_number'],4)

    def test_ambiguous_devices_never_receive_commands(self):
        self.driver.discover=lambda **_: [TARGET,dict(TARGET,client=25)]
        with self.assertRaises(OSError):self.driver.execute('toggle')
        self.assertEqual(self.midi.writes,[])

if __name__=='__main__':unittest.main()
