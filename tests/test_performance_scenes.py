"""Persistence and independent audio copies in named performance set lists."""
import json
from pathlib import Path
import sys,tempfile,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from performance_scenes import SceneStore,write_json,session_audio


class Scenes(unittest.TestCase):
    def test_named_lists_keep_independent_order_intro_repeats_and_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            store=SceneStore(directory)
            def capture(folder):
                audio=folder/'loop.wav';audio.write_bytes(b'original audio')
                (folder/'loop-1.slsess').write_text(f'<SLSession><Loopers><Looper loop_audio="{audio}"/></Loopers></SLSession>')
                write_json(folder/'scene.json',dict(version=1,instances=1,drums=dict(tempo=104)))
            original=store.create('Intro',capture)
            duplicate=store.duplicate(original,'Ritornello')
            copied=store.folder(duplicate)/'loop.wav'
            self.assertEqual(copied.read_bytes(),b'original audio')
            self.assertEqual(session_audio(store.folder(duplicate)/'loop-1.slsess')[1],[copied])
            copied.write_bytes(b'edited audio')
            self.assertEqual((store.folder(original)/'loop.wav').read_bytes(),b'original audio')
            a,b=store.entries();b.update(intro=False,repeats=4)
            first=store.save_list('Concerto A',[b,a,b])
            second=store.save_list('Concerto B',[a,b])
            reopened=SceneStore(directory)
            self.assertEqual(reopened.load_list(first)['entries'],[b,a,b])
            self.assertEqual(reopened.load_list(second)['entries'],[a,b])
            self.assertEqual(reopened.save_list('Concerto A',[a,b]),first)
            self.assertEqual(len(reopened.lists()),2)
            self.assertEqual(reopened.load_list(second)['entries'],[a,b])

    def test_list_loop_roundtrip_and_legacy_default(self):
        with tempfile.TemporaryDirectory() as directory:
            store=SceneStore(directory);store.create('A',lambda folder:None)
            ident=store.save_list('Loop',store.entries(),loop=True)
            self.assertTrue(store.load_list(ident)['loop'])
            store.set_list_loop(ident,False)
            self.assertFalse(store.load_list(ident)['loop'])
            path=store.root/'setlists'/f'{ident}.json';data=json.loads(path.read_text());data.pop('loop');write_json(path,data)
            self.assertFalse(store.load_list(ident)['loop'])

    def test_update_one_scene_preserves_setlist_references_and_sibling(self):
        with tempfile.TemporaryDirectory() as directory:
            store=SceneStore(directory)
            def capture(folder,tempo,audio):
                (folder/'loop.wav').write_bytes(audio)
                (folder/'loop-1.slsess').write_text(f'<SLSession><Loopers><Looper loop_audio="{folder / "loop.wav"}"/></Loopers></SLSession>')
                write_json(folder/'scene.json',dict(version=1,instances=1,drums=dict(tempo=tempo)))
            a=store.create('A',lambda folder:capture(folder,104,b'a'))
            b=store.create('B',lambda folder:capture(folder,120,b'b'))
            rows=store.entries();list_id=store.save_list('Set',rows)
            store.update(a,lambda folder:capture(folder,80,b'new-a'))
            self.assertEqual(store.entries(),rows)
            self.assertEqual(store.load_list(list_id)['entries'],rows)
            self.assertEqual(store.validate(a,1)[1]['drums']['tempo'],80)
            self.assertEqual((store.folder(a)/'loop.wav').read_bytes(),b'new-a')
            self.assertEqual(store.validate(b,1)[1]['drums']['tempo'],120)
            self.assertEqual((store.folder(b)/'loop.wav').read_bytes(),b'b')
            with self.assertRaises(ValueError):store.update(a,lambda folder:capture(folder,88,b''))
            self.assertEqual(store.validate(a,1)[1]['drums']['tempo'],80)
            def fail(folder):raise OSError('capture failed')
            with self.assertRaises(OSError):store.update(a,fail)
            self.assertEqual(store.validate(a,1)[1]['drums']['tempo'],80)
            self.assertEqual((store.folder(a)/'loop.wav').read_bytes(),b'new-a')

    def test_delete_scene_updates_all_references_and_delete_list_keeps_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            store=SceneStore(directory)
            a=store.create('A',lambda folder:(folder/'audio.wav').write_bytes(b'a'))
            b=store.create('B',lambda folder:(folder/'audio.wav').write_bytes(b'b'))
            ra,rb=store.entries();first=store.save_list('First',[ra,rb,ra]);second=store.save_list('Second',[ra])
            with self.assertRaises(ValueError):store.delete_scene(a)
            self.assertTrue(store.folder(a).is_dir())
            result=store.delete_scene(a,remove_references=True)
            self.assertEqual(result['references'],2)
            self.assertEqual(store.load_list(first)['entries'],[rb])
            self.assertEqual(store.load_list(second)['entries'],[])
            self.assertFalse(store.folder(a).exists())
            write_json(store.root/'last-setlist.json',dict(id=first))
            store.delete_list(first)
            self.assertFalse((store.root/'last-setlist.json').exists())
            self.assertEqual((store.folder(b)/'audio.wav').read_bytes(),b'b')

    def test_scene_delete_rolls_back_on_catalogue_write_failure(self):
        from unittest.mock import patch
        import performance_scenes
        with tempfile.TemporaryDirectory() as directory:
            store=SceneStore(directory);ident=store.create('A',lambda folder:(folder/'audio.wav').write_bytes(b'a'))
            rows=store.entries();list_id=store.save_list('List',rows);original=performance_scenes.write_json;failed=[]
            def fail_once(path,data):
                if Path(path).parent.name=='setlists' and not failed:failed.append(True);raise OSError('full disk')
                return original(path,data)
            with patch('performance_scenes.write_json',fail_once):
                with self.assertRaises(OSError):store.delete_scene(ident,remove_references=True)
            self.assertEqual(store.entries(),rows)
            self.assertEqual(store.load_list(list_id)['entries'],rows)
            self.assertEqual((store.folder(ident)/'audio.wav').read_bytes(),b'a')

    def test_failed_capture_publishes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            store=SceneStore(directory)
            def fail(folder):
                (folder/'partial.wav').write_bytes(b'partial')
                raise OSError('disk full')
            with self.assertRaises(OSError):store.create('Failed',fail)
            self.assertFalse(list(store.root.iterdir()))

    def test_missing_audio_rejected_before_restore(self):
        with tempfile.TemporaryDirectory() as directory:
            file=Path(directory)/'loop.slsess'
            file.write_text('<SLSession><Loopers><Looper loop_audio="missing.wav"/></Loopers></SLSession>')
            with self.assertRaises(ValueError):session_audio(file)
            file.write_text('<SLSession><Loopers><Looper/></Loopers></SLSession>')
            self.assertEqual(session_audio(file)[1],[])


class PortableEffects(unittest.TestCase):
    def test_only_matching_effect_models_are_restored(self):
        from performance_scenes import restore_effects
        calls=[]
        class Backend:
            def execute(self,command):
                calls.append(command)
                return dict(effects=[dict(slot=0,id=10),dict(slot=1,id=99)],enabled=False)
        restore_effects(Backend(),Path('/unused'),dict(kind='parameters',patch=1,effects=[
            dict(slot=0,id=10,parameters={'1':.5},enabled=True),
            dict(slot=1,id=20,parameters={'1':.7},enabled=True),
            dict(slot=2,id=30,parameters=None,enabled=True)]))
        self.assertEqual([row['op'] for row in calls],['patch-select','select-effect','set-parameters','toggle'])
        self.assertTrue(all(row.get('slot',0)==0 for row in calls))


if __name__=='__main__':unittest.main()
