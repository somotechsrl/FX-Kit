"""Save and recall complete performances independently of the client."""
import json,uuid
from concurrent.futures import ThreadPoolExecutor
from gi.repository import GLib
from performance_scenes import SceneStore,EngineScenes,write_json,capture_effects,restore_effects


class SceneEngine:
    def __init__(self,root,config,runtime,drums,effects=None):
        self.root=root;self.config=config;self.drums=drums;self.effects=effects
        self.store=SceneStore(root);self.engines=EngineScenes(config,runtime)
        self.loaded_scene=None;self.busy=False;self.closed=False;self.future=None
        self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='FX-Kit scenes')
        self.timer=GLib.timeout_add(50,self.poll)

    def new(self):
        self.require_idle()
        self.loaded_scene=None
        self.notice('Nuovo salvataggio · inserisci il nome del loop')

    def changed(self, selected):
        pass

    def busy_changed(self):
        pass

    def notice(self,text):self.drums.status.notify(text,8)

    def require_idle(self):
        if self.busy:raise ValueError('Attendi la fine dell’operazione')
        if self.effects and self.effects.pending_device is not None:raise ValueError('Attendi il cambio del dispositivo effetti')

    def settings(self):
        return dict(version=1,instances=self.config['instances'],drums=self.drums.scene_settings())

    def backend_job(self,fn,*args):
        if self.effects:return self.effects.executor.submit(fn,self.effects.backend,*args).result(timeout=60)

    def capture(self,folder,settings):
        self.engines.save(folder);data={key:settings[key] for key in ('version','instances','drums')}
        data['effects']=self.backend_job(capture_effects,folder)
        if self.effects:data['effect_device']=self.effects.device_id
        write_json(folder/'scene.json',data)

    def apply(self,folder,data):
        self.engines.load(folder)
        if self.effects and data.get('effect_device',self.effects.device_id)==self.effects.device_id:self.backend_job(restore_effects,folder,data.get('effects'))
        # Legacy scenes may contain device/routing preferences. They belong to
        # the running installation and must never be restored by a Master loop.

    def submit(self,worker,complete):
        self.require_idle();self.busy=True;self.busy_changed()
        if self.effects:self.effects.suspended=True
        self.future=self.executor.submit(worker);self.complete=complete

    def poll(self):
        if self.closed:return False
        if self.future and self.future.done():
            future=self.future;self.future=None;self.busy=False;self.busy_changed()
            if self.effects:self.effects.suspended=False
            try:self.complete(future.result())
            except Exception as exc:self.notice(str(exc))
        return True

    def close(self):
        self.closed=True;GLib.source_remove(self.timer);self.executor.shutdown(wait=True,cancel_futures=True)

    def save(self, name):
        self.require_idle();self.engines.states();name=name.strip()
        if not name:raise ValueError('Scrivi il nome del loop')
        existing=self.store.find_name(name);settings=self.settings();self.notice('Salvataggio loop…')
        def done(ident):
            self.loaded_scene=ident;self.changed(ident);self.notice('Loop sovrascritto' if existing else 'Loop salvato')
        self.submit(lambda:self.store.create(name,lambda folder:self.capture(folder,settings)),done)

    def export_archive(self, name, destination):
        from scene_archive import export_scene
        self.require_idle()
        if not self.store.find_name(name):raise ValueError('Seleziona un loop salvato')
        self.notice('Esportazione loop…')
        self.submit(lambda:export_scene(self.store,name,destination,self.config['instances']),
                    lambda _:self.notice('Loop esportato'))
        return self.future

    def import_archive(self, source, cleanup=False):
        from pathlib import Path
        from scene_archive import import_scene
        self.require_idle();self.notice('Importazione loop…')
        def work():
            try:return import_scene(self.store,source,self.config['instances'])
            finally:
                if cleanup:Path(source).unlink(missing_ok=True)
        def done(ident):
            self.changed(ident);self.notice('Loop importato · premi Carica per usarlo')
        self.submit(work,done)

    def load(self, name):
        self.require_idle();entry=self.store.find_name(name)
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
            self.drums.restore_scene(data['drums'],True);self.loaded_scene=entry['scene'];self.changed(entry['scene']);self.notice('Loop caricato')
        self.submit(work,done)

    def delete_selected(self,entry):
        """One deletion path after confirmation in either native or browser UI."""
        self.require_idle();entry=self.store.find_name(entry) if isinstance(entry,str) else entry
        if not entry:raise ValueError('Seleziona un loop salvato')
        def done(result):
            self.loaded_scene=None;self.changed(None);self.notice('Loop eliminato' if not result['cleanup_error'] else 'Voce eliminata · '+result['cleanup_error'])
        self.submit(lambda:self.store.delete_scene(entry['scene']),done)
