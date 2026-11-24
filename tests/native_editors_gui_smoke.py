"""Open the shipped Linux editors in isolated native dialogs and read Guitarix RPC."""
import json,os,sys,tempfile,subprocess,time,socket
from pathlib import Path
sys.path.insert(0,'/opt/fx-kit/runtime')
import gi
gi.require_version('Gtk','3.0');gi.require_version('GdkX11','3.0')
from gi.repository import Gtk,Gdk
from native_editors import NativeEditors
from app_resources import BASE
from guitarix_control import GuitarixControl
from gfx_control import GfxControl

with tempfile.TemporaryDirectory(prefix='fx-native-') as directory:
    root=Path(directory);(root/'config').mkdir();(root/'state').mkdir();(root/'log').mkdir();(root/'run').mkdir(mode=0o700)
    (root/'config/openbox.xml').write_bytes((BASE/'apps/tlzoom-kit/config/openbox.xml').read_bytes())
    os.environ.update(FX_KIT_ROOT=str(root),XDG_CONFIG_HOME=str(root/'settings'),XDG_RUNTIME_DIR=str(root/'run'),JACK_DEFAULT_SERVER='fx_native_'+str(os.getpid()))
    (root/'settings').mkdir()
    profiles=json.loads(Path('/source/apps/tlzoom-kit/config/kit.json').read_text())['effect_control']['devices']
    errors=[];window=Gtk.Window();window.set_default_size(300,100);window.show_all()
    def pump(seconds):
        until=time.monotonic()+seconds
        while time.monotonic()<until:
            while Gtk.events_pending():Gtk.main_iteration_do(False)
            time.sleep(.01)
    with (root/'log/editors.log').open('w') as log:
        jack=subprocess.Popen(['jackd','-r','-n',os.environ['JACK_DEFAULT_SERVER'],'-d','dummy','-r','48000','-p','256'],stdout=log,stderr=log)
        manager=NativeEditors(window,root,root/'run',log,errors.append);backend=None
        try:
            pump(1)
            for device in (sys.argv[1:] or ('guitarix','zoom','pocket','gfx')):
                try:
                    if device=='guitarix':
                        backend=GuitarixControl(profiles[device]);state=backend.snapshot()
                        assert state['connected'] and state['patches']
                        counts=[]
                        for effect in state['effects']:
                            result=backend.execute(dict(op='parameters',slot=effect['slot'],effect_id=effect['id']))
                            counts.append((effect['name'],len(result['parameter_editor']['parameters'])))
                        print('Guitarix live parameter counts',counts,flush=True)
                        candidates=[p for p in result['parameter_editor']['parameters'] if not p.get('options') and p['min']<p['max']]
                        assert candidates
                        parameter=candidates[0];old=parameter['value'];new=parameter['min'] if old!=parameter['min'] else parameter['min']+parameter.get('step',1)
                        context=result['parameter_editor']
                        result=backend.execute(dict(op='set-parameters',patch=context['patch'],slot=context['slot'],effect_id=context['effect_id'],values={parameter['id']:new}))
                        actual=next(p['value'] for p in result['parameter_editor']['parameters'] if p['id']==parameter['id'])
                        assert abs(actual-new)<max(1e-6,parameter.get('step',1)/2),(new,actual)
                        backend.execute(dict(op='set-parameters',patch=context['patch'],slot=context['slot'],effect_id=context['effect_id'],values={parameter['id']:old}))
                        print('Guitarix live parameter write/readback/restore OK',flush=True)
                    if device=='gfx':backend=GfxControl(profiles[device])
                    manager.select(device,profiles[device]);manager.open()
                    deadline=time.monotonic()+12
                    while time.monotonic()<deadline:
                        pump(.1)
                        if manager.pane and manager.pane.window_id:break
                        if errors:raise AssertionError((errors,(root/'log/editors.log').read_text()[-4000:]))
                    assert manager.pane and manager.pane.window_id,(subprocess.check_output(['wmctrl','-lpG'],env=manager.pane.env,text=True),device,(root/'log/editors.log').read_text()[-4000:])
                    print('Native dialog',device,'OK',flush=True)
                    if device=='gfx':
                        pump(2)
                        try:
                            state=backend.snapshot(required=True);original_number=state['patch_number'];print('GFX readback',state['patch_name'],len(state['effects']),flush=True)
                            from jack_graph import JackGraph
                            graph=JackGraph('GFXTest');ports=graph.read();graph.close()
                            assert all(port in ports for port in profiles[device]['audio_editor']['inputs']+profiles[device]['audio_editor']['outputs'])
                            print('GFX JACK audio ports OK',flush=True)
                            if os.environ.get('GFX_KEYS_PROBE'):
                                for keys in ([['Control_L','1']],[['Shift_L','Up']],[['Shift_L','Down']],[['Control_L','2']]):
                                    state=backend.snapshot(required=True,keys=keys);print('GFX keys',keys,state['patch_number'],flush=True)
                            target=1 if state['patch_number']!=1 else 2
                            state=backend.execute(dict(op='patch-select',number=target))
                            assert state['patch_number']==target,(target,state['patch_number'])
                            print('GFX preset selection OK',state['patch_name'],flush=True)
                            if state['effects']:
                                enabled=state['effects'][0]['enabled']
                                state=backend.execute(dict(op='toggle',slot=0,effect_id=state['effects'][0]['id']))
                                assert state['effects'][0]['enabled']!=enabled,(enabled,state['effects'][0])
                                state=backend.execute(dict(op='toggle',slot=0,effect_id=state['effects'][0]['id']))
                                assert state['effects'][0]['enabled']==enabled,(enabled,state['effects'][0])
                                print('GFX On/Off and readback OK',flush=True)
                            manager.hide();pump(.3)
                            assert not manager.visible()
                            state=backend.execute(dict(op='patch-select',number=original_number))
                            assert state['patch_number']==original_number
                            for effect in state['effects'][:8]:
                                enabled=effect['enabled']
                                state=backend.execute(dict(op='toggle',slot=effect['slot'],effect_id=effect['id']))
                                assert state['effects'][effect['slot']]['enabled']!=enabled
                                state=backend.execute(dict(op='toggle',slot=effect['slot'],effect_id=effect['id']))
                                assert state['effects'][effect['slot']]['enabled']==enabled
                            print('GFX hidden editor: preset and all',min(8,len(state['effects'])),'effect switches OK',flush=True)
                        except Exception as exc:
                            win=manager.dialog.get_window()
                            Gdk.pixbuf_get_from_window(win,0,0,win.get_width(),win.get_height()).savev('/source/.cache-build/selection-fix/gfx-native.png','png',[],[])
                            print('GFX readback error',str(exc),subprocess.check_output(['wmctrl','-lpG'],env=manager.pane.env,text=True),flush=True);raise
                finally:
                    manager.close()
                    if backend:backend.close();backend=None
            assert not errors,errors
        finally:
            manager.close();window.destroy()
            jack.terminate();jack.wait(timeout=5)
