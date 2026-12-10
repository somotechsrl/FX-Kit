"""Atomic save, overwrite, rollback and dependency validation for named loops."""
from pathlib import Path
import sys,tempfile,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from performance_scenes import SceneStore,write_json,session_audio


class Scenes(unittest.TestCase):


    def test_update_one_scene_preserves_identity_and_sibling(self):
        with tempfile.TemporaryDirectory() as directory:
            store=SceneStore(directory)
            def capture(folder,tempo,audio):
                (folder/'loop.wav').write_bytes(audio)
                (folder/'loop-1.slsess').write_text(f'<SLSession><Loopers><Looper loop_audio="{folder / "loop.wav"}"/></Loopers></SLSession>')
                write_json(folder/'scene.json',dict(version=1,instances=1,drums=dict(tempo=tempo)))
            a=store.create('A',lambda folder:capture(folder,104,b'a'))
            b=store.create('B',lambda folder:capture(folder,120,b'b'))
            rows=store.entries()
            store.update(a,lambda folder:capture(folder,80,b'new-a'))
            self.assertEqual(store.entries(),rows)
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


    def test_scene_delete_rolls_back_on_catalogue_write_failure(self):
        from unittest.mock import patch
        import performance_scenes
        with tempfile.TemporaryDirectory() as directory:
            store=SceneStore(directory);ident=store.create('A',lambda folder:(folder/'audio.wav').write_bytes(b'a'))
            rows=store.entries();original=performance_scenes.write_json;failed=[]
            def fail_once(path,data):
                if Path(path)==store.index and not failed:failed.append(True);raise OSError('full disk')
                return original(path,data)
            with patch('performance_scenes.write_json',fail_once):
                with self.assertRaises(OSError):store.delete_scene(ident)
            self.assertEqual(store.entries(),rows)
            self.assertEqual((store.folder(ident)/'audio.wav').read_bytes(),b'a')

    def test_same_name_overwrites_audio_preserves_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            store=SceneStore(directory)
            original=store.create('Prova',lambda folder:(folder/'audio.wav').write_bytes(b'old'))
            rows=store.entries()
            saved=store.create(' Prova ',lambda folder:(folder/'audio.wav').write_bytes(b'new'))
            self.assertEqual(saved,original)
            self.assertEqual(store.entries(),rows)
            self.assertEqual((store.folder(saved)/'audio.wav').read_bytes(),b'new')
            def fail(folder):raise OSError('capture failed')
            with self.assertRaises(OSError):store.create('Prova',fail)
            self.assertEqual((store.folder(saved)/'audio.wav').read_bytes(),b'new')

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


