"""Native controller assignments survive inserted effects and custom MIDI mappings."""
import copy,json,struct,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from gfx_bindings import preset_bindings,midi_bindings
from gfx_control import GfxControl

ROOT=Path(__file__).resolve().parents[1]
SEEDS=ROOT/'apps/tonelib-kit/config/Gadwin/Shared/presets_4.0'


def inserted_effect_preset():
    data=(SEEDS/'patch_006.tlgfx').read_bytes()
    count_at=data.index(0,data.index(0,44)+1)+30
    position=count_at+4;records=[]
    for _ in range(struct.unpack_from('<I',data,count_at)[0]):
        size=struct.unpack_from('<I',data,position+32)[0]
        records.append(data[position:position+40+size]);position+=40+size
    extra=bytearray(records[0]);size=struct.unpack_from('<I',extra,32)[0]
    payload=extra[36:36+size-25]
    struct.pack_into('<I',payload,len(payload)-4,0)
    struct.pack_into('<I',extra,32,len(payload))
    extra=bytes(extra[:36])+payload+b'\0'*4
    records=[records[0],records[1],extra,records[2],extra,records[3],records[4]]
    result=bytearray(data[:count_at]+struct.pack('<I',len(records))+b''.join(records)+data[position:])
    struct.pack_into('<I',result,32,len(result)-40)
    return bytes(result)


class GfxBindingsTests(unittest.TestCase):
    def test_all_shipped_profiles_and_parallel_chains_are_readable(self):
        for path in SEEDS.glob('*.tlgfx'):
            result=preset_bindings(path)
            self.assertEqual(result['number'],int(path.stem.split('_')[1])+1)
        self.assertEqual(len(preset_bindings(SEEDS/'patch_010.tlgfx')['effects']),11)

    def test_inserted_unassigned_effects_do_not_renumber_existing_controllers(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'preset.tlgfx';path.write_bytes(inserted_effect_preset())
            value=preset_bindings(path)
            self.assertEqual([item['controller'] for item in value['effects']],[0,1,None,2,None,3,4])
            path.write_bytes(path.read_bytes()[:-1])
            with self.assertRaises(ValueError):preset_bindings(path)

    def test_controller_cc_and_channel_come_from_native_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'config.xml'
            address=(0x21<<24)|(4<<16)|(89<<8)
            path.write_text(f'<PROPERTIES><VALUE name="midi_ctrls"><MidiCtrlsMappings><mapping cmdId="23" ctrl="{address:x}"/></MidiCtrlsMappings></VALUE></PROPERTIES>')
            self.assertEqual(midi_bindings(path),{4:(89,3)})

    def test_toggle_uses_assigned_controller_instead_of_visual_slot(self):
        with tempfile.TemporaryDirectory() as directory:
            value=GfxControl.__new__(GfxControl)
            value.selected=0;value.controller_controls={4:(89,3)}
            value.session_file=Path(directory)/'session.json';value.session_file.write_text(json.dumps(dict(pid=123)))
            value.port_name='Controls';value.seq=Mock();value.seq.application_input.return_value=(1,2)
            before=dict(patch_number=7,effects=[dict(id=str(i),enabled=True,controller=4 if i==6 else None) for i in range(7)])
            after=copy.deepcopy(before);after['effects'][6]['enabled']=False
            value.snapshot=Mock(side_effect=[before,after])
            with patch('gfx_control.time.sleep'):
                self.assertEqual(value.execute(dict(op='toggle',slot=6,effect_id='6')),after)
            self.assertEqual([call.args for call in value.seq.send_control.call_args_list],[((1,2),89,127),((1,2),89,0)])
            self.assertTrue(all(call.kwargs['channel']==3 for call in value.seq.send_control.call_args_list))
