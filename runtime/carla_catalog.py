"""Merge installed plugin locations into Carla's own persistent search paths."""
from pathlib import Path
import os
import sysconfig


def configure_plugin_paths(*,shared_input=False):
    import carla_shared as shared
    settings=shared.QSafeSettings('falkTX','Carla2')
    input_settings=None
    if shared_input:
        from PyQt5.QtCore import QSettings
        path=Path.home().parent/'carla/.config/falkTX/Carla2.conf'
        if path.is_file():input_settings=QSettings(str(path),QSettings.IniFormat)
        settings.setValue(shared.CARLA_KEY_ENGINE_PREFER_PLUGIN_BRIDGES,True)
        settings.setValue(shared.CARLA_KEY_EXPERIMENTAL_PLUGIN_BRIDGES,True)
    architecture=sysconfig.get_config_var('MULTIARCH')
    for family,directory in (('LADSPA','ladspa'),('DSSI','dssi'),('LV2','lv2'),('VST2','vst'),('VST3','vst3')):
        key=getattr(shared,'CARLA_KEY_PATHS_'+family)
        defaults=getattr(shared,'CARLA_DEFAULT_'+family+'_PATH')
        paths=settings.value(key,defaults,list)
        if input_settings is not None:
            paths.extend(path for path in input_settings.value(key,[],type=list) if path not in paths)
        candidates=[Path('/usr/lib')/directory,Path('/usr/local/lib')/directory]
        if architecture:candidates.append(Path('/usr/lib')/architecture/directory)
        original_home=os.environ.get('FX_KIT_USER_HOME')
        if original_home:candidates.append(Path(original_home)/('.'+directory))
        for path in candidates:
            if path.is_dir() and str(path) not in paths:paths.append(str(path))
        settings.setValue(key,paths)
    settings.sync()
