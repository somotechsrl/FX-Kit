"""Shared compact effect controller: centered chain and a drum-style selector."""
import json
import gi
gi.require_version("PangoCairo","1.0")
from gi.repository import Gtk,Pango,PangoCairo
from compact_fields import CompactFields,CenteredFields,PanelAside,dock_controls
from context_controls import ContextButton,set_action_context
from effect_panel import EffectPanel
import time
from app_resources import application_id
from button_size import compact_button


class EffectChain(CenteredFields):
    def do_draw(self,context):
        width=self.get_allocated_width()
        rows={y:h for child,x,y,w,h in self.placements(width)[0]}
        context.set_source_rgb(.55,.61,.58);context.set_line_width(2)
        for y,height in rows.items():
            middle=y+height*.38;context.move_to(8,middle);context.line_to(max(8,width-8),middle);context.stroke()
            for x in (8,width-8):context.arc(x,middle,3,0,6.2832);context.fill()
        return Gtk.Container.do_draw(self,context)


PEDAL_WIDTH=84
PEDAL_HEIGHT=56


class PedalFace(Gtk.DrawingArea):
    def __init__(self,name):
        super().__init__();self.name=name
        _,text_height=self.name_layout(PEDAL_WIDTH).get_pixel_size()
        self.set_size_request(PEDAL_WIDTH,max(PEDAL_HEIGHT,16+text_height))
        self.connect('draw',self.paint)
    def name_layout(self,width):
        layout=self.create_pango_layout(self.name)
        layout.set_font_description(Pango.FontDescription('Sans Bold 8'))
        layout.set_width(max(1,width-24)*Pango.SCALE)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_alignment(Pango.Alignment.CENTER)
        return layout
    def paint(self,widget,context):
        width=self.get_allocated_width();height=self.get_allocated_height()
        context.set_source_rgb(.1,.12,.12);context.rectangle(5,4,width-10,height-7);context.fill()
        context.set_source_rgb(.77,.74,.43);context.rectangle(8,5,width-16,height-11);context.fill()
        context.set_source_rgb(.15,.17,.12)
        layout=self.name_layout(width)
        _,text_height=layout.get_pixel_size()
        context.move_to(12,(height-text_height)/2);PangoCairo.show_layout(context,layout)
        return False


