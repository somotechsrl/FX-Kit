"""Launch a configured native editor inside the common drum/dual-looper host."""
import json, os, shutil, subprocess, sys, time
from pathlib import Path
from app_resources import APPS, application_id, application_root
from drums_config import RUNTIME, STATUS
from units import start, active


def wait(predicate, message, seconds=20):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        if predicate():return
        time.sleep(.1)
    raise RuntimeError(message)


def read_state(path):
    try:return json.loads(path.read_text())
    except (OSError,ValueError):return {}


def main():
    info=APPS[application_id()];root=application_root()
    config=json.loads((root/'config/kit.json').read_text())
    for program in (info['editor_command'][0],'sooperlooper','Xephyr','openbox'):
        if not shutil.which(program):raise RuntimeError('Programma mancante: '+program)
    from midimix_setup import prepare
    prepare(Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'ardour8')
    if subprocess.run(['jack_control','status'],capture_output=True).returncode:
        subprocess.run(['jack_control','ds','dummy','dps','rate',str(config['sample_rate']),'dps','period',str(config['buffer_size']),'start'],check=True)
    rate=subprocess.check_output(['jack_samplerate'],text=True).strip().splitlines()[-1]
    if int(rate)!=config['sample_rate']:raise RuntimeError(f'JACK richiede {config["sample_rate"]} Hz; attuale {rate} Hz.')
    common=Path(__file__).resolve().parent
    def unit(name,command,env=()):
        start(['--unit='+name,'--working-directory='+str(root),*env,*command])
    unit(info['engine_unit'],[sys.executable,str(common/'looper_service.py')])
    wait(lambda:read_state(STATUS).get('ready'), 'I due SooperLooper non sono pronti.')
    gui_unit=info['gui_state'].removesuffix('.json');state=RUNTIME/info['gui_state']
    state.unlink(missing_ok=True)
    unit(gui_unit,[sys.executable,str(common/'kit_gui.py')])
    wait(lambda:active(gui_unit) and read_state(state).get('ready'), 'Contenitore grafico non pronto.')
    gui=read_state(state)
    # Keep the editor's settings and banks separate from standalone Guitarix.
    settings=root/'state/editor-config';settings.mkdir(parents=True,exist_ok=True)
    for relative,defaults in info.get('editor_settings',{}).items():
        path=settings/relative;path.parent.mkdir(parents=True,exist_ok=True)
        if not path.exists():path.write_text(json.dumps(defaults,indent=2)+'\n')
    env=['--setenv='+key+'='+value for key,value in dict(DISPLAY=gui['display'],XAUTHORITY=gui['xauthority'],GDK_BACKEND='x11',XDG_CONFIG_HOME=str(settings)).items()]
    command=[part.format(root=str(root)) for part in info['editor_command']]
    unit(info['editor_unit'],command,env)
    unit(application_id().removesuffix('-kit')+'-graph',[sys.executable,str(common/'editor_chain.py')])
    def editor_ready():
        if not active(info['editor_unit']):raise RuntimeError(info['editor_title']+' si è chiuso: controllare i log del kit.')
        result=subprocess.run(['wmctrl','-lp'],env=dict(os.environ,DISPLAY=gui['display'],XAUTHORITY=gui['xauthority']),capture_output=True,text=True)
        return any(info['window_title'] in row for row in result.stdout.splitlines())
    wait(editor_ready,'La finestra di '+info['editor_title']+' non è pronta.')


if __name__=='__main__':main()
