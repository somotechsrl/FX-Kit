"""Exercise the installed NAM LV2 DSP, model state and UI in disposable private JACK."""
import os,sys,time,tempfile,subprocess,shutil
from pathlib import Path
sys.path.insert(0,'/usr/share/carla')
from PyQt5.QtWidgets import QApplication
from carla_backend import (CarlaHostDLL,BINARY_POSIX64,PLUGIN_LV2,ENGINE_OPTION_PLUGIN_PATH,
                          ENGINE_OPTION_PROCESS_MODE,ENGINE_PROCESS_MODE_CONTINUOUS_RACK)
app=QApplication([])
with tempfile.TemporaryDirectory(prefix='fx-nam-') as tmp:
    root=Path(tmp);os.environ['HOME']=str(root);os.environ['XDG_CONFIG_HOME']=str(root/'config')
    os.environ['JACK_DEFAULT_SERVER']='fx-nam-'+str(os.getpid())
    model=root/'model.nam';shutil.copy2('/test-model.nam',model)
    jack=subprocess.Popen(['jackd','-r','-n',os.environ['JACK_DEFAULT_SERVER'],'-d','dummy','-r','48000','-p','256'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    host=CarlaHostDLL('/usr/lib/carla/libcarla_standalone2.so',False)
    def pump(seconds):
        until=time.monotonic()+seconds
        while time.monotonic()<until:
            app.processEvents();host.engine_idle();time.sleep(.01)
    try:
        time.sleep(1)
        host.set_engine_option(ENGINE_OPTION_PROCESS_MODE,ENGINE_PROCESS_MODE_CONTINUOUS_RACK,'')
        host.set_engine_option(ENGINE_OPTION_PLUGIN_PATH,PLUGIN_LV2,'/test-lv2')
        assert host.engine_init('JACK','FXKitNAMTest'),host.get_last_error()
        print('NAM: adding plugin',flush=True)
        assert host.add_plugin(BINARY_POSIX64,PLUGIN_LV2,None,None,'http://github.com/mikeoliphant/neural-amp-modeler-lv2',0,None,0),host.get_last_error()
        pump(.5);print('NAM: added; opening custom UI',flush=True)
        host.show_custom_ui(0,True);pump(1)
        print('NAM: UI opened; loading model',flush=True)
        host.set_custom_data(0,'http://lv2plug.in/ns/ext/atom#Path','http://github.com/mikeoliphant/neural-amp-modeler-lv2#model',str(model));pump(3)
        print('NAM: model loaded; saving project',flush=True)
        project=root/'test.carxp';assert host.save_project(str(project)),host.get_last_error()
        assert 'model.nam' in project.read_text()
        host.show_custom_ui(0,False);pump(.3)
        assert host.remove_all_plugins();pump(.3)
        print('NAM: restoring project',flush=True)
        assert host.load_project(str(project)),host.get_last_error();pump(2)
        host.show_custom_ui(0,True);pump(1);host.show_custom_ui(0,False);pump(.2)
        assert host.get_current_plugin_count()==1
        print('PASS: NAM plugin, custom GUI, model load and project restore',flush=True)
    finally:
        if host.is_engine_running():host.engine_close()
        jack.terminate();jack.wait(timeout=5)
