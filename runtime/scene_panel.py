"""Small Master library: named save, recall and deletion of a complete loop setup."""
import json,shutil,uuid
from concurrent.futures import ThreadPoolExecutor
from gi.repository import Gtk,GLib
from compact_fields import CompactFields
from section_style import action_button
from performance_scenes import SceneStore,EngineScenes,write_json,capture_effects,restore_effects
import device_settings


class ScenePanel(Gtk.Box):
    def __init__(self,root,config,runtime,drums,effects=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=6)
        self.set_halign(Gtk.Align.START)
        self.root=root;self.config=config;self.drums=drums;self.effects=effects
        self.store=SceneStore(root);self.engines=EngineScenes(config,runtime)
        self.loaded_scene=None;self.busy=False;self.closed=False;self.future=None
        self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='FX-Kit scenes')
        self.selector=Gtk.ComboBoxText.new_with_entry();self.selector.set_halign(Gtk.Align.START)
        self.name=self.selector.get_child();self.name.set_width_chars(18);self.name.set_max_length(128)
        self.name.set_placeholder_text('Nome del loop');self.name.get_accessible().set_name('Nome del loop salvato o nuovo nome')
        self.name.connect('activate',lambda _:self.save())
        self.pack_start(self.selector,False,False,0)
        actions=CompactFields(spacing=6,row_spacing=4)
        for label,role,callback in (('Nuovo','add',self.new),('Carica','load',self.load),('Salva','save',self.save),('Elimina','delete',self.delete)):
            button=action_button(label,role);button.connect('clicked',lambda _,fn=callback:fn());actions.add(button)
        self.pack_start(actions,False,False,0)
        self.refresh();self.timer=GLib.timeout_add(50,self.poll)
    def new(self):
        try:
            self.require_idle();self.loaded_scene=None;self.selector.set_active(-1);self.name.set_text('');self.name.grab_focus()
            self.notice('Nuovo salvataggio · inserisci il nome del loop')
        except ValueError as exc:self.notice(str(exc))
    def notice(self,text):self.drums.status.notify(text,8)
    def refresh(self,selected=None):
        self.selector.remove_all()
        for row in self.store.entries():self.selector.append(row['scene'],row['name'])
        if selected:self.selector.set_active_id(selected)
    def require_idle(self):
        if self.busy:raise ValueError('Attendi la fine dell’operazione')
        if self.effects and self.effects.pending_device is not None:raise ValueError('Attendi il cambio del dispositivo effetti')
    def settings(self):
        return dict(version=1,instances=self.config['instances'],drums=self.drums.scene_settings(),device=device_settings.load())
    def backend_job(self,fn,*args):
        if self.effects:return self.effects.executor.submit(fn,self.effects.backend,*args).result(timeout=60)
    def capture(self,folder,settings):
        self.engines.save(folder);data=dict(settings)
        data['effects']=self.backend_job(capture_effects,folder)
        if self.effects:data['effect_device']=self.effects.device_id
        shutil.copy2(self.root/'config/kit.json',folder/'kit.json');write_json(folder/'scene.json',data)
    def apply(self,folder,data):
        self.engines.load(folder)
        if self.effects and data.get('effect_device',self.effects.device_id)==self.effects.device_id:self.backend_job(restore_effects,folder,data.get('effects'))
        prefs=data.get('device',{})
        routing={key:prefs[key] for key in ('direct_input','direct_output','output_levels') if key in prefs}
        if routing:device_settings.save(**routing)
    def submit(self,worker,complete):
        self.require_idle();self.busy=True;self.set_sensitive(False)
        if self.effects:self.effects.suspended=True
        self.future=self.executor.submit(worker);self.complete=complete
    def save(self):
        try:
            self.require_idle();self.engines.states();name=self.name.get_text().strip()
            if not name:raise ValueError('Scrivi il nome del loop')
            existing=self.store.find_name(name);settings=self.settings();self.notice('Salvataggio loop…')
            def done(ident):
                self.loaded_scene=ident;self.refresh(ident);self.notice('Loop sovrascritto' if existing else 'Loop salvato')
            self.submit(lambda:self.store.create(name,lambda folder:self.capture(folder,settings)),done)
        except (OSError,ValueError) as exc:self.notice(str(exc))
    def load(self):
        try:
            self.require_idle();entry=self.store.find_name(self.name.get_text())
            if not entry:raise ValueError('Seleziona un loop salvato')
            if self.drums.player.player is not None or self.drums.player.loading:raise ValueError('Ferma il Master prima di caricare')
            self.engines.states(stopped=True);folder,data=self.store.validate(entry['scene'],self.config['instances']);old=self.settings()
            recovery=self.store.root/'.recovery'/uuid.uuid4().hex;recovery.mkdir(parents=True)
            self.notice('Caricamento loop…')
            def work():
                self.capture(recovery,old)
                try:self.apply(folder,data)
                except Exception as exc:
                    try:self.apply(recovery,json.loads((recovery/'scene.json').read_text()))
                    except Exception as rollback:raise RuntimeError(f'{exc} · recupero non riuscito: {rollback} · copia: {recovery}') from exc
                    raise RuntimeError(f'{exc} · loop precedente recuperato') from exc
            def done(_):
                self.drums.restore_scene(data['drums'],True);self.loaded_scene=entry['scene'];self.refresh(entry['scene']);self.notice('Loop caricato')
            self.submit(work,done)
        except (OSError,ValueError,KeyError) as exc:self.notice(str(exc))
    def delete(self):
        try:
            self.require_idle();entry=self.store.find_name(self.name.get_text())
            if not entry:raise ValueError('Seleziona un loop salvato')
            dialog=Gtk.MessageDialog(transient_for=self.get_toplevel(),modal=True,message_type=Gtk.MessageType.QUESTION,buttons=Gtk.ButtonsType.OK_CANCEL,text='Eliminare '+entry['name']+'?')
            def response(_,choice):
                dialog.destroy()
                if choice!=Gtk.ResponseType.OK:return
                try:self.delete_selected(entry)
                except (OSError,ValueError) as exc:self.notice(str(exc))
            dialog.connect('response',response);dialog.show_all()
        except (OSError,ValueError) as exc:self.notice(str(exc))
    def delete_selected(self,entry=None):
        """One deletion path after confirmation in either native or browser UI."""
        self.require_idle();entry=entry or self.store.find_name(self.name.get_text())
        if not entry:raise ValueError('Seleziona un loop salvato')
        def done(result):
            self.loaded_scene=None;self.refresh();self.name.set_text('');self.notice('Loop eliminato' if not result['cleanup_error'] else 'Voce eliminata · '+result['cleanup_error'])
        self.submit(lambda:self.store.delete_scene(entry['scene']),done)
    def poll(self):
        if self.closed:return False
        if self.future and self.future.done():
            future=self.future;self.future=None;self.busy=False;self.set_sensitive(True)
            if self.effects:self.effects.suspended=False
            try:self.complete(future.result())
            except Exception as exc:self.notice(str(exc))
        return True
    def close(self):
        self.closed=True;GLib.source_remove(self.timer);self.executor.shutdown(wait=True,cancel_futures=True)
