import hashlib,json,tempfile,unittest
from pathlib import Path
from native_profiles import apply_updates

class NativeProfiles(unittest.TestCase):
    def test_exact_profile_update_keeps_original_and_preserves_customizations(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);root=base/'profile';package=base/'package';backup=base/'backup'
            root.mkdir();package.mkdir();before=b'original native settings';after=b'fixed native settings'
            target=root/'preset.bin';target.write_bytes(before);(package/'preset.bin').write_bytes(after)
            manifest={'version':1,'updates':[dict(path='preset.bin',before_sha256=hashlib.sha256(before).hexdigest(),after_sha256=hashlib.sha256(after).hexdigest())]}
            (package/'updates.json').write_text(json.dumps(manifest))
            self.assertEqual(apply_updates(root,package,backup),['preset.bin'])
            self.assertEqual(target.read_bytes(),after)
            self.assertEqual(next(backup.rglob('preset.bin')).read_bytes(),before)
            self.assertEqual(apply_updates(root,package,backup),[])
            target.write_bytes(b'user customizations')
            self.assertEqual(apply_updates(root,package,backup),[])
            self.assertEqual(target.read_bytes(),b'user customizations')
    def test_invalid_replacement_does_not_touch_the_original(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);root=base/'root';package=base/'package';root.mkdir();package.mkdir()
            (root/'preset').write_bytes(b'original');(package/'preset').write_bytes(b'damaged')
            (package/'updates.json').write_text(json.dumps(dict(version=1,updates=[dict(path='preset',before_sha256=hashlib.sha256(b'original').hexdigest(),after_sha256=hashlib.sha256(b'expected').hexdigest())])))
            with self.assertRaises(ValueError):apply_updates(root,package,base/'backup')
            self.assertEqual((root/'preset').read_bytes(),b'original')

if __name__=='__main__':unittest.main()
