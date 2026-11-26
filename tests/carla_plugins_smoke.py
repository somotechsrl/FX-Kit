"""Use Carla's own scanner to validate every bundled native plugin format."""
import os,sys,tempfile
from pathlib import Path
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'runtime'),'/usr/share/carla']
with tempfile.TemporaryDirectory(prefix='fx-plugin-catalog-') as directory:
    os.environ['XDG_CONFIG_HOME']=directory
    (Path.home()/'.config/falkTX').mkdir(parents=True,exist_ok=True)
    from carla_host import CarlaApplication,initHost
    from carla_shared import QSafeSettings
    from carla_catalog import configure_plugin_paths
    from carla_database import SearchPluginsThread
    app=CarlaApplication('Carla2-Rack','/usr')
    configure_plugin_paths()
    host=initHost('fx-kit-catalog-test','/usr',False,False,True)
    thread=SearchPluginsThread(None,host.pathBinaries)
    thread.setSearchBinaryTypes(True,False,False,False,False)
    thread.setSearchPluginTypes(True,True,True,True,True,False,False,False,False)
    thread.run()
    settings=QSafeSettings('falkTX','CarlaPlugins5');counts={}
    for family in ('LADSPA_native','DSSI_native','LV2','VST2_native','VST3_native'):
        rows=settings.value('Plugins/'+family,[],list)
        count=sum(len(row) if isinstance(row,list) else 1 for row in rows)
        assert count>0,(family,count)
        counts[family]=count
    print('Carla native discovery:',counts,flush=True)
