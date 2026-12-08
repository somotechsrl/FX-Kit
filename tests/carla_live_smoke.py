"""Exercise Carla rack, native UI, shared controls and saved project in private JACK."""
import json,os,sys,tempfile,time,subprocess
from pathlib import Path
from xml.etree import ElementTree
sys.path[:0]=['/opt/fx-kit/runtime','/usr/share/carla']
import gi
gi.require_version('Gtk','3.0');gi.require_version('GdkX11','3.0')
from gi.repository import Gtk
from native_editors import NativeEditors
from app_resources import BASE
from carla_control import CarlaControl
from carla_backend import CarlaHostDLL,ENGINE_OPTION_PROCESS_MODE,ENGINE_PROCESS_MODE_CONTINUOUS_RACK,PLUGIN_INTERNAL,BINARY_POSIX64
from jack_graph import JackGraph

with tempfile.TemporaryDirectory(prefix='fx-carla-') as directory:
    root=Path(directory)
    for folder in ('config','state/native/carla','log','run','settings'):(root/folder).mkdir(parents=True,exist_ok=True)
    (root/'config/openbox.xml').write_bytes((BASE/'apps/tlzoom-kit/config/openbox.xml').read_bytes())
    os.environ.update(FX_KIT_ROOT=str(root),XDG_CONFIG_HOME=str(root/'settings'),XDG_RUNTIME_DIR=str(root/'run'),JACK_DEFAULT_SERVER='fx_carla_'+str(os.getpid()))
    profile=json.loads((BASE/'apps/tlzoom-kit/config/kit.json').read_text())['effect_control']['devices']['carla']
    window=Gtk.Window();window.show_all();errors=[]
    def pump(seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            while Gtk.events_pending():Gtk.main_iteration_do(False)
            time.sleep(.01)
    with (root/'log/editors.log').open('w') as log:
        jack=subprocess.Popen(['jackd','-r','-n',os.environ['JACK_DEFAULT_SERVER'],'-d','dummy','-r','48000','-p','256'],stdout=log,stderr=log)
        manager=NativeEditors(window,root,root/'run',log,errors.append)
        try:
            pump(1)
            host=CarlaHostDLL('/usr/lib/carla/libcarla_standalone2.so',False)
            host.set_engine_option(ENGINE_OPTION_PROCESS_MODE,ENGINE_PROCESS_MODE_CONTINUOUS_RACK,'')
            assert host.engine_init('JACK','CarlaSeed'),host.get_last_error()
            assert host.add_plugin(BINARY_POSIX64,PLUGIN_INTERNAL,None,'Test Gain','audiogain_s',0,None,0),host.get_last_error()
            host.set_drywet(0,.37)
            assert host.save_project(str(root/'state/native/carla/session.carxp'))
            host.engine_close()
            manager.select('carla',profile);manager.open();pump(5)
            assert not errors,(errors,(root/'log/editors.log').read_text()[-5000:])
            assert manager.pane and manager.pane.window_id,(subprocess.check_output(['wmctrl','-lpG'],env=manager.pane.env,text=True),(root/'log/editors.log').read_text()[-5000:])
            backend=CarlaControl(profile);state=backend.execute()
            assert state['connected'] and state['effect_count']==1,state
            context=dict(slot=0,effect_id=state['effects'][0]['id'],patch=1)
            definition=backend.execute(dict(op='parameters',**context))['parameter_editor']
            parameter=next(p for p in definition['parameters'] if not p.get('readonly') and not p.get('options') and p['max']>p['min'])
            value=parameter['min']+(parameter['max']-parameter['min'])*.33
            step=parameter.get('step',0)
            if step:value=parameter['min']+round((value-parameter['min'])/step)*step
            edited=backend.execute(dict(op='set-parameters',values={parameter['id']:value},**context))
            actual=next(p['value'] for p in edited['parameter_editor']['parameters'] if p['id']==parameter['id'])
            assert abs(actual-value)<.02,(parameter,value,actual)
            backend.execute(dict(op='set-parameters',values={parameter['id']:parameter['value']},**context))
            print('Carla: shared live parameters with actual plugin readback OK',flush=True)
            old=state['enabled'];state=backend.execute(dict(op='toggle',slot=0,effect_id=state['effects'][0]['id'],patch=1))
            assert state['enabled']!=old,state
            saved=root/'state/performances/scene';saved.mkdir(parents=True)
            backend.execute(dict(op='scene-save',path=str(saved/'effects.carxp')))
            scene=ElementTree.parse(saved/'effects.carxp')
            assert scene.findtext('.//Active')=='Yes'
            assert float(scene.findtext('.//DryWet'))==0
            scene_enabled=state['enabled'];backend.execute('toggle')
            state=backend.execute(dict(op='scene-load',path=str(saved/'effects.carxp')))
            assert state['effect_count']==1 and state['enabled']==scene_enabled,state
            manager.hide();pump(.3)
            state=backend.execute('toggle');assert state['enabled']==old
            backend.execute(dict(op='scene-save',path=str(saved/'effects.carxp')))
            scene=ElementTree.parse(saved/'effects.carxp')
            assert abs(float(scene.findtext('.//DryWet'))-.37)<1e-5
            graph=JackGraph('CarlaTest');ports=graph.read();graph.close()
            assert all(port in ports for port in profile['audio_editor']['inputs']+profile['audio_editor']['outputs']),list(ports)
            manager.close();pump(.2)
            assert (root/'state/native/carla/session.carxp').is_file()
            print('Carla: native editor, restored plugin, On/Off with readback, hidden engine, JACK stereo ports, saved project OK',flush=True)
        except Exception:
            print((root/'log/editors.log').read_text()[-5000:],flush=True);raise
        finally:
            manager.close();window.destroy();jack.terminate();jack.wait(timeout=5)