class SceneArchives(unittest.TestCase):
    def capture(self, folder):
        (folder/'loop.wav').write_bytes(b'audio')
        (folder/'loop-1.slsess').write_text(f'<SLSession><Loopers><Looper loop_audio="{folder / "loop.wav"}"/></Loopers></SLSession>')
        write_json(folder/'scene.json',dict(version=1,instances=1,drums=dict(tempo=123),effects=None))

    def test_roundtrip_across_installations_preserves_existing_names(self):
        from scene_archive import export_scene,import_scene
        import zipfile
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=SceneStore(root/'source');target=SceneStore(root/'target')
            original=source.create('Prova',self.capture)
            archive=root/'loop.fxloop';export_scene(source,'Prova',archive,1)
            with zipfile.ZipFile(archive) as zipped:
                self.assertNotIn(str(source.root).encode(),zipped.read('loop-1.slsess'))
            import shutil
            shutil.rmtree(source.root)
            first=import_scene(target,archive,1);second=import_scene(target,archive,1)
            self.assertNotEqual(first,original)
            self.assertNotEqual(first,second)
            self.assertEqual([r['name'] for r in target.entries()],['Prova','Prova (2)'])
            for ident in (first,second):
                folder,data=target.validate(ident,1)
                self.assertEqual(data['drums']['tempo'],123)
                self.assertEqual(session_audio(folder/'loop-1.slsess')[1],[folder/'loop.wav'])
                self.assertEqual((folder/'loop.wav').read_bytes(),b'audio')

    def test_smaller_archives_remain_loadable_and_names_are_portable(self):
        from scene_archive import export_scene,import_scene,archive_filename
        with tempfile.TemporaryDirectory() as directory:
            store=SceneStore(directory);store.create('A',self.capture)
            archive=Path(directory)/'loop.fxloop';export_scene(store,'A',archive,6)
            ident=import_scene(store,archive,6)
            self.assertEqual(store.validate(ident,6)[1]['instances'],1)
            self.assertEqual(archive_filename(' A/B: take? '),'A-B- take-.fxloop')
            self.assertEqual(archive_filename('...'),'master-loop.fxloop')

    def test_loading_smaller_scene_explicitly_clears_remaining_engines(self):
        from performance_scenes import EngineScenes
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);self.capture(folder)
            before=(folder/'loop-1.slsess').read_bytes()
            engines=EngineScenes(dict(instances=6),folder);engines.states=Mock(return_value=[])
            loaded=[]
            def operation(number,action,path):
                loaded.append((number,session_audio(path)[1]))
            engines.operation=operation;engines.load(folder)
            self.assertEqual([number for number,audio in loaded],list(range(1,7)))
            self.assertTrue(loaded[0][1]);self.assertTrue(all(not audio for _,audio in loaded[1:]))
            self.assertEqual((folder/'loop-1.slsess').read_bytes(),before)

    def test_bad_archives_publish_nothing_and_cannot_read_external_audio(self):
        from scene_archive import import_scene
        import zipfile,json
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);store=SceneStore(root/'target');archive=root/'bad.fxloop'
            for bad in ('../escape','/absolute','nested/file'):
                with zipfile.ZipFile(archive,'w') as zipped:zipped.writestr(bad,b'bad')
                with self.assertRaises(ValueError):import_scene(store,archive,1)
                self.assertEqual(list(store.root.iterdir()),[])
            with zipfile.ZipFile(archive,'w') as zipped:
                zipped.writestr('manifest.json',json.dumps(dict(format='fx-kit-master-loop',version=1,name='Bad')))
                zipped.writestr('scene.json',json.dumps(dict(version=1,instances=1,drums={})))
                zipped.writestr('loop-1.slsess','<SLSession><Looper loop_audio="/etc/passwd"/></SLSession>')
            with self.assertRaises(ValueError):import_scene(store,archive,1)
            self.assertEqual(store.entries(),[])

    def test_incompatible_scene_does_not_replace_existing(self):
        from scene_archive import export_scene,import_scene
        with tempfile.TemporaryDirectory() as directory:
            store=SceneStore(directory);ident=store.create('A',self.capture)
            archive=Path(directory)/'loop.fxloop';export_scene(store,'A',archive,1)
            with self.assertRaises(ValueError):import_scene(store,archive,0)
            self.assertEqual(store.entries(),[dict(scene=ident,name='A')])

    def test_import_on_smaller_rig_preserves_all_slots_including_populated_extra_loops(self):
        import json
        from scene_archive import export_scene,import_scene
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=SceneStore(root/'source');target=SceneStore(root/'target')
            def capture(folder):
                self.capture(folder)
                (folder/'loop-2.slsess').write_text('<SLSession><Looper/></SLSession>')
                data=json.loads((folder/'scene.json').read_text());data['instances']=2
                write_json(folder/'scene.json',data)
            ident=source.create('Two slots',capture)
            archive=root/'scene.fxloop';export_scene(source,'Two slots',archive,2)
            imported=import_scene(target,archive,1)
            folder,data=target.validate(imported,1)
            self.assertEqual(data['instances'],2)
            self.assertEqual((folder/'loop.wav').read_bytes(),b'audio')
            self.assertEqual(source.validate(ident,2)[1]['instances'],2)
            (source.folder(ident)/'loop-2.slsess').write_bytes((source.folder(ident)/'loop-1.slsess').read_bytes())
            export_scene(source,'Two slots',archive,2)
            imported=import_scene(target,archive,1)
            folder,data=target.validate(imported,1)
            self.assertEqual(data['instances'],2)
            self.assertTrue(session_audio(folder/'loop-2.slsess')[1])
            from performance_scenes import EngineScenes
            from unittest.mock import Mock
            engines=EngineScenes(dict(instances=1),folder);engines.states=Mock(return_value=[])
            engines.operation=Mock();engines.load(folder)
            engines.operation.assert_called_once_with(1,'scene-load',folder/'loop-1.slsess')
            self.assertTrue(session_audio(folder/'loop-2.slsess')[1])


class SceneRoutingIsolation(unittest.TestCase):
    def test_save_omits_routing_and_installation_configuration(self):
        from unittest.mock import Mock, patch
        from scene_engine import SceneEngine
        scene=object.__new__(SceneEngine)
        scene.config={'instances':4};scene.drums=Mock();scene.drums.scene_settings.return_value={'tempo':120}
        scene.effects=None;scene.engines=Mock();scene.backend_job=Mock(return_value=None)
        with tempfile.TemporaryDirectory() as directory, patch('device_settings.load',side_effect=AssertionError('Routing read')):
            folder=Path(directory)
            settings=scene.settings()
            self.assertEqual(settings,dict(version=1,instances=4,drums={'tempo':120}))
            scene.capture(folder,dict(settings,device={'direct_output':['old:port']}))
            import json
            data=json.loads((folder/'scene.json').read_text())
            self.assertNotIn('device',data)
            self.assertFalse((folder/'kit.json').exists())

    def test_loading_legacy_scene_and_recovery_never_writes_routing(self):
        from unittest.mock import Mock, patch
        from scene_engine import SceneEngine
        scene=object.__new__(SceneEngine);scene.engines=Mock();scene.effects=None
        legacy=dict(device=dict(direct_input=['old:input'],direct_output=['old:output'],output_levels=[{'db':-50}]))
        with patch('device_settings.save',side_effect=AssertionError('Routing write')):
            scene.apply(Path('/unused/legacy'),legacy)
            scene.apply(Path('/unused/recovery'),dict(legacy,isolated_jack=True))
        self.assertEqual(scene.engines.load.call_count,2)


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
