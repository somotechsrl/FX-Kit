"""Original slgui windows embedded against four real, isolated JACK engines."""
import json,os,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
with tempfile.TemporaryDirectory(prefix='triple-native-') as directory:
    root=Path(directory)
    for name in ('config','run','bin','vendor'):(root/name).mkdir(mode=0o700)
    config=json.loads((ROOT/'apps/triple-looper-kit/config/kit.json').read_text())
    config.update(loop_seconds=12,osc_port=30000+os.getpid()%10000,jack_client=f'QuadNative_{os.getpid()}')
    (root/'config/kit.json').write_text(json.dumps(config))
    (root/'config/openbox.xml').write_bytes((ROOT/'apps/tsmega-kit/config/openbox.xml').read_bytes())
    (root/'bin/jack_control').write_text('#!/bin/sh\nexit 0\n');(root/'bin/jack_control').chmod(0o755)
    subprocess.run(['cc','-shared','-fPIC','-O2',str(ROOT/'apps/tsmega-kit/src/slgui-lock.c'),'-o',str(root/'vendor/slgui-lock.so')],check=True)
    os.environ.update(FX_KIT_APP='triple-looper-kit',FX_KIT_ROOT=str(root),XDG_RUNTIME_DIR=str(root/'run'),XDG_CONFIG_HOME=str(root/'settings'),JACK_DEFAULT_SERVER=f'native-test-{os.getpid()}',PATH=str(root/'bin')+':'+os.environ['PATH'],PYTHONPATH=str(ROOT/'runtime'))
    log=(root/'jack.log').open('w')
    jack=subprocess.Popen(['jackd','--no-realtime','-n',os.environ['JACK_DEFAULT_SERVER'],'-d','dummy','-r','48000','-p','256'],stdout=log,stderr=log)
    window=None
    try:
        time.sleep(1)
        import gi
        gi.require_version('Gtk','3.0');gi.require_version('GdkX11','3.0')
        from gi.repository import Gtk,Gdk
        import subprocess
        from unittest.mock import patch
        original_popen=subprocess.Popen
        def popen(args,**kwargs):
            if len(args)>1 and Path(args[1]).name=='midimix.py':args=[sys.executable,'-c','import sys;sys.stdin.buffer.read()']
            return original_popen(args,**kwargs)
        midi_patch=patch('subprocess.Popen',popen);midi_patch.start()
        from triple_looper import Window
        Window.midi=lambda self:None
        window=Window()
        def pump(seconds=.3):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                for _ in range(8):
                    if Gtk.events_pending():Gtk.main_iteration_do(False)
                time.sleep(.01)
        end=time.monotonic()+35
        while not window.ready and time.monotonic()<end:pump(.1)
        assert window.ready,'Four engines did not appear'
        assert not window.panes and not window.native_children
        window.drums.quantize.set_active(False);pump(.3)
        for panel in window.compact_panels:panel.buttons['record_play'].clicked()
        pump(.8)
        for panel in window.compact_panels:panel.buttons['record_play'].clicked()
        pump(.5)
        for panel in window.compact_panels:
            assert panel.cycle.state==4 and panel.cycle.ready
            assert panel.position.get_fraction()>0
        first=window.compact_panels[0].cycle.fraction;pump(.15)
        assert window.compact_panels[0].cycle.fraction!=first
        for i in (1,2,3,4):window.show_details(i)
        end=time.monotonic()+25
        while not all(p.window_id for p in window.panes) and time.monotonic()<end:pump(.1)
        assert all(p.alive() and p.window_id for p in window.panes)
        assert len(window.native_children)==4
        assert all(p.poll() is None for p in window.native_children)
        pump(1)
        bottom=window.panels[-1][0]
        _,bottom_y=bottom.translate_coordinates(window.window,0,bottom.get_allocated_height())
        deadline=time.monotonic()+5
        while bottom_y>window.window.get_size().height and time.monotonic()<deadline:
            pump(.2)
            _,bottom_y=bottom.translate_coordinates(window.window,0,bottom.get_allocated_height())
        assert bottom_y<=window.window.get_size().height,(bottom_y,window.window.get_size())
        assert window.midimix.get_allocated_width()<=window.body.get_allocated_width()
        print('Compact initial fit: all four loopers visible',window.window.get_size(),flush=True)
        for size in ((1160,1000),(1040,660),(390,850)):
            window.window.resize(*size);pump(1)
            assert window.window.get_size().width<=size[0],window.window.get_size()
            assert window.window.get_size().height==size[1],window.window.get_size()
            assert window.drums.grid.get_allocated_width()<=window.drums.get_allocated_width()
            for field in window.drums.field_boxes:
                assert field.get_allocated_width()<=window.drums.get_allocated_width()
            window.command('next');pump(.2)
            assert f'{window.selection.selected} / 4' in window.selected.get_text()
            assert all(p.window_id for p in window.panes)
            print('Four original slgui viewports:',size,'OK',flush=True)
        for dialog,pane in window.details.values():
            dialog.close();pump(.1)
            assert not dialog.get_visible() and pane.alive()
        window.show_details(2);pump(.2)
        assert window.details[2][0].get_visible() and len(window.native_children)==4
        window.details[2][0].hide()
        window.window.resize(390,850);pump(.5)
        image=Gdk.pixbuf_get_from_window(window.window.get_window(),0,0,*window.window.get_size())
        image.savev(str(ROOT/'.cache-build/quad-looper-mobile.png'),'png',[],[])
        window.window.resize(980,900);pump(1)
        image=Gdk.pixbuf_get_from_window(window.window.get_window(),0,0,*window.window.get_size())
        image.savev(str(ROOT/'.cache-build/quad-looper-native.png'),'png',[],[])
    except Exception:
        for path in (root/'log').glob('*.log'):print(path.name,path.read_text())
        raise
    finally:
        if window:window.window.destroy()
        jack.terminate();jack.wait(timeout=5);log.close()
