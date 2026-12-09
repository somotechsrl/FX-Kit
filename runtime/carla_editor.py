#!/usr/bin/python3
"""Original Carla rack UI plus a private control socket for the shared FX panel."""
import json,os,signal,socket,sys,time
from pathlib import Path
sys.path.insert(0,'/usr/share/carla')
os.environ.setdefault('CARLA_CLIENT_NAME','FXKit_Carla')
# On the desktop X11 display, libdbus can warn while releasing a private
# connection during Qt startup. Keep that warning from aborting the rack.
os.environ.setdefault('DBUS_FATAL_WARNINGS','0')
from carla_host import CarlaApplication,setUpSignals,initHost,HostWindow,loadHostSettings,QApplication
from carla_backend import ENGINE_PROCESS_MODE_CONTINUOUS_RACK
from carla_backend import PARAMETER_ACTIVE,PARAMETER_DRYWET,PLUGIN_CAN_DRYWET
from PyQt5.QtCore import QTimer
from carla_parameters import parameters as plugin_parameters
from parameter_controls import parameter_state,validate_changes,verify_changes


class Controller:
    def __init__(self,host,gui):
        self.host=host;self.gui=gui;self.selected=0;self.loaded=False;self.saved=0;self.stopping=False;self.closed=False
        self.root=Path.home();self.project=self.root/'session.carxp'
        self.wet_mix={}
        self.post_fx=bool(os.environ.get('FX_KIT_POST_FX'))
        if self.post_fx:
            from post_fx import remove_ready_file
            remove_ready_file(self.root)
        self.path=self.root/'control.sock';self.path.unlink(missing_ok=True)
        self.server=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.server.bind(str(self.path));self.path.chmod(0o600);self.server.listen(4);self.server.setblocking(False)
        self.timer=QTimer();self.timer.timeout.connect(self.tick);self.timer.start(40)
    def save(self):
        if self.loaded and self.host.is_engine_running():
            temporary=self.project.with_name('session.tmp.carxp')
            if self.host.save_project(str(temporary)):
                temporary.replace(self.project)
                self.save_wet_mix(self.project)
    def save_wet_mix(self,project):
        path=project.with_suffix('.wet-mix.json')
        data={effect['id']:self.wet_mix[effect['id']] for effect in self.snapshot()['effects']
              if effect['id'] in self.wet_mix and self.host.get_internal_parameter_value(effect['slot'],PARAMETER_DRYWET)==0}
        if not data:
            path.unlink(missing_ok=True)
            return
        contents=json.dumps(data)
        if path.is_file() and path.read_text()==contents:return
        temporary=path.with_suffix('.tmp')
        temporary.write_text(contents);temporary.replace(path)
    def load_wet_mix(self,project):
        try:
            data=json.loads(project.with_suffix('.wet-mix.json').read_text())
            self.wet_mix={key:value for key,value in data.items() if type(value) in (float,int) and 0<value<=1} if isinstance(data,dict) else {}
        except (OSError,ValueError):
            self.wet_mix={}
    def request_stop(self):
        if self.stopping:return
        self.stopping=True
        # Leave the signal handler before invoking Carla's Qt/JACK shutdown.
        QTimer.singleShot(0,self.stop)
    def stop(self):
        self.timer.stop();self.save()
        # HostWindow closes the JACK engine through set_engine_about_to_close,
        # engine_close and its asynchronous retry before quitting Qt.
        self.gui.fCustomStopAction=self.gui.CUSTOM_ACTION_APP_CLOSE
        self.gui.close()
    def close(self):
        if self.closed:return
        self.closed=True;self.timer.stop()
        if self.post_fx:
            from post_fx import remove_ready_file
            remove_ready_file(self.root)
        self.save();self.server.close();self.path.unlink(missing_ok=True)
    def ratatouille_enable_parameter(self,slot,info):
        if info['label']!='urn:brummer:ratatouille':
            return None
        return next((index for index in range(self.host.get_parameter_count(slot))
                     if self.host.get_parameter_info(slot,index)['symbol']=='ENABLE'),None)
    def snapshot(self):
        effects=[]
        for slot in range(self.host.get_current_plugin_count()):
            info=self.host.get_plugin_info(slot)
            enabled=bool(self.host.get_internal_parameter_value(slot,PARAMETER_ACTIVE))
            parameter=self.ratatouille_enable_parameter(slot,info)
            dry_wet=bool(info['hints'] & PLUGIN_CAN_DRYWET)
            if enabled and parameter is not None:
                enabled=self.host.get_current_parameter_value(slot,parameter)>=.5
            elif enabled and dry_wet:
                enabled=self.host.get_internal_parameter_value(slot,PARAMETER_DRYWET)>0
            effects.append(dict(slot=slot,id=info['label']+'|'+info['name'],name=info['name'],enabled=enabled,
                                toggle_available=parameter is not None or dry_wet))
        self.selected=min(self.selected,max(0,len(effects)-1));effect=effects[self.selected] if effects else None
        return dict(connected=True,patch_number=1,patch_count=1,patch_name='Sessione Carla',patches=[dict(number=1,name='Sessione Carla')],effects=effects,effect_count=len(effects),effect_number=self.selected+1 if effect else 0,effect_slot=effect['slot'] if effect else None,effect_name=effect['name'] if effect else 'Nessun plugin',enabled=effect['enabled'] if effect else False)
    def execute(self,action):
        if not self.loaded:
            error=self.host.get_last_error()
            raise ValueError('Carla: '+error if error else 'Avvio di Carla…')
        state=self.snapshot()
        if not action:return state
        request=action if isinstance(action,dict) else {};op=request.get('op',action)
        if request.get('patch',1)!=1:raise ValueError('Sessione cambiata')
        if 'slot' in request:
            slot=request['slot']
            if type(slot) is not int or not 0<=slot<len(state['effects']) or request.get('effect_id',state['effects'][slot]['id'])!=state['effects'][slot]['id']:raise ValueError('Plugin cambiato: ripeti il comando')
            self.selected=slot;state=self.snapshot()
        if op in ('scene-save','scene-load'):
            path=Path(request['path']).resolve()
            # Only the private kit scene folder is accepted by this endpoint.
            if not path.is_relative_to(self.root.parents[1]/'performances'):raise ValueError('Percorso scena non valido')
            if op=='scene-save':
                if not self.host.save_project(str(path)):raise ValueError('Salvataggio progetto Carla non riuscito')
                self.save_wet_mix(path)
            else:
                if not path.is_file():raise ValueError('Progetto Carla mancante')
                if not self.host.remove_all_plugins():raise ValueError('Carla non ha liberato il rack')
                if not self.host.load_project(str(path)):raise ValueError('Caricamento progetto Carla non riuscito')
                self.load_wet_mix(path)
                self.selected=0;self.save()
            return self.snapshot()
        if op in ('effect-next','effect-previous'):self.selected=(self.selected+(1 if op=='effect-next' else -1))%max(1,len(state['effects']))
        elif op=='select-effect':pass
        elif op in ('parameters','set-parameters'):
            if not state['effects']:raise ValueError('Aggiungi un plugin nell’editor Carla')
            parameters=plugin_parameters(self.host,self.selected)
            if op=='set-parameters':
                changes=request.get('values');validated=validate_changes(parameters,changes)
                for parameter,value in validated:self.host.set_parameter_value(self.selected,int(parameter['id']),float(value))
                parameters=plugin_parameters(self.host,self.selected);verify_changes(parameters,changes)
            return parameter_state(self.snapshot(),parameters)
        elif op=='toggle':
            if not state['effects']:raise ValueError('Aggiungi un plugin nell’editor Carla')
            effect=state['effects'][self.selected]
            if not effect['toggle_available']:raise ValueError('Carla non offre un bypass Dry/Wet per questo plugin')
            enabled=not state['enabled']
            parameter=self.ratatouille_enable_parameter(self.selected,self.host.get_plugin_info(self.selected))
            if parameter is None:
                wet=self.host.get_internal_parameter_value(self.selected,PARAMETER_DRYWET)
                if enabled:
                    if wet==0:self.host.set_drywet(self.selected,self.wet_mix.get(effect['id'],1.))
                    if not self.host.get_internal_parameter_value(self.selected,PARAMETER_ACTIVE):
                        self.host.set_active(self.selected,True)
                else:
                    self.wet_mix[effect['id']]=wet
                    self.host.set_drywet(self.selected,0.)
            else:
                # Keep the LV2 instance active so its audio workers survive bypass.
                self.host.set_parameter_value(self.selected,parameter,float(enabled))
                if enabled and not self.host.get_internal_parameter_value(self.selected,PARAMETER_ACTIVE):
                    self.host.set_active(self.selected,True)
            result=self.snapshot()
            if result['enabled']==state['enabled']:raise ValueError('Carla non ha confermato On/Off')
            return result
        else:raise ValueError('Gestisci progetti e parametri nell’editor Carla')
        return self.snapshot()
    def tick(self):
        if self.host.is_engine_running() and not self.loaded:
            if self.project.is_file() and not self.host.load_project(str(self.project)):return
            self.load_wet_mix(self.project)
            self.loaded=True
            if self.post_fx:
                from post_fx import mark_ready
                mark_ready(self.root)
        if self.loaded and time.monotonic()-self.saved>=3:
            self.save();self.saved=time.monotonic()
        try:stream,_=self.server.accept()
        except BlockingIOError:return
        with stream:
            stream.settimeout(.1)
            try:
                data=b''
                while not data.endswith(b'\n'):
                    block=stream.recv(4096)
                    if not block:raise ValueError('Richiesta interrotta')
                    data+=block
                    if len(data)>65536:raise ValueError('Richiesta eccessiva')
                reply={'state':self.execute(json.loads(data))}
            except Exception as exc:reply={'error':str(exc)}
            try:stream.sendall((json.dumps(reply)+'\n').encode())
            except OSError:pass


class OwnedHostWindow(HostWindow):
    def closeEvent(self,event):
        controller=getattr(self,'controller',None)
        if controller is not None:controller.save()
        super().closeEvent(event)


def main():
    app=CarlaApplication('Carla2-Rack','/usr');setUpSignals()
    from carla_catalog import configure_plugin_paths
    post_number=os.environ.get('FX_KIT_POST_FX')
    configure_plugin_paths(shared_input=bool(post_number))
    from post_fx import DRUMS,Rack
    number=DRUMS if post_number==DRUMS else int(post_number) if post_number else None
    host=initHost(Rack(number).process if number is not None else 'fx-kit-carla','/usr',False,False,True)
    host.processMode=ENGINE_PROCESS_MODE_CONTINUOUS_RACK;host.processModeForced=True;host.audioDriverForced='JACK'
    loadHostSettings(host)
    gui=OwnedHostWindow(host,True);gui.showIfNeeded()
    controller=Controller(host,gui);gui.controller=controller
    # NativeEditors owns this process. Save before its graceful termination.
    def stop(*_):controller.request_stop()
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    QApplication.instance().aboutToQuit.connect(controller.close)
    app.exit_exec()


if __name__=='__main__':main()
