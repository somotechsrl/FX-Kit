"""Standalone layout, filtered payloads and launcher isolation without a daemon."""
import io,json,os,subprocess,sys,tarfile,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'packaging'))
from standalone_layout import Standalone,SLUGS
from build_standalone_debs import filter_rootfs

class StandalonePackages(unittest.TestCase):
    def test_private_paths_do_not_overlap(self):
        specs=[Standalone(app,app,'0.1.9') for app in SLUGS]
        for prop in ('base','run','data','service','image','package','filename'):
            self.assertEqual(len({getattr(s,prop) for s in specs}),len(SLUGS))
        for spec in specs:
            self.assertIn('FX_KIT_ENGINE_BRIDGE=none',spec.unit())
            self.assertIn(spec.base+'/load-image',spec.unit())
            self.assertIn(spec.service,spec.postinst())
            self.assertNotIn('fx-kit-engine.service',spec.prerm())
            for script in (spec.launcher(),spec.postinst(),spec.prerm()):
                subprocess.run(['bash','-n'],input=script,text=True,check=True)

    def test_payload_excludes_other_apps_wine_and_legacy_banks(self):
        quad=Standalone('triple-looper-kit','Quad','0.1.9')
        self.assertFalse(quad.keep('opt/fx-kit/apps/tonelib-kit/vendor/ToneLib-GFX'))
        self.assertTrue(quad.keep('opt/fx-kit/apps/triple-looper-kit/config/kit.json'))
        self.assertFalse(quad.keep('usr/lib/i386-linux-gnu/libc.so.6'))
        self.assertFalse(quad.keep('usr/lib/x86_64-linux-gnu/wine/x.so'))
        self.assertTrue(quad.keep('.dockerenv'))
        self.assertFalse(quad.keep('usr/local/bin/ToneLib-GFX'))
        zoom=Standalone('tlzoom-kit','TlZoom','0.1.9')
        self.assertTrue(zoom.keep('opt/fx-kit/legacy/usr/lib/libneeded.so'))
        self.assertFalse(zoom.keep('opt/fx-kit/legacy/usr/share/tlzoom-kit/kit/data/drums/old.ogg'))
        wine=Standalone('glzoom-kit','GLZoom','0.1.9')
        self.assertTrue(wine.keep('usr/lib/i386-linux-gnu/libc.so.6'))
        self.assertTrue(wine.keep('opt/fx-kit/guitar-lab/Guitar Lab.exe'))

    def test_cross_app_config_and_root_relative_hardlink_are_materialized(self):
        with tempfile.TemporaryDirectory() as directory:
            source=Path(directory)/'base.tar';target=Path(directory)/'selected.tar'
            with tarfile.open(source,'w') as tar:
                def add(name,content):
                    item=tarfile.TarInfo(name);item.size=len(content);tar.addfile(item,io.BytesIO(content))
                add('usr/bin/perl',b'program')
                item=tarfile.TarInfo('usr/bin/perl5');item.type=tarfile.LNKTYPE;item.linkname='usr/bin/perl';tar.addfile(item)
                add('opt/fx-kit/apps/tsmega-kit/config/openbox.xml',b'<openbox/>')
                item=tarfile.TarInfo('opt/fx-kit/apps/triple-looper-kit/config/openbox.xml');item.type=tarfile.SYMTYPE;item.linkname='../../tsmega-kit/config/openbox.xml';tar.addfile(item)
                add('opt/fx-kit/apps/tonelib-kit/data/drums/test.ogg',b'bank')
                add('opt/fx-kit/apps/tonelib-kit/LICENSES/test.txt',b'attribution')
            filter_rootfs(source,target,Standalone('triple-looper-kit','Quad','0.1.9'))
            with tarfile.open(target) as tar:
                self.assertEqual(tar.extractfile('usr/bin/perl5').read(),b'program')
                self.assertEqual(tar.extractfile('opt/fx-kit/apps/triple-looper-kit/config/openbox.xml').read(),b'<openbox/>')
                self.assertEqual(tar.extractfile('opt/fx-kit/data/drums/test.ogg').read(),b'bank')
                self.assertEqual(tar.extractfile('opt/fx-kit/LICENSES/test.txt').read(),b'attribution')
                self.assertEqual(list(json.load(tar.extractfile('opt/fx-kit/apps.json'))),['triple-looper-kit'])
                self.assertNotIn('opt/fx-kit/apps/tsmega-kit/config/openbox.xml',tar.getnames())

    def test_shared_launcher_uses_private_socket_and_image(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'engine').mkdir();(root/'run').mkdir()
            (root/'run/docker.sock').touch();(root/'image-name').write_text('test-image\n')
            docker=root/'engine/docker';docker.write_text('#!/usr/bin/python3\nimport json,os,sys\nopen(os.environ["FX_TRACE"],"w").write(json.dumps(sys.argv[1:]))\n');docker.chmod(0o755)
            env=dict(os.environ,FX_KIT_BASE=str(root),FX_KIT_ENGINE_RUN=str(root/'run'),FX_TRACE=str(root/'trace'),XDG_RUNTIME_DIR=str(root/'user-run'))
            subprocess.run(['bash',str(ROOT/'bin/fx-kit'),'self-test'],env=env,check=True)
            args=json.loads((root/'trace').read_text())
            self.assertEqual(args[:2],['--host','unix://'+str(root/'run/docker.sock')])
            self.assertEqual(args[-2:],['test-image','self-test'])

if __name__=='__main__':unittest.main()
