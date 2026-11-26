"""Shared master scene controls and named, draggable performance set lists."""
from concurrent.futures import ThreadPoolExecutor
import copy
import json
from pathlib import Path
import shutil
import uuid
import socket
from multi_loop import context_socket
from context_controls import ContextButton,ContextToggleButton,set_action_context
from gi.repository import Gtk, GLib, Pango
from performance_scenes import SceneStore,EngineScenes,write_json,capture_effects,restore_effects
from tonelib_inputs import load_controls,update_controls
import device_settings
from section_style import action_button,style_action


class SetlistPanel(Gtk.Box):
    def __init__(self,root,config,runtime,drums,mixer,effects=None,switch_context=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=8)
        self.get_style_context().add_class('compact-looper')
        self.switch_context=switch_context
        self.root=Path(root);self.config=config;self.drums=drums;self.mixer=mixer;self.effects=effects
        self._frame=None
        self.store=SceneStore(root);self.engines=EngineScenes(config,runtime)
        self.drums.on_settings_changed=self.drums_modified
        self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='FX-Kit scenes')
        self.closed=False;self.future=None;self.active=False;self.current=-1;self.pipeline=None;self.play_generation=None;self.program=None;self.config_future=None;self.presented=-1
        self.rows=[];self.list_name='';self.list_id=None;self.dialog=None;self.scene_dialog=None;self.loaded_scene=None;self.loop_enabled=False;self.setting_loop=False;self.rollback=None;self.busy=False
        self.name=Gtk.Entry();self.name.set_width_chars(14);self.name.set_max_length(128);self.name.set_placeholder_text('Nome scena')
        self.name.get_accessible().set_name('Nome della scena da salvare')
        save=action_button('Salva scena','save');save.connect('clicked',lambda _:self.save_scene())
        from compact_fields import CompactFields,compact_selector
        line=CompactFields(spacing=6,row_spacing=6);line.add(self.name);line.add(save)
        self.scene_controls=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=6)
        self.scene_controls.get_style_context().add_class('compact-looper');self.scene_form=line
        self.scene_selector=compact_selector('Scene salvate',18)
        self.scene_controls.pack_start(self.scene_selector,False,False,0)
        scene_actions=CompactFields(spacing=6,row_spacing=6)
        for label,role,callback in (('Modifica…','edit',self.edit_scene),('Richiama','load',self.recall_scene),('Salva','save',self.save_current_scene),('Elimina','delete',self.delete_catalogue_scene)):
            button=action_button(label,role);button.connect('clicked',lambda _,fn=callback:fn());scene_actions.add(button)
        self.scene_controls.pack_start(scene_actions,False,False,0)
        self.get_style_context().add_class('compact-looper')
        saved=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4)
        caption=Gtk.Label(label='Scalette salvate',xalign=0);caption.get_style_context().add_class('field-caption')
        saved.pack_start(caption,False,False,0)
        list_picker=CompactFields(spacing=6,row_spacing=6)
        self.list_selector=compact_selector('Scalette salvate',16)
        list_picker.add(self.list_selector)
        list_actions=CompactFields(spacing=6,row_spacing=6)
        recall=action_button('Richiama','load');recall.connect('clicked',lambda _:self.recall_list());list_actions.add(recall)
        for label,role,callback in (('Modifica…','edit',self.open_dialog),('Elimina','delete',self.delete_selected_list)):
            button=action_button(label,role);button.connect('clicked',lambda _,fn=callback:fn());list_actions.add(button)
        saved.pack_start(list_picker,False,False,0);saved.pack_start(list_actions,False,False,0);self.pack_start(saved,False,False,0)
        sequence=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4)
        caption=Gtk.Label(label='Sequenza',xalign=0);caption.get_style_context().add_class('field-caption')
        sequence.pack_start(caption,False,False,0)
        self.selector=compact_selector('Scena nella scaletta',22)
        scene_picker=CompactFields(spacing=6,row_spacing=6);scene_picker.add(self.selector)
        self.recall_entry_button=action_button('Richiama','load');self.recall_entry_button.connect('clicked',lambda _:self.load(self.selector.get_active(),False));scene_picker.add(self.recall_entry_button)
        sequence.pack_start(scene_picker,False,False,0)
        self.loop_button=Gtk.ToggleButton(label='Loop · Off');style_action(self.loop_button,'neutral')
        self.loop_button.get_accessible().set_name('Ripeti scaletta')
        self.loop_button.set_tooltip_text('Ripeti tutta la scaletta. Impostabile prima di Play; conservato nella scaletta salvata.')
        self.loop_button.connect('toggled',self.change_loop);list_actions.add(self.loop_button);self.loop_button.set_halign(Gtk.Align.START)
        self.pack_start(sequence,False,False,0)
        self.progress_text=Gtk.Label(label='Scaletta',xalign=0);self.progress_text.set_ellipsize(Pango.EllipsizeMode.END)
        self.progress_text.set_selectable(True);self.pack_start(self.progress_text,False,False,0)
        transport=Gtk.Box(spacing=4,homogeneous=True)
        self.play=ContextToggleButton(label='A · Play');self.play.connect('toggled',self.toggle_play)
        self.play.get_style_context().add_class('transport-play');transport.pack_start(self.play,True,True,0)
        self.transport_buttons=[self.play]
        for label,action,style in (('B · Pause','pause','transport-pause'),('C · Stop','stop','transport-stop'),('D · Switch','next','context-switch')):
            button=Gtk.Button(label=label) if action=='next' else ContextButton(label=label)
            button.get_style_context().add_class(style)
            button.connect('clicked',lambda _,a=action:self.control_action(a));transport.pack_start(button,True,True,0)
            self.transport_buttons.append(button)
        from compact_fields import dock_controls
        self.transport=dock_controls(self,transport)
        self.socket_path=Path(runtime)/context_socket(config,'setlists');self.socket_path.parent.mkdir(parents=True,exist_ok=True)
        self.socket_path.unlink(missing_ok=True);self.socket=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
        self.socket.bind(str(self.socket_path));self.socket_path.chmod(0o600);self.socket.setblocking(False)
        self.socket_watch=GLib.io_add_watch(self.socket,GLib.IO_IN,self.receive_command)
        self.controls=[self.scene_controls,sequence,saved]
        try:
            saved=self.store.root/'last-setlist.json'
            if saved.exists():
                self.list_id=json.loads(saved.read_text())['id'];data=self.store.load_list(self.list_id);self.rows=data['entries'];self.list_name=data['name'];self.set_loop(data['loop'])
        except (OSError,ValueError,KeyError) as exc:self.notice(str(exc))
        self.refresh()
        self.timer=GLib.timeout_add(30,self.tick)

    def drums_modified(self):
        if self.loaded_scene:
            row=next((row for row in self.store.entries() if row['scene']==self.loaded_scene),None)
            if row:self.notice(f'Batteria di {row["name"]} modificata · salva la scena')

    def set_loop(self,enabled):
        self.setting_loop=True
        try:
            self.loop_enabled=bool(enabled);self.loop_button.set_active(self.loop_enabled)
            self.loop_button.set_label('Loop · On' if self.loop_enabled else 'Loop · Off')
            style=self.loop_button.get_style_context()
            style.remove_class('action-neutral' if self.loop_enabled else 'action-load')
            style.add_class('action-load' if self.loop_enabled else 'action-neutral')
        finally:self.setting_loop=False
    def change_loop(self,button):
        if self.setting_loop:return
        previous=self.loop_enabled
        try:
            self.require_idle();self.set_loop(button.get_active())
            if self.list_id:self.store.set_list_loop(self.list_id,self.loop_enabled)
            self.notice('Loop scaletta attivo' if self.loop_enabled else 'Loop scaletta disattivato')
        except (OSError,ValueError) as exc:self.set_loop(previous);self.notice(str(exc))

    def edit_scene(self):
        try:
            self.require_idle()
            if not self.store.entries():self.open_scene_dialog();return
            entry=copy.deepcopy(self.catalogue_entry())
            if entry['scene']==self.loaded_scene:self.open_scene_dialog()
            else:self.load(-1,False,entry=entry,on_loaded=self.open_scene_dialog)
        except (OSError,ValueError) as exc:self.notice(str(exc))

    def open_scene_dialog(self):
        if self.scene_dialog:self.scene_dialog.present();return
        dialog=Gtk.Dialog(title='Scene',transient_for=self.get_toplevel(),flags=Gtk.DialogFlags.DESTROY_WITH_PARENT)
        self.scene_dialog=dialog;style_action(dialog.add_button('Chiudi',Gtk.ResponseType.CLOSE),'neutral')
        dialog.set_default_size(430,180)
        outer=dialog.get_content_area();outer.set_spacing(8);outer.set_border_width(12);outer.get_style_context().add_class('compact-looper')
        from compact_fields import CompactFields,compact_selector
        picker=compact_selector('Scena da modificare',22)
        for row in self.store.entries():picker.append(row['scene'],row['name'])
        picker.set_active_id(self.loaded_scene)
        outer.pack_start(picker,False,False,0)
        actions=CompactFields(spacing=6,row_spacing=6)
        def recall():
            row=next((row for row in self.store.entries() if row['scene']==picker.get_active_id()),None)
            if row:self.load(-1,False,entry=copy.deepcopy(row))
        def new_scene():
            self.loaded_scene=None;self.name.set_text('');self.name.grab_focus()
        for label,role,fn in (('Nuova','add',new_scene),('Richiama','load',recall),('Duplica','copy',self.duplicate_catalogue_scene),('Elimina','delete',self.delete_catalogue_scene)):
            button=action_button(label,role);button.connect('clicked',lambda _,callback=fn:callback());actions.add(button)
        def selected(_):
            self.scene_selector.set_active_id(picker.get_active_id());recall()
        picker.connect('changed',selected)
        outer.pack_start(actions,False,False,0)
        outer.pack_start(Gtk.Label(label='Nome scena',xalign=0),False,False,0)
        outer.pack_start(self.scene_form,False,False,0)
        def close(*_):
            outer.remove(self.scene_form);self.scene_dialog=None;dialog.destroy()
        dialog.connect('response',close);dialog.connect('delete-event',lambda *_:(close(),True)[1])
        dialog.show_all()

    def refresh_catalogue(self,selected=None):
        previous=selected or self.scene_selector.get_active_id()
        self.scene_selector.remove_all();entries=self.store.entries()
        for row in entries:self.scene_selector.append(row['scene'],row['name'])
        if previous and any(row['scene']==previous for row in entries):self.scene_selector.set_active_id(previous)
        elif entries:self.scene_selector.set_active(0)
    def refresh_lists(self,selected=None):
        previous=selected or self.list_selector.get_active_id() or self.list_id
        self.list_selector.remove_all();lists=self.store.lists()
        for key,title in lists:self.list_selector.append(key,title)
        if previous and any(key==previous for key,_ in lists):self.list_selector.set_active_id(previous)
        elif lists:self.list_selector.set_active(0)
    def require_idle(self):
        if self.active or self.busy:raise ValueError('Ferma la scaletta e attendi la fine dell’operazione')
    def catalogue_entry(self):
        ident=self.scene_selector.get_active_id()
        row=next((row for row in self.store.entries() if row['scene']==ident),None)
        if row is None:raise ValueError('Seleziona una scena salvata')
        return row
    def recall_scene(self):
        try:
            self.require_idle();self.load(-1,False,entry=copy.deepcopy(self.catalogue_entry()))
        except (OSError,ValueError) as exc:self.notice(str(exc))
    def duplicate_catalogue_scene(self):
        try:
            self.require_idle();row=self.catalogue_entry()
            def done(ident,title):
                self.refresh_catalogue(ident)
                if self.scene_dialog:self.scene_dialog.response(Gtk.ResponseType.CLOSE)
            self.duplicate_scene(row['scene'],row['name'],done)
        except (OSError,ValueError) as exc:self.notice(str(exc))
    def recall_list(self,ident=None):
        try:
            self.require_idle();ident=ident or self.list_selector.get_active_id()
            if not ident:raise ValueError('Seleziona una scaletta salvata')
            data=self.store.load_list(ident)
            self.rows=copy.deepcopy(data['entries']);self.list_name=data['name'];self.list_id=ident;self.current=-1;self.set_loop(data['loop'])
            self.refresh(0);self.refresh_lists(ident)
            write_json(self.store.root/'last-setlist.json',dict(id=ident));self.notice('Scaletta richiamata')
            return data
        except (OSError,ValueError) as exc:self.notice(str(exc));return None
    def confirm_delete(self,title,text,action):
        prompt=Gtk.Dialog(title=title,transient_for=self.scene_dialog or self.dialog or self.get_toplevel(),flags=Gtk.DialogFlags.MODAL|Gtk.DialogFlags.DESTROY_WITH_PARENT)
        prompt.get_style_context().add_class('compact-looper')
        style_action(prompt.add_button('Annulla',Gtk.ResponseType.CANCEL),'neutral');style_action(prompt.add_button('Elimina',Gtk.ResponseType.OK),'delete')
        prompt.set_default_response(Gtk.ResponseType.CANCEL)
        box=prompt.get_content_area();box.set_border_width(12)
        label=Gtk.Label(label=text,xalign=0);label.set_line_wrap(True);label.set_max_width_chars(48);label.set_selectable(True);box.add(label)
        def response(_,result):
            prompt.destroy()
            if result==Gtk.ResponseType.OK:
                try:self.require_idle();action()
                except (OSError,ValueError) as exc:self.notice(str(exc))
        prompt.connect('response',response);prompt.show_all()
    def delete_catalogue_scene(self):
        try:
            self.require_idle();row=self.catalogue_entry();ident=row['scene'];references=self.store.scene_references(ident)
            text=f'Eliminare definitivamente la scena «{row["name"]}» e le sue tracce?'
            if references:text+='\nVerrà rimossa anche da: '+', '.join(title for _,title in references)+'.'
            def remove():
                self.notice('Eliminazione scena…')
                def done(result):
                    self.rows=[entry for entry in self.rows if entry['scene']!=ident];self.current=-1;self.refresh(0)
                    if self.loaded_scene==ident:self.loaded_scene=None;self.name.set_text('')
                    if self.scene_dialog:self.scene_dialog.response(Gtk.ResponseType.CLOSE)
                    self.notice('Scena eliminata'+(' · alcuni file non rimossi: '+result['cleanup_error'] if result['cleanup_error'] else ''))
                self.submit(lambda:self.store.delete_scene(ident,remove_references=True),done)
            self.confirm_delete('Elimina scena',text,remove)
        except (OSError,ValueError) as exc:self.notice(str(exc))
    def delete_selected_list(self):self.delete_list(self.list_selector.get_active_id())
    def delete_list(self,ident,complete=None):
        try:
            self.require_idle()
            if not ident:raise ValueError('Seleziona una scaletta salvata')
            data=self.store.load_list(ident)
            def remove():
                self.notice('Eliminazione scaletta…')
                def done(_):
                    if self.list_id==ident:self.list_id=None;self.list_name='';self.rows=[];self.current=-1
                    self.refresh(0)
                    if complete:complete()
                    self.notice('Scaletta eliminata · scene conservate')
                self.submit(lambda:self.store.delete_list(ident),done)
            self.confirm_delete('Elimina scaletta',f'Eliminare la scaletta «{data["name"]}»?\nLe scene e le tracce rimangono disponibili.',remove)
        except (OSError,ValueError) as exc:self.notice(str(exc))

    def set_context_active(self,active):set_action_context(self.transport_buttons,active)
    def receive_command(self,*_):
        try:self.control_action(self.socket.recv(4096).decode().partition(':')[2])
        except (OSError,ValueError) as exc:self.notice(str(exc))
        return True
    def control_action(self,action):
        if action=='start':
            if self.active:
                if self.drums.master_paused:self.drums.master_transport('pause')
            elif not self.busy:self.play.set_active(True)
        elif action=='pause' and self.active and not self.busy:self.drums.master_transport('pause')
        elif action=='stop':
            self.drums.start_generation+=1;self.finish(True)
        elif action=='next' and self.switch_context:self.switch_context()

    @property
    def frame(self):
        if self._frame is None:
            from section_style import ModuleFrame
            self._frame=ModuleFrame('Scalette','looper',self)
        return self._frame

    def notice(self,text):self.drums.status.notify(text,8)
    def refresh(self,selected=None):
        self.selector.remove_all()
        for i,row in enumerate(self.rows):self.selector.append_text(f'{i+1}. {row["name"]} · ×{row["repeats"]}'+(' · senza intro' if not row['intro'] else ''))
        self.selector.set_active(max(0,min(len(self.rows)-1,self.current if selected is None else selected)) if self.rows else -1)
        self.selector.set_tooltip_text(self.list_name or 'Scaletta non salvata')
        if not self.active:self.progress_text.set_text(f'{self.list_name or "Scaletta"} · {len(self.rows)} scene')
        self.play.set_sensitive(bool(self.rows) and not self.busy)
        self.refresh_catalogue(self.rows[self.current]['scene'] if self.active and 0<=self.current<len(self.rows) else None)
        self.refresh_lists()
    def set_busy(self,value):
        self.busy=value
        self.drums.grid.set_sensitive(not value and not self.active)
        for control in self.controls:control.set_sensitive(not value and not self.active)
        self.play.set_sensitive(bool(self.rows) and not value)
        if self.effects:self.effects.suspended=value;self.effects.set_sensitive(not value)
        if self.dialog:self.dialog.set_sensitive(not value)
        if self.scene_dialog:self.scene_dialog.set_sensitive(not value and not self.active)
    def submit(self,worker,complete):
        if self.busy:raise ValueError('Attendi l’operazione in corso')
        if self.effects and self.effects.pending_device is not None:raise ValueError('Attendi il cambio del dispositivo effetti')
        self.set_busy(True);self.future=self.executor.submit(worker);self.on_complete=complete
    def settings(self):
        return dict(version=1,instances=self.config['instances'],drums=self.drums.scene_settings(),inputs={'solo':load_controls()['solo']},device=device_settings.load())
    def backend_job(self,fn,*args):
        if not self.effects:return None
        # The existing serial executor owns the backend; never access it from GTK.
        return self.effects.executor.submit(fn,self.effects.backend,*args).result(timeout=60)
    def capture(self,folder,settings):
        self.engines.save(folder)
        data=copy.deepcopy(settings)
        data['effects']=self.backend_job(capture_effects,folder)
        if self.effects:data['effect_device']=self.effects.device_id
        shutil.copy2(self.root/'config/kit.json',folder/'kit.json')
        write_json(folder/'scene.json',data)
    def save_current_scene(self):
        try:
            self.require_idle()
            if self.loaded_scene and self.name.get_text().strip():self.save_scene()
            else:self.open_scene_dialog()
        except (OSError,ValueError) as exc:self.notice(str(exc))

    def save_scene(self):
        try:
            if self.active:raise ValueError('Ferma la scaletta prima di salvare una scena')
            self.engines.states();settings=self.settings();name=self.name.get_text()
            if not name.strip():raise ValueError('Inserisci il nome della scena')
            self.notice('Salvataggio scena e tracce…')
            existing=next((row for row in self.store.entries() if row['scene']==self.loaded_scene and row['name']==name.strip()),None)
            def work():
                capture=lambda folder:self.capture(folder,settings)
                return self.store.update(existing['scene'],capture) if existing else self.store.create(name,capture)
            def complete(ident):
                row=next(row for row in self.store.entries() if row['scene']==ident)
                if not existing:self.rows.append(copy.deepcopy(row))
                self.loaded_scene=ident;self.refresh(self.current if existing else len(self.rows)-1);self.refresh_catalogue(ident)
                self.notice('Scena aggiornata' if existing else 'Scena salvata · aggiunta alla scaletta')
                if self.scene_dialog:self.scene_dialog.response(Gtk.ResponseType.CLOSE)
            self.submit(work,complete)
        except (OSError,ValueError) as exc:self.notice(str(exc))
    def duplicate_scene(self,ident,name,complete):
        if self.busy or self.active:return
        prompt=Gtk.Dialog(title='Duplica scena',transient_for=self.scene_dialog or self.dialog or self.get_toplevel(),flags=Gtk.DialogFlags.MODAL|Gtk.DialogFlags.DESTROY_WITH_PARENT)
        prompt.get_style_context().add_class('compact-looper')
        style_action(prompt.add_button('Annulla',Gtk.ResponseType.CANCEL),'neutral');style_action(prompt.add_button('Duplica',Gtk.ResponseType.OK),'copy')
        field=Gtk.Entry();field.set_max_length(128);field.set_text(name+' copia');field.set_activates_default(True)
        field.get_accessible().set_name('Nome della nuova scena');prompt.set_default_response(Gtk.ResponseType.OK)
        box=prompt.get_content_area();box.set_border_width(12);box.set_spacing(8)
        box.pack_start(Gtk.Label(label='Nome della copia',xalign=0),False,False,0);box.pack_start(field,False,False,0)
        def response(_,result):
            if result!=Gtk.ResponseType.OK:prompt.destroy();return
            title=field.get_text().strip()
            if not title:self.notice('Inserisci il nome della copia');return
            prompt.destroy();self.notice('Duplicazione scena e tracce…')
            def done(new_id):
                complete(new_id,title);self.notice('Scena duplicata con tracce indipendenti')
            try:self.require_idle();self.submit(lambda:self.store.duplicate(ident,title),done)
            except (OSError,ValueError) as exc:self.notice(str(exc))
        prompt.connect('response',response);prompt.show_all();field.grab_focus();field.select_region(0,-1)

    def validate(self,index):
        if not 0<=index<len(self.rows):raise ValueError('Seleziona una scena')
        return self.validate_entry(self.rows[index])
    def validate_entry(self,entry):
        folder,data=self.store.validate(entry['scene'],self.config['instances'])
        return folder,data
    def apply_configuration(self,folder,data):
        # A scene is portable across rigs; foreign effect data never reaches this backend.
        if self.effects and data.get('effect_device',self.effects.device_id)==self.effects.device_id:
            self.backend_job(restore_effects,folder,data.get('effects'))
        # Older scenes also contain mixer mutes in their input controls.
        update_controls({'solo':data['inputs']['solo']})
        prefs=data.get('device',{})
        device_settings.save(**{key:prefs[key] for key in ('audio_source','direct_input') if key in prefs})

    def apply_files(self,folder,data):
        # Runtime host/network parameters stay owned by the installed kit.
        # Scenes restore only performance settings through their shared owners.
        self.engines.load(folder)
        self.apply_configuration(folder,data)
    def load(self,index,autoplay,automatic=False,entry=None,on_loaded=None):
        try:
            if self.active and not autoplay:raise ValueError('Ferma la scaletta prima di richiamare una scena')
            standalone=entry is not None
            entry=entry if standalone else self.rows[index] if 0<=index<len(self.rows) else None
            if entry is None:raise ValueError('Seleziona una scena')
            folder,data=self.validate_entry(entry)
            if not automatic:
                if self.drums.player.player is not None or self.drums.player.loading:raise ValueError('Ferma il Master prima di caricare una scena')
                self.engines.states(stopped=True)
            self.notice('Caricamento scena…')
            old=self.settings()
            recovery=self.store.root/uuid.uuid4().hex;recovery.mkdir()
            previous=self.current;generation=self.drums.start_generation
            def work():
                # Keep a full recovery copy until the next successful load.
                if automatic and previous>=0:
                    backup,backup_data=self.store.validate(self.rows[previous]['scene'],self.config['instances'])
                else:
                    self.capture(recovery,old);backup,backup_data=recovery,old
                    backup_data=json.loads((recovery/'scene.json').read_text())
                try:self.apply_files(folder,data)
                except Exception as exc:
                    try:self.apply_files(backup,backup_data)
                    except Exception as rollback:raise RuntimeError(f'{exc} · recupero non riuscito: {rollback} · copia: {backup}') from exc
                    raise RuntimeError(f'{exc} · scena precedente recuperata') from exc
                return data
            def complete(restored):
                self.drums.restore_scene(restored['drums'],entry['intro'] if autoplay else True)
                def ready():
                    self.set_busy(False);self.current=-1 if standalone else index;self.refresh(None if standalone else index);self.pipeline=None
                    self.loaded_scene=entry['scene'];self.refresh_catalogue(entry['scene']);self.name.set_text(entry['name'])
                    self.notice(f'{entry["name"]} · pronta')
                    if autoplay:
                        if generation!=self.drums.start_generation or self.drums.master_paused:
                            self.finish(False);self.notice('Scena caricata · scaletta interrotta dal comando manuale')
                        else:
                            self.prepare_program(index,generation)
                    if on_loaded:on_loaded()
                    if not any(recovery.iterdir()):recovery.rmdir()
                ready()
            self.submit(work,complete)
        except (OSError,ValueError,KeyError) as exc:
            self.finish(False);self.notice(str(exc))
    def prepare_program(self,index,generation):
        from synthetic_drums import render,_RENDER_LOCK,RATE,STARTUP_LEAD_FRAMES
        from scene_program import SceneProgram
        scenes=[]
        order=list(range(index,len(self.rows)))+(list(range(index)) if self.loop_enabled else [])
        for position in order:
            folder,data=self.validate(position);selection=self.drums.player.validate(data['drums'])
            if not self.rows[position]['intro']:selection['intro']=0
            scenes.append(dict(row=position,folder=folder,data=data,selection=selection,
                               repeats=self.rows[position]['repeats'],db=data['drums']['db'],
                               meter=self.drums.player.patterns[selection['pattern']]['meter'],
                               boundary_tolerance_seconds=2*self.config.get('buffer_size',256)/self.config.get('sample_rate',48000)))
        unique=len({self.rows[scene['row']]['scene'] for scene in scenes})
        estimated=unique*self.config['instances']*self.config.get('loop_seconds',300)*self.config.get('channels',2)*self.config.get('sample_rate',48000)*4
        limit=self.config.get('performance_preload_limit_bytes')
        if limit is None:
            try:
                available=next(int(line.split()[1])*1024 for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith('MemAvailable:'))
                limit=available//3
            except (OSError,StopIteration,ValueError):limit=0
        if limit and estimated>limit:raise ValueError('Scaletta oltre il limite di memoria per il precaricamento')
        self.notice('Preparazione di tutte le scene…')
        def work():
            slots={};rendered={};durations={}
            for scene in scenes:
                ident=self.rows[scene['row']]['scene']
                if ident not in slots:
                    slots[ident]=len(slots)+1;durations[ident]=self.engines.prepare(scene['folder'],slots[ident])
                scene['slot']=slots[ident];scene['loop_seconds']=durations[ident]
                key=tuple(sorted(scene['selection'].items()))
                if key not in rendered:
                    with _RENDER_LOCK:rendered[key]=render(scene['selection'])
                scene['audio']=rendered[key]
            return SceneProgram(scenes,lead=STARTUP_LEAD_FRAMES,loop=self.loop_enabled)
        def complete(program):
            if generation!=self.drums.start_generation or not self.active:
                self.finish(False);return
            self.program=program;self.presented=0
            def boundary(position,phase):
                if not self.active or self.closed:return
                if phase in ('end','intro'):self.engines.silence()
                else:
                    scene=program.scenes[position]
                    self.engines.activate(scene['slot'],scene['selection']['tempo'],scene['meter'])
            program.on_boundary=boundary
            program.on_finished=self.program_finished
            self.drums.player.pending_program=program
            self.play.set_label('A · Play');self.drums.master_transport('start')
            self.play_generation=self.drums.start_generation;self.set_busy(False)
        self.submit(work,complete)

    def program_finished(self):
        self.drums.master_transport('stop',fade=0)
        self.finish(False);self.notice('Scaletta terminata')

    def toggle_play(self,button):
        if button.get_active():
            if self.active:
                if self.drums.master_paused:self.drums.master_transport('pause')
                return
            if self.busy:return
            self.active=True
            self.load(max(0,self.selector.get_active()),True)
        elif self.active:
            self.play.set_active(True)
    def finish(self,stop):
        self.active=False;self.pipeline=None;self.play_generation=None
        if self.program:
            if stop or self.drums.player._stop_fade is not None:self.program.freeze(self.drums.player._elapsed_frames())
            self.program.stopped=True
        self.program=None;self.drums.player.pending_program=None
        if stop:self.drums.master_transport('stop')
        if self.play.get_active():self.play.set_active(False)
        self.play.set_label('A · Play')
        if not self.busy:self.set_busy(False)
    def tick(self):
        if self.closed:return False
        if self.future and self.future.done():
            future=self.future;self.future=None
            try:
                value=future.result();self.set_busy(False);self.on_complete(value)
            except Exception as exc:self.set_busy(False);self.finish(False);self.notice(str(exc))
        if not self.active or self.busy:return True
        if self.play_generation is not None and self.drums.start_generation!=self.play_generation:
            self.finish(False);return True
        player=self.drums.player
        if player.loading or self.drums.sync.preparing:return True
        if player.error or self.drums.sync.error:
            self.finish(True);self.notice(player.error or self.drums.sync.error);return True
        if player.player is None:
            self.finish(False);return True
        if self.pipeline is None:self.pipeline=player.player
        elif self.pipeline is not player.player:
            self.finish(True);self.notice('Scaletta fermata dopo un cambio manuale della posizione');return True
        if self.program:
            position,repeat,_,_=self.program.position(player._elapsed_frames())
            scene=self.program.scenes[position]
            if position!=self.presented:
                self.presented=position;self.current=scene['row'];self.loaded_scene=self.rows[self.current]['scene'];self.name.set_text(self.rows[self.current]['name'])
                self.drums.restore_scene(scene['data']['drums'],self.rows[self.current]['intro'])
                if self.config_future and not self.config_future.done():
                    self.finish(True);self.notice('Cambio configurazione precedente ancora in corso');return True
                self.config_future=self.executor.submit(self.apply_configuration,scene['folder'],scene['data'])
                self.refresh(self.current)
            if self.config_future and self.config_future.done():
                future=self.config_future;self.config_future=None
                try:future.result()
                except Exception as exc:self.finish(True);self.notice(str(exc));return True
            self.progress_text.set_text(f'{self.list_name or "Scaletta"} · {self.current+1}/{len(self.rows)} · {repeat}/{self.rows[self.current]["repeats"]}')
        return True
    def close(self):
        self.closed=True;self.active=False;self.drums.on_settings_changed=None;GLib.source_remove(self.timer)
        GLib.source_remove(self.socket_watch);self.socket.close();self.socket_path.unlink(missing_ok=True)
        if self.dialog:self.dialog.destroy()
        if self.scene_dialog:self.scene_dialog.response(Gtk.ResponseType.CLOSE)
        self.executor.shutdown(wait=True,cancel_futures=True)

    def open_dialog(self):
        if self.busy or self.active:self.notice('Ferma la scaletta prima di modificarla');return
        if self.dialog:self.dialog.present();return
        dialog=Gtk.Dialog(title='Scalette',transient_for=self.get_toplevel(),flags=Gtk.DialogFlags.DESTROY_WITH_PARENT)
        self.dialog=dialog;dialog.set_modal(True);dialog.set_default_size(min(660,max(320,self.get_toplevel().get_size().width-24)),430);style_action(dialog.add_button('Chiudi',Gtk.ResponseType.CLOSE),'neutral')
        outer=dialog.get_content_area();outer.set_spacing(10);outer.set_border_width(12);outer.get_style_context().add_class('compact-looper')
        from compact_fields import CompactFields,compact_selector
        heading=CompactFields(spacing=8,row_spacing=8)
        lists=compact_selector('Scalette salvate',18)
        for ident,title in self.store.lists():lists.append(ident,title)
        if self.list_id:lists.set_active_id(self.list_id)
        elif self.store.lists():lists.set_active(0)
        heading.add(lists)
        name=Gtk.Entry();name.set_max_length(128);name.set_text(self.list_name);name.set_placeholder_text('Nome scaletta');name.set_width_chars(20);name.get_accessible().set_name('Nome scaletta');heading.add(name)
        save=action_button('Salva scaletta','save');heading.add(save);outer.pack_start(heading,False,False,0)
        model=Gtk.ListStore(str,str,bool,int)
        for row in self.rows:model.append([row['scene'],row['name'],row['intro'],row['repeats']])
        view=Gtk.TreeView(model=model);view.set_reorderable(True);view.get_accessible().set_name('Sequenza scene: trascina per riordinare')
        renderer=Gtk.CellRendererText();renderer.set_property('ellipsize',Pango.EllipsizeMode.END);renderer.set_property('max-width-chars',24);column=Gtk.TreeViewColumn('Scena',renderer,text=1);column.set_expand(True);view.append_column(column)
        intro=Gtk.CellRendererToggle();intro.connect('toggled',lambda _,path:model.set_value(model.get_iter(path),2,not model[path][2]));view.append_column(Gtk.TreeViewColumn('Intro',intro,active=2))
        repeats=Gtk.CellRendererSpin();repeats.set_property('editable',True);repeats.set_property('adjustment',Gtk.Adjustment(value=1,lower=1,upper=999,step_increment=1));repeats.set_property('digits',0)
        def edit(_,path,text):
            try:value=int(text)
            except ValueError:return
            if 1<=value<=999:model.set_value(model.get_iter(path),3,value)
        repeats.connect('edited',edit);view.append_column(Gtk.TreeViewColumn('Ripetizioni',repeats,text=3))
        scroll=Gtk.ScrolledWindow();scroll.set_policy(Gtk.PolicyType.AUTOMATIC,Gtk.PolicyType.AUTOMATIC);scroll.add(view);outer.pack_start(scroll,True,True,0)
        actions=CompactFields(spacing=8,row_spacing=8)
        library=compact_selector('Scene salvate da aggiungere',18)
        for row in self.store.entries():library.append(row['scene'],row['name'])
        library.set_active(0);actions.add(library)
        add=action_button('Aggiungi','add');actions.add(add)
        def append(_):
            ident=library.get_active_id()
            row=next((r for r in self.store.entries() if r['scene']==ident),None)
            if row:model.append([row['scene'],row['name'],row['intro'],row['repeats']])
        add.connect('clicked',append)
        duplicate=action_button('Duplica scena','copy');actions.add(duplicate)
        def duplicate_selected(_):
            _,selected=view.get_selection().get_selected()
            if selected is None:self.notice('Seleziona la scena da duplicare');return
            row=list(model[selected]);position=model.get_path(selected).get_indices()[0]+1
            def done(ident,title):
                model.insert(position,[ident,title,row[2],row[3]]);library.append(ident,title)
            self.duplicate_scene(row[0],row[1],done)
        duplicate.connect('clicked',duplicate_selected)
        remove=action_button('Rimuovi voce','delete');actions.add(remove)
        def delete(_):
            _,selected=view.get_selection().get_selected()
            if selected is not None:model.remove(selected)
        remove.connect('clicked',delete)
        # Keyboard/touch alternative uses the same model order as drag-and-drop.
        for label,delta in (('↑',-1),('↓',1)):
            button=action_button(label,'neutral');button.set_tooltip_text('Sposta la scena selezionata');actions.add(button)
            def move(_,step=delta):
                _,selected=view.get_selection().get_selected()
                if selected is None:return
                target=model.get_path(selected).get_indices()[0]+step
                if 0<=target<len(model):model.swap(selected,model.get_iter(target))
            button.connect('clicked',move)
        outer.pack_start(actions,False,False,0)
        from compact_fields import InfoButton
        actions.add(InfoButton('Trascina le scene per riordinarle, poi Salva scaletta. Una ripetizione comprende il ciclo intero della scena: copre il loop più lungo e termina alla fine della frase di batteria. Intro disattivata salta il count-in. Ogni voce conserva il proprio BPM; Loop On ripete la sequenza; Loop Off termina dopo l’ultima scena. Le scene vengono preparate prima della partenza; i passaggi seguono il clock audio. Duplica scena crea una copia indipendente delle tracce e della configurazione.','Informazioni sulla scaletta'))
        def draft():return [dict(scene=r[0],name=r[1],intro=r[2],repeats=r[3]) for r in model]
        def persist(_):
            try:
                rows=draft();ident=self.store.save_list(name.get_text(),rows,loop=self.loop_enabled)
                self.rows=rows;self.list_name=name.get_text().strip();self.list_id=ident;self.current=-1;self.refresh(0)
                write_json(self.store.root/'last-setlist.json',dict(id=ident))
                lists.remove_all()
                for key,title in self.store.lists():lists.append(key,title)
                lists.set_active_id(ident);self.notice('Scaletta salvata')
            except (OSError,ValueError) as exc:self.notice(str(exc))
        save.connect('clicked',persist)
        load_button=action_button('Richiama','load');heading.add(load_button)
        def recall(_):
            data=self.recall_list(lists.get_active_id())
            if data is None:return
            model.clear()
            for row in data['entries']:model.append([row['scene'],row['name'],row['intro'],row['repeats']])
            name.set_text(data['name'])
        load_button.connect('clicked',recall)
        delete_list=action_button('Elimina scaletta','delete');heading.add(delete_list)
        def remove_list(_):
            ident=lists.get_active_id();deleted_name=dict(self.store.lists()).get(ident,'');was_active=self.list_id==ident
            def done():
                lists.remove_all()
                for key,title in self.store.lists():lists.append(key,title)
                if name.get_text().strip()==deleted_name or was_active:name.set_text('');model.clear()
            self.delete_list(ident,done)
        delete_list.connect('clicked',remove_list)
        def close(*_):
            self.rows=draft();self.list_name=name.get_text().strip();self.current=-1;self.refresh(0)
            self.dialog=None;dialog.destroy()
        dialog.connect('response',close);dialog.connect('delete-event',lambda *_:(close(),True)[1])
        dialog.show_all()
