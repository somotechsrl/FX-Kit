"""Dedicated native drum controls, below the application header."""
from gi.repository import Gtk, Pango
from section_style import apply_section_style
from drum_engine import DrumEngine
from status_message import StatusMessage
from drum_patterns import FILL_INTERVALS
from stop_fade import MAX_SECONDS
from audio_format import MAX_GAIN_DB
from context_controls import ContextButton,set_action_context
from looper_panel import LooperCycle


class DrumsBar(Gtk.Box, DrumEngine):
    def __init__(self,runtime=None,responsive=False,external_status=False):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.set_margin_start(2);self.set_margin_end(2)
        self.set_margin_top(0);self.set_margin_bottom(0)
        self.get_style_context().add_class('sonic-drums')
        apply_section_style()
        DrumEngine.__init__(self, StatusMessage(), runtime)
        self.restoring = True
        self.controls = {}
        self.fields=[];self.responsive=responsive;self.narrow=None;self.external_status=external_status
        self.grid = Gtk.Grid(column_spacing=8,row_spacing=2)
        self.grid.set_margin_start(4);self.grid.set_margin_end(4)
        self.grid.set_margin_top(2);self.grid.set_margin_bottom(2)
        scroll=Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC,Gtk.PolicyType.NEVER)
        scroll.set_propagate_natural_height(True)
        scroll.add(self.grid)
        self.pack_start(scroll,False,False,0)
        self.control_heights=Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)

        def field(label,widget,column,row=0,span=1,expand=False):
            caption=Gtk.Label(label=label,xalign=0)
            caption.get_style_context().add_class('sonic-field-label')
            self.grid.attach(caption,column,row,span,1)
            self.fields.append((caption,widget,column,row,span))
            widget.set_valign(Gtk.Align.CENTER)
            widget.set_hexpand(expand)
            if not isinstance(widget,Gtk.ScrolledWindow):self.control_heights.add_widget(widget)
            self.grid.attach(widget,column,row+1,span,1)

        def combo(key,entries,label,width,column,row=0,span=1):
            control=Gtk.ComboBoxText()
            for value,text in entries:control.append(str(value),text)
            renderer=control.get_cells()[0]
            renderer.set_property('ellipsize',Pango.EllipsizeMode.END)
            renderer.set_property('max-width-chars',width)
            if key=='pattern' and not responsive:
                renderer.set_property('ellipsize',Pango.EllipsizeMode.NONE)
                renderer.set_property('max-width-chars',-1)
                control.set_popup_fixed_width(False)
            control.set_active_id(str(self.player.selection[key]))
            control.set_tooltip_text(control.get_active_text())
            control.connect('changed',lambda widget:widget.set_tooltip_text(widget.get_active_text()))
            control.connect('changed',self.changed)
            self.controls[key]=control
            field(label,control,column,row,span)

        combo('kit',[(key,item['label']) for key,item in self.player.kits.items()],'Kit',18,0)
        self.genre=Gtk.ComboBoxText()
        genres={item['genre']:item['genreLabel'] for item in self.player.patterns.values()}
        for key,label in genres.items():self.genre.append(key,label)
        genre_renderer=self.genre.get_cells()[0]
        genre_renderer.set_property('ellipsize',Pango.EllipsizeMode.END)
        genre_renderer.set_property('max-width-chars',16)
        self.genre.set_active_id(self.player.patterns[self.player.selection['pattern']]['genre'])
        self.genre.connect('changed',self.change_genre)
        field('Genere',self.genre,1,span=2)
        combo('pattern',[(key,self.groove_title(item)) for key,item in self.player.patterns.items()
                         if item['genre']==self.genre.get_active_id()],'Groove',28,3,span=3)
        field('Stato',self.status,6,span=2)
        gap=Gtk.Box();gap.set_size_request(-1,2);self.layout_gap=gap
        self.grid.attach(gap,0,2,8,1)

        transport=Gtk.Box(spacing=6)
        self.play_button=ContextButton(label='A · Start')
        self.play_button.set_tooltip_text('Chocolate A · avvia o riprende soltanto la batteria')
        self.play_button.connect('clicked',lambda _:self.drums_transport('start'))
        transport.pack_start(self.play_button,True,True,0)
        self.drum_buttons={'start':self.play_button}
        for action,label in (('stop','B · Stop'),('pause','C · Pause')):
            button=ContextButton(label=label)
            button.connect('clicked',lambda _,a=action:self.drums_transport(a))
            transport.pack_start(button,True,True,0);self.drum_buttons[action]=button
        for action,button in self.drum_buttons.items():button.get_style_context().add_class({'start':'transport-play','pause':'transport-pause','stop':'transport-stop'}[action])
        self.transport=transport
        transport.set_homogeneous(True)
        field('Riproduzione',transport,0,3)
        for column,key,label,low,high in ((1,'tempo','BPM',30,240),(2,'bars','Battute',1,32)):
            spin=Gtk.SpinButton.new_with_range(low,high,1)
            spin.set_value(self.player.selection[key]);spin.set_numeric(True);spin.set_width_chars(len(str(high)))
            spin.connect('value-changed',self.changed)
            self.controls[key]=spin
            field(label,spin,column,3)
        combo('fills',[(value,f'{value} batt.' if value else 'Off') for value in FILL_INTERVALS],'Fill',8,3,3)
        combo('intro',[(0,'Off'),(1,'1 batt.'),(2,'2 batt.')],'Intro',7,4,3)
        self.quantize=Gtk.ToggleButton(label='On' if self.player.quantized else 'Off')
        self.quantize.get_style_context().add_class('standard-toggle')
        self.quantize.set_active(self.player.quantized)
        self.quantize.set_tooltip_text('Imposta SooperLooper sul clock della batteria: Record e chiusura del loop a battuta. Off ripristina i comandi liberi.')
        self.quantize.connect('toggled',self.toggle_quantize)
        field('Sync',self.quantize,5,3)
        self.fade_duration=Gtk.SpinButton.new_with_range(0,MAX_SECONDS,.1)
        self.fade_duration.set_digits(1);self.fade_duration.set_numeric(True);self.fade_duration.set_width_chars(4)
        self.fade_duration.set_value(self.player.stop_fade_seconds)
        self.fade_duration.set_tooltip_text('Sfumatura Stop e Clear del pedale: batteria e looper. 0 = stop immediato.')
        self.fade_duration.connect('value-changed',self.change_fade)
        field('Fade (s)',self.fade_duration,6,3)
        self.volume=Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL,-40,MAX_GAIN_DB,1)
        self.volume.set_draw_value(False);self.volume.set_size_request(130,-1)
        self.volume.set_value(self.player.db)
        self.volume.set_tooltip_text('Volume batteria (dB)')
        self.volume.connect('value-changed',self.change_volume)
        field('Volume (dB)',self.volume,7,3)
        caption,volume,*_=self.fields[11]
        self.grid.remove(caption);self.grid.remove(volume)
        self.volume_header=Gtk.Box(spacing=6)
        caption.set_valign(Gtk.Align.CENTER)
        self.volume_header.pack_start(caption,False,False,0)
        self.volume_header.pack_start(volume,False,False,0)
        self.volume_header.set_halign(Gtk.Align.END)
        self.pack_start(self.volume_header,False,False,0)
        self.reorder_child(self.volume_header,0)
        self.cycle=LooperCycle()
        self.cycle.set_valign(Gtk.Align.CENTER)
        self.cycle.get_accessible().set_name('Posizione nel ciclo della batteria')
        self.cycle.set_tooltip_text('Posizione nella frase della batteria')
        self.restoring=False
        if responsive:self.build_responsive_fields(scroll)
        elif self.external_status:
            for widget in self.fields[3][:2]:self.grid.remove(widget)
        self.refresh_sync()

    def build_responsive_fields(self,scroll):
        """Two aligned control rows, with progress and transport at the bottom."""
        from compact_fields import GroupedFields,PanelAside,dock_controls
        self.remove(scroll)
        layout=GroupedFields(((0,1,2),(3,4,5,6,7)),((0,1),(2,),(3,4,5),(6,7)),spacing=8,row_spacing=6)
        layout.set_halign(Gtk.Align.FILL)
        self.field_boxes=[];self.field_flows=[layout]
        captions=Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)
        for index in (0,1,2,5,6,8,7,9):
            caption,control,*_=self.fields[index]
            self.grid.remove(caption);self.grid.remove(control)
            field=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=2)
            field.set_halign(Gtk.Align.START);caption.set_halign(Gtk.Align.START)
            captions.add_widget(caption);field.pack_start(caption,False,False,0)
            field.pack_start(control,False,False,0);layout.add(field);self.field_boxes.append(field)
        caption,transport,*_=self.fields[4];self.grid.remove(caption);self.grid.remove(transport)
        caption,fade,*_=self.fields[10];self.grid.remove(caption);self.grid.remove(fade)
        fade_field=Gtk.Box(spacing=4);caption.set_valign(Gtk.Align.CENTER)
        fade_field.pack_start(caption,False,False,0);fade_field.pack_start(fade,False,False,0)
        commands=Gtk.Box(spacing=8);commands.set_halign(Gtk.Align.END);commands.set_valign(Gtk.Align.CENTER)
        commands.pack_start(fade_field,False,False,0);commands.pack_start(transport,False,False,0)
        self.cycle.set_halign(Gtk.Align.END)
        self.footer=commands
        caption,status,*_=self.fields[3];self.grid.remove(caption);self.grid.remove(status)
        self.grid=layout
        self.progress_body=PanelAside(layout,self.cycle,aside_width=40,min_main_width=0,spacing=12)
        self.pack_start(self.progress_body,True,True,0)
        if not self.external_status:self.pack_start(status,False,False,0)
        dock_controls(self,self.footer)

    def restore_scene(self,settings,intro=True):
        selection=self.player.validate(settings)
        if not intro:selection['intro']=0
        self.restoring=True
        try:
            self.genre.set_active_id(self.player.patterns[selection['pattern']]['genre'])
            control=self.controls['pattern'];control.remove_all()
            for key,item in self.player.patterns.items():
                if item['genre']==self.genre.get_active_id():control.append(key,self.groove_title(item))
            for key,widget in self.controls.items():
                if isinstance(widget,Gtk.SpinButton):widget.set_value(selection[key])
                else:widget.set_active_id(str(selection[key]))
            self.player.selection=selection
            self.quantize.set_active(settings['quantized'])
            self.player.quantized=settings['quantized']
            self.player.db=float(settings['db']);self.player.stop_fade_seconds=float(settings['stop_fade_seconds'])
            self.fade_duration.set_value(settings['stop_fade_seconds'])
            self.volume.set_value(settings['db'])
        finally:self.restoring=False
        self.player.save();self.refresh_sync()

    def set_context_active(self,active):
        set_action_context(self.drum_buttons.values(),active)

    def change_volume(self,slider):
        if self.restoring:return
        self.player.set_db(slider.get_value());self.settings_changed()

    def change_fade(self, control):
        if self.restoring:return
        self.player.stop_fade_seconds=control.get_value()
        self.player.save();self.settings_changed()

    def toggle_quantize(self, button):
        if self.restoring:return
        self.player.quantized=button.get_active()
        button.set_label('On' if self.player.quantized else 'Off')
        self.player.save();self.settings_changed()
        self.refresh_sync()

    def change_genre(self, *_):
        if self.restoring:return
        self.restoring = True
        control = self.controls['pattern']
        control.remove_all()
        for key,item in self.player.patterns.items():
            if item['genre']==self.genre.get_active_id():control.append(key,self.groove_title(item))
        control.set_active(0)
        self.restoring = False
        self.changed(control)

    @staticmethod
    def groove_title(item):
        return item['title'].removeprefix(item['genreLabel']+' · ')

    def changed(self, control):
        if self.restoring:return
        draft = {key:widget.get_value_as_int() if isinstance(widget,Gtk.SpinButton)
                 else widget.get_active_id() for key,widget in self.controls.items()}
        if control is self.controls['pattern']:
            self.restoring = True
            self.controls['tempo'].set_value(self.player.patterns[draft['pattern']]['tempo'])
            draft['tempo'] = self.controls['tempo'].get_value_as_int()
            self.restoring = False
        self.player.selection = self.player.validate(draft)
        self.player.save();self.settings_changed()
        self.refresh_sync()
        self.status.notify('Impostazioni batteria salvate · premi A Start')

    def set_sync_sensitive(self, active):
        self.quantize.set_sensitive(active)

    def set_play_sensitive(self, active):
        self.play_button.set_sensitive(active)

    def update_cycle(self, cycle):
        routings = getattr(self.status, 'routings', None)
        if routings is not None:
            routings.map.update_cycles(getattr(self, 'progress_loops', ()), cycle)
        self.cycle.update(*cycle)

    def set_status_hint(self, text):
        self.status.set_tooltip_text(text)
