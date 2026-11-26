"""Drag model persistence and automatic BPM/intro/repeat transitions in real GTK."""
import copy,json,os,sys,tempfile,time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE/'runtime'))
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk,GLib

with tempfile.TemporaryDirectory(prefix='fx-setlist-gui-') as directory:
    root=Path(directory);(root/'config').mkdir();(root/'config/kit.json').write_text((BASE/'apps/tlzoom-kit/config/kit.json').read_text())
    os.environ.update(FX_KIT_APP='tlzoom-kit',FX_KIT_ROOT=str(root),XDG_RUNTIME_DIR=str(root/'run'),XDG_CONFIG_HOME=str(root/'settings'))
    from drums_bar import DrumsBar
    from setlist_panel import SetlistPanel
    from performance_scenes import write_json
    from status_message import StatusMessage
    drums=DrumsBar(responsive=True);drums.refresh_sync=lambda:None
    panel=SetlistPanel(root,dict(instances=1),root/'run',drums,SimpleNamespace(state={}))
    panel.get_style_context().add_class('compact-looper')
    window=Gtk.Window();layout=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8);layout.pack_start(panel.scene_controls,False,False,0);layout.pack_start(panel,True,True,0);window.add(layout);window.show_all()
    def pump(seconds=.1):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            while Gtk.events_pending():Gtk.main_iteration_do(False)
            time.sleep(.005)
    def wait(fn):
        deadline=time.monotonic()+5
        while not fn():
            assert time.monotonic()<deadline,drums.status.get_text()
            pump(.02)
    def capture(folder,tempo,intro):
        (folder/'loop-1.slsess').write_text('<SLSession><Loopers><Looper/></Loopers></SLSession>')
        data=panel.settings();data['drums'].update(tempo=tempo,intro=intro);write_json(folder/'scene.json',data)
    a=panel.store.create('Strofa',lambda folder:capture(folder,104,1))
    b=panel.store.create('Ritornello',lambda folder:capture(folder,120,2))
    # Legacy mixer data must neither block recall nor change current mutes.
    from tonelib_inputs import update_controls,load_controls
    legacy_path=panel.store.folder(b)/'scene.json'
    legacy=json.loads(legacy_path.read_text())
    legacy['mixer']=[dict(name='Unavailable Ardour track',gain=-12.,mute=True)]
    legacy['inputs']['muted_tracks']=['Old mute']
    legacy['effect_device']='another-device'
    legacy['effects']={'kind':'parameters','patch':999,'effects':[]}
    legacy['device']={'device':'another-device'}
    write_json(legacy_path,legacy)
    panel.effects=SimpleNamespace(device_id='current-device',pending_device=None,set_sensitive=lambda value:None)
    panel.backend_job=lambda fn,*args:None
    import device_settings
    device_settings.save(device='current-device')
    update_controls({'muted_tracks':['Current mute']})
    panel.mixer.state={'active':True,'tracks':[dict(name='Unrelated track',gain=None,mute=False)]}
    assert 'mixer' not in panel.settings()
    assert 'muted_tracks' not in panel.settings()['inputs']
    panel.rows=copy.deepcopy(panel.store.entries());panel.rows[0]['repeats']=2;panel.rows[1]['intro']=False;panel.refresh()
    panel.engines.states=lambda stopped=False:[]
    panel.engines.save=lambda folder:(folder/'loop-1.slsess').write_text('<SLSession><Loopers><Looper/></Loopers></SLSession>')
    panel.engines.load=lambda folder:None
    prepared=[];activations=[]
    panel.engines.prepare=lambda folder,slot:(prepared.append(slot) or [0.])
    panel.engines.activate=lambda slot,tempo,meter:activations.append((slot,tempo))
    panel.engines.silence=lambda:None
    def descendants(widget):
        yield widget
        if isinstance(widget,Gtk.Container):
            for child in widget.get_children():yield from descendants(child)
    try:
        panel.open_dialog();pump()
        view=next(item for item in descendants(panel.dialog) if isinstance(item,Gtk.TreeView));model=view.get_model()
        assert view.get_reorderable()
        model.reorder([1,0])  # same GtkListStore reorder signal used by dragging
        entries=[item for item in descendants(panel.dialog) if isinstance(item,Gtk.Entry)]
        name=next(item for item in entries if item.get_accessible().get_name()=='Nome scaletta');name.set_text('Concerto')
        save=next(item for item in descendants(panel.dialog) if isinstance(item,Gtk.Button) and item.get_label()=='Salva scaletta');save.clicked();pump()
        ident=panel.store.lists()[0][0]
        assert [row['scene'] for row in panel.store.load_list(ident)['entries']]==[b,a]
        assert panel.store.load_list(ident)['entries'][0]['intro'] is False
        model.reorder([1,0]);save.clicked();pump()
        panel.dialog.response(Gtk.ResponseType.CLOSE);pump()
        assert panel.rows[0]['scene']==a
        panel.open_scene_dialog();pump()
        for width in (800,390):
            window.resize(width,400);wait(lambda:panel.get_allocated_width()<=width);pump()
            assert panel.get_allocated_width()<=width,(width,panel.get_allocated_width())
            assert panel.name.get_allocated_height()==next(item for item in descendants(panel.scene_dialog) if isinstance(item,Gtk.Button) and item.get_label()=='Salva scena').get_allocated_height()
        panel.scene_dialog.response(Gtk.ResponseType.CLOSE);pump()
        panel.loop_button.set_active(True);assert panel.loop_enabled and panel.store.load_list(ident)['loop']
        panel.loop_button.set_active(False);assert not panel.store.load_list(ident)['loop']
        original_rows=copy.deepcopy(panel.rows)
        panel.scene_selector.set_active_id(b);panel.recall_scene();wait(lambda:not panel.busy)
        assert panel.rows==original_rows,'Catalogue recall must preserve set list order'
        assert drums.player.selection['tempo']==120
        assert device_settings.load()['device']=='current-device'
        assert load_controls()['muted_tracks']==['Current mute']
        original_b=json.loads((panel.store.folder(b)/'scene.json').read_text())
        panel.edit_scene();pump();assert panel.scene_dialog is not None
        drums.genre.set_active_id('reggae');drums.controls['tempo'].set_value(134)
        drums.fade_duration.set_value(2.3);drums.volume.set_value(-12)
        next(button for button in descendants(panel.scene_controls) if isinstance(button,Gtk.Button) and button.get_label()=='Salva').clicked();wait(lambda:not panel.busy)
        assert panel.loaded_scene==b and panel.rows==original_rows
        updated=panel.store.validate(b,1)[1]['drums']
        saved_scene=panel.store.validate(b,1)[1]
        assert 'mixer' not in saved_scene and 'muted_tracks' not in saved_scene['inputs']
        assert updated['tempo']==134 and updated['pattern'].startswith('reggae'),updated
        assert updated['stop_fade_seconds']==2.3 and updated['db']==-12
        assert panel.store.validate(a,1)[1]['drums']['tempo']==104
        assert len(panel.store.entries())==2,'Saving a loaded scene must update it without creating duplicates'
        write_json(panel.store.folder(b)/'scene.json',original_b)
        panel.recall_scene();wait(lambda:not panel.busy)
        played=[];frames=[0]
        def transport(action,fade=None):
            if action=='start':
                played.append(copy.deepcopy(drums.player.selection));frames[0]=0
                drums.player.program=drums.player.pending_program;drums.player.pending_program=None
                drums.player.player=object();drums.player.pcm=drums.player.program.scenes[0]['pcm'];drums.player._intro_frames=drums.player.program.scenes[0]['intro_frames']
                drums.player._elapsed_frames=lambda:frames[0]
            else:drums.player.player=None;drums.player.program=None
        drums.master_transport=transport
        panel.play.set_active(True);wait(lambda:len(played)==1)
        assert played[0]['tempo']==104 and played[0]['intro']==1,played
        program=panel.program;pipeline=drums.player.player
        assert prepared==[1,2],prepared
        program.dispatch(program.scenes[0]['intro_ticks']);assert activations==[(1,104)],activations
        frames[0]=program.starts[1]-1;pump(.1);assert panel.current==0
        frames[0]=program.starts[1];program.dispatch(program.tick_starts[1]);wait(lambda:panel.current==1)
        assert drums.player.selection['tempo']==120
        assert device_settings.load()['device']=='current-device' and drums.player.selection['intro']==0
        assert drums.player.player is pipeline and len(played)==1,'Scene change must keep the same audio pipeline'
        assert activations[-1]==(2,120),activations
        pump(.1);assert panel.current==1  # frozen audio time consumes no repetitions
        panel.program_finished();assert not panel.active and drums.player.player is None
        panel.play.set_active(True);wait(lambda:len(played)==2)
        drums.start_generation+=1;drums.master_transport('stop');pump(.1)
        assert not panel.active and len(played)==2
        original_load=panel.engines.load
        panel.engines.load=lambda folder:(time.sleep(.15),original_load(folder))
        panel.play.set_active(True);assert panel.busy
        drums.start_generation+=1;drums.master_transport('stop')
        wait(lambda:not panel.busy);pump(.1)
        assert not panel.active and len(played)==2,'Manual Stop must cancel deferred autoplay'
        panel.engines.load=original_load
        panel.selector.set_active(1);panel.loop_button.set_active(True)
        panel.play.set_active(True);wait(lambda:len(played)==3)
        program=panel.program;assert program.loop and [s['row'] for s in program.scenes]==[1,0]
        frames[0]=program.total_frames;program.dispatch(program.total_ticks);pump(.1)
        assert panel.active and drums.player.player is panel.pipeline and program.chunk(program.total_frames) is not None
        panel.finish(True);panel.loop_button.set_active(False)
        panel.rows=[];panel.refresh();panel.list_selector.set_active_id(ident);panel.recall_list()
        assert len(panel.rows)==2
        panel.scene_selector.set_active_id(b);panel.delete_catalogue_scene();pump()
        confirm=next(w for w in Gtk.Window.list_toplevels() if w.get_title()=='Elimina scena')
        confirm.response(Gtk.ResponseType.CANCEL);pump();assert panel.store.folder(b).exists()
        panel.delete_catalogue_scene();pump()
        confirm=next(w for w in Gtk.Window.list_toplevels() if w.get_title()=='Elimina scena')
        confirm.response(Gtk.ResponseType.OK);wait(lambda:not panel.busy)
        assert not panel.store.folder(b).exists()
        assert [r['scene'] for r in panel.store.load_list(ident)['entries']]==[a]
        panel.list_selector.set_active_id(ident);panel.delete_selected_list();pump()
        confirm=next(w for w in Gtk.Window.list_toplevels() if w.get_title()=='Elimina scaletta')
        confirm.response(Gtk.ResponseType.OK);wait(lambda:not panel.busy)
        assert not panel.store.lists() and panel.store.folder(a).exists()
        print('GTK: saved drag order, named recall, responsive controls, 104→120 BPM, intro override, repeats and final stop OK')
    finally:
        panel.close();drums.close();window.destroy()