class EffectEditor(EffectPanel):
    def __init__(self,*args,**kwargs):
        self.parameter_popup=None;self.native_host=None;self.rendering=False;self.chain_key=None;self.patch_key=None;self.cards={};self.empty_cards={}
        super().__init__(*args,**kwargs);self.get_style_context().add_class('effect-controller')
        for widget in (self.patch,self.effect,self.control_row):self.remove(widget)
        self.effect.set_size_request(-1,26)
        self.chain=EffectChain(spacing=6,row_spacing=6);self.chain.set_valign(Gtk.Align.CENTER)
        self.pack_start(self.chain,True,True,0)
        self.no_fx=Gtk.Label(label='');self.no_fx.set_size_request(-1,70)
        self.no_fx.get_style_context().add_class('effect-empty')
        self.pack_start(self.no_fx,False,False,0)
        footer=CompactFields(spacing=12,row_spacing=6);footer.get_style_context().add_class('looper-guide')
        footer.get_style_context().add_class('editor-guide')
        self.patch_selector=Gtk.ComboBoxText();renderer=self.patch_selector.get_cells()[0]
        renderer.set_property('max-width-chars',24);renderer.set_property('ellipsize',Pango.EllipsizeMode.END)
        self.patch_selector.connect('changed',self.choose_patch)
        controls=[]
        if self.profiles:
            self.device_selector=Gtk.ComboBoxText()
            for ident,profile in sorted(self.profiles.items(),key=lambda item:item[1]['label'].casefold()):self.device_selector.append(ident,profile['label'])
            self.device_selector.set_active_id(self.device_id)
            self.device_selector.connect('changed',lambda widget:self.choose_device(widget.get_active_id()))
            controls.append(('Dispositivo',self.device_selector))
            self.next_audio_refresh=0;self.audio_message=None
        controls.append(('Patch',self.patch_selector))
        self.native_button=Gtk.Button(label='Apri editor');self.native_button.connect('clicked',self.open_native)
        compact_button(self.native_button)
        controls.append(('Editor nativo',self.native_button))
        for label,control in controls:
            field=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=3)
            caption=Gtk.Label(label=label,xalign=0);caption.get_style_context().add_class('sonic-field-label')
            field.pack_start(caption,False,False,0);field.pack_start(control,False,False,0);footer.add(field)
        self.control_row.set_valign(Gtk.Align.END)
        bottom=PanelAside(footer,self.control_row,aside_width=300,min_main_width=280,spacing=8)
        self.footer=dock_controls(self,bottom);self.render({})
    def native_available(self):
        return bool(self.profiles.get(self.device_id,{}).get('native_editor'))

    def configure_native(self,host,root,runtime,log):
        from native_editors import NativeEditors
        self.native_host=NativeEditors(host,root,runtime,log,self.status.notify)
        self.native_host.select(self.device_id,self.profiles.get(self.device_id,{}))
    def open_native(self,*_):
        if self.parameter_popup:self.parameter_popup.destroy();self.parameter_popup=None
        if self.native_host:self.native_host.open()
    def close(self):
        if self.parameter_popup:self.parameter_popup.destroy();self.parameter_popup=None
        if self.native_host:self.native_host.close()
        super().close()
    def open_effect(self,slot):
        self.web_parameters=False
        profile=self.profiles.get(self.device_id,{})
        self.operation('select-effect' if profile.get('parameter_mode')=='native' else 'parameters',patch=self.state['patch_number'],slot=slot)
        if profile.get('parameter_mode')=='native':self.open_native()
    def operation(self,op,**values):
        self.command_for('editor',json.dumps(dict(action='editor-control',command=dict(op=op,**values))))
    def choose_patch(self,widget):
        if not self.rendering and widget.get_active_id():self.operation('patch-select',number=int(widget.get_active_id()))
    def refresh_audio(self):
        try:
            status=json.loads((self.path.parent/(application_id().removesuffix('-kit')+'-device.json')).read_text())
        except (OSError,ValueError):status={}
        message=status.get('message')
        if message and message!=self.audio_message:self.status.notify(message)
        self.audio_message=message
    def make_effect_card(self,name,select,toggle_action=None,empty=False):
        frame=Gtk.Frame();frame.get_style_context().add_class('effect-chain-card')
        content=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=3);content.set_border_width(3)
        title=Gtk.Button()
        if empty:
            visual=Gtk.Label(label=name);visual.set_size_request(PEDAL_WIDTH,PEDAL_HEIGHT)
        else:visual=PedalFace(name)
        self.face_heights.add_widget(visual)
        title.add(visual);title.set_tooltip_text(name);title.get_accessible().set_name(name if empty else 'Seleziona '+name)
        if select:title.connect('clicked',lambda _:select())
        else:title.set_sensitive(False)
        toggle=ContextButton(label='—' if empty else '')
        if toggle_action:toggle.connect('clicked',lambda _:toggle_action())
        else:toggle.set_sensitive(False)
        content.pack_start(title,False,False,0);content.pack_start(toggle,False,False,0);frame.add(content);self.chain.add(frame)
        return frame,toggle

    def render(self,state):
        super().render(state)
        if not hasattr(self,'patch_selector'):return
        self.patch.set_text(state['patch_name'] if state else self.label)
        self.patch.set_xalign(1)
        if self.native_host:self.native_host.select(self.device_id,self.profiles.get(self.device_id,{}))
        self.native_button.set_sensitive(self.native_available())
        if self.parameter_popup and (not state or self.parameter_popup.definition['patch']!=state['patch_number']):
            self.parameter_popup.destroy();self.parameter_popup=None
        self.rendering=True
        try:
            no_fx=bool(self.profiles.get(self.device_id,{}).get('empty_text')) and not state.get('effects') and self.pending_device is None
            self.no_fx.set_text(self.profiles.get(self.device_id,{}).get('empty_text',''))
            self.no_fx.set_no_show_all(not no_fx);self.no_fx.set_visible(no_fx)
            self.chain.set_no_show_all(no_fx);self.chain.set_visible(not no_fx)
            patches=state.get('patches',[]);key=tuple((p['number'],p['name']) for p in patches)
            if key!=self.patch_key:
                self.patch_key=key;model=self.patch_selector.get_model()
                if len(model)!=len(patches):
                    self.patch_selector.remove_all()
                    for patch in patches:self.patch_selector.append(str(patch['number']),f'{patch["number"]:03d} · {patch["name"]}')
                else:
                    for index,patch in enumerate(patches):model[index][0]=f'{patch["number"]:03d} · {patch["name"]}'
            if state:self.patch_selector.set_active_id(str(state['patch_number']))
            self.patch_selector.set_sensitive(bool(state) and state['patch_count']>1)
            effects=state.get('effects',[]);declared=state.get('controller_slots',0)
            key=(tuple((effect['slot'],effect['id'],effect['name']) for effect in effects),declared)
            if key!=self.chain_key:
                self.chain_key=key;self.cards={};self.empty_cards={}
                for child in self.chain.get_children():self.chain.remove(child)
                self.face_heights=Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)
                for effect in effects:
                    slot=effect['slot'];ident=effect['id']
                    self.cards[slot]=self.make_effect_card(effect['name'],lambda slot=slot:self.open_effect(slot),
                        lambda slot=slot,ident=ident:self.operation('toggle',patch=self.state['patch_number'],slot=slot,effect_id=ident))
                occupied={effect['slot'] for effect in effects}
                for slot in range(declared if isinstance(declared,int) else 0):
                    if slot in occupied:continue
                    self.empty_cards[slot]=self.make_effect_card(f'{slot+1} · Libero',self.open_native if self.profiles.get(self.device_id,{}).get('native_editor') else None,empty=True)
                    self.empty_cards[slot][0].set_tooltip_text(f'Controller {slot+1} libero · associa un effetto dall’editor nativo')
                self.chain.show_all()
            for effect in effects:
                frame,toggle=self.cards[effect['slot']];style=frame.get_style_context()
                style.add_class('selected') if effect['slot']==state.get('effect_slot') else style.remove_class('selected')
                toggle.set_label('On' if effect['enabled'] else 'Off');toggle.set_sensitive(effect.get('toggle_available',True))
                toggle.get_style_context().remove_class('transport-stop' if effect['enabled'] else 'transport-play')
                toggle.get_style_context().add_class('transport-play' if effect['enabled'] else 'transport-stop')
        finally:self.rendering=False
        definition=state.get('parameter_editor')
        if definition and definition['slot'] in self.cards and not getattr(self,'web_parameters',False):
            from parameter_popup import ParameterPopup
            if self.parameter_popup:self.parameter_popup.destroy()
            self.parameter_popup=ParameterPopup(self.cards[definition['slot']][0],definition,lambda context,values:self.operation('set-parameters',patch=context['patch'],slot=context['slot'],effect_id=context['effect_id'],values=values),self.status.notify)
    def poll(self,selected):
        self.suspended=bool(self.native_host and self.native_host.visible())
        super().poll(selected)
        set_action_context((toggle for frame,toggle in self.cards.values()),selected=='editor')
        if self.profiles and time.monotonic()>=self.next_audio_refresh:
            self.next_audio_refresh=time.monotonic()+1;self.refresh_audio()
