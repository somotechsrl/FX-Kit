"""GTK view for the performance library."""
from gi.repository import Gtk
from compact_fields import CompactFields
from section_style import action_button
from scene_engine import SceneEngine


class ScenePanel(Gtk.Box, SceneEngine):
    def __init__(self,root,config,runtime,drums,effects=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=6)
        self.set_halign(Gtk.Align.START)
        SceneEngine.__init__(self,root,config,runtime,drums,effects)
        self.selector=Gtk.ComboBoxText.new_with_entry();self.selector.set_halign(Gtk.Align.START)
        self.name=self.selector.get_child();self.name.set_width_chars(18);self.name.set_max_length(128)
        self.name.set_placeholder_text('Nome del loop');self.name.get_accessible().set_name('Nome del loop salvato o nuovo nome')
        self.name.connect('activate',lambda _:self.save())
        self.pack_start(self.selector,False,False,0)
        actions=CompactFields(spacing=6,row_spacing=4)
        for label,role,callback in (('Nuovo','add',self.new),('Carica','load',self.load),('Salva','save',self.save),('Elimina','delete',self.delete),('Importa','load',self.import_file),('Esporta','save',self.export_file)):
            button=action_button(label,role);button.connect('clicked',lambda _,fn=callback:fn());actions.add(button)
        self.pack_start(actions,False,False,0)
        self.refresh()

    def import_file(self):self.archive_dialog(False)

    def export_file(self):self.archive_dialog(True)

    def archive_dialog(self, exporting):
        try:
            self.require_idle()
            name=self.name.get_text().strip()
            if exporting and not self.store.find_name(name):raise ValueError('Seleziona un loop salvato')
            dialog=Gtk.FileChooserNative.new('Esporta loop' if exporting else 'Importa loop',self.get_toplevel(),
                Gtk.FileChooserAction.SAVE if exporting else Gtk.FileChooserAction.OPEN,
                'Esporta' if exporting else 'Importa','Annulla')
            file_filter=Gtk.FileFilter();file_filter.set_name('FX-Kit Master Loop (*.fxloop)')
            file_filter.add_pattern('*.fxloop');dialog.add_filter(file_filter)
            if exporting:
                from scene_archive import archive_filename
                dialog.set_current_name(archive_filename(name));dialog.set_do_overwrite_confirmation(True)
            def response(_,choice):
                path=dialog.get_filename();dialog.destroy()
                if choice!=Gtk.ResponseType.ACCEPT:return
                try:
                    if exporting:self.export_archive(name,path)
                    else:self.import_archive(path)
                except (OSError,ValueError) as exc:self.notice(str(exc))
            dialog.connect('response',response);dialog.show()
        except (OSError,ValueError) as exc:self.notice(str(exc))

    def refresh(self,selected=None):
        self.selector.remove_all()
        for row in self.store.entries():self.selector.append(row['scene'],row['name'])
        if selected:self.selector.set_active_id(selected)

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

    def new(self):
        try:
            SceneEngine.new(self)
            self.selector.set_active(-1);self.name.set_text('');self.name.grab_focus()
        except ValueError as exc:self.notice(str(exc))

    def save(self):
        try:SceneEngine.save(self,self.name.get_text())
        except (OSError,ValueError) as exc:self.notice(str(exc))

    def load(self):
        try:SceneEngine.load(self,self.name.get_text())
        except (OSError,ValueError,KeyError) as exc:self.notice(str(exc))

    def busy_changed(self):
        self.set_sensitive(not self.busy)

    def changed(self, selected):
        self.refresh(selected)
        if selected is None:self.name.set_text('')
