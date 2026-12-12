"""Shared compact view of a looper, independent of the native editor's size."""
import math,json,time
from gi.repository import Gtk
from audio_format import db_text, meter_fraction, peak_db
from controls import LOOP_MIN_DB,loop_db
from multi_loop import context_name,master_state
from context_controls import ContextButton,ContextToggleButton,set_action_context
from section_style import context_title
from loop_progress import LoopProgress,record_waiting


class LooperCycle(Gtk.DrawingArea):
    """Frame-smooth display anchored to engine telemetry, independent of transport."""
    def __init__(self,size=40):
        super().__init__()
        self.set_size_request(size,size);self.set_halign(Gtk.Align.CENTER);self.set_valign(Gtk.Align.CENTER)
        self.fraction=0.;self.state=-1;self.ready=False;self.record_waiting=False
        self.progress=LoopProgress();self.animation=None
        self.connect('draw',self.draw_cycle)
        self.get_accessible().set_name('Posizione nel ciclo del loop')

    def animating(self,now):
        return self.progress.moving(now) or self.record_waiting or self.ready and self.state in (2,3)

    def update(self,fraction,state,ready,duration=0.):
        self.fraction=fraction;self.state=state;self.ready=ready
        now=time.monotonic()
        self.progress.update(fraction,duration,ready and state in (4,5),now)
        if self.animating(now) and self.animation is None:
            self.animation=self.add_tick_callback(self.animate)
        elif not self.animating(now) and self.animation is not None:
            self.remove_tick_callback(self.animation);self.animation=None
        self.get_accessible().set_description('REC: attesa Sync' if self.record_waiting else f'Ciclo {fraction*100:.0f}%')
        self.queue_draw()

    def update_loop(self,state):
        self.record_waiting=record_waiting(state)
        ready=bool(state.get('ready'))
        length=max(0.,state.get('loop_seconds',0.)) if ready else 0.
        position=max(0.,state.get('loop_pos',0.)) if ready else 0.
        self.update(min(1.,position/length) if length else 0.,state.get('state',-1),ready,length)
        return position,length

    def animate(self,widget,frame_clock):
        now=time.monotonic()
        self.progress.advance(now)
        self.queue_draw()
        if not self.animating(now):
            self.animation=None
            return False
        return True

    def draw_cycle(self,widget,cr):
        width=self.get_allocated_width();height=self.get_allocated_height()
        scale=min(width,height)/40
        cr.translate((width-40*scale)/2,(height-40*scale)/2)
        cr.scale(scale,scale)
        x=y=20;radius=15
        cr.set_line_width(4)
        cr.set_source_rgba(.85,.9,.95,.18)
        cr.arc(x,y,radius,0,2*math.pi);cr.stroke()
        recording=self.ready and self.state in (2,3)
        dubbing=self.ready and self.state==5
        color=(.95,.34,.38) if recording or self.record_waiting else (.95,.72,.25) if dubbing else (.25,.8,.68) if self.ready and self.state==4 else (.65,.7,.75)
        animations=Gtk.Settings.get_default().get_property("gtk-enable-animations")
        alpha=.35+.65*(.5+.5*math.cos(time.monotonic()*2*math.pi/1.4)) if self.record_waiting and animations else 1.
        cr.set_source_rgba(*color,alpha)
        angle=-math.pi/2+self.progress.value*2*math.pi
        if recording and animations:
            cr.set_source_rgba(*color,.3)
            cr.arc(x,y,radius,0,2*math.pi);cr.stroke()
            cr.set_source_rgb(*color)
            start=time.monotonic()*2*math.pi/1.2
            cr.arc(x,y,radius,start,start+math.pi);cr.stroke()
        elif recording or self.record_waiting:
            cr.arc(x,y,radius,0,2*math.pi);cr.stroke()
        if self.ready and not recording:
            cr.arc(x,y,radius,-math.pi/2,angle);cr.stroke()
            cr.arc(x+radius*math.cos(angle),y+radius*math.sin(angle),3,0,2*math.pi);cr.fill()
        if recording or dubbing or self.record_waiting:
            text='DUB' if dubbing else 'REC'
            cr.select_font_face('Sans');cr.set_font_size(10)
            ext=cr.text_extents(text)
            cr.move_to(x-ext[2]/2-ext[0],y-ext[3]/2-ext[1]);cr.show_text(text)
        elif self.ready and self.state==4:
            cr.move_to(x-4,y-6);cr.line_to(x+6,y);cr.line_to(x-4,y+6)
            cr.close_path();cr.fill()
        elif self.ready and self.state==14:
            for dx in (-5,2):cr.rectangle(x+dx,y-6,3,12)
            cr.fill()
        else:
            cr.set_line_width(2);cr.move_to(x-4,y);cr.line_to(x+4,y);cr.stroke()
        return False


class LooperPanel(Gtk.Box):
    def __init__(self, number, command):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        self.get_style_context().add_class('compact-looper')
        self.updating=False;self.dragging=False;self.command=command;self.is_master=number==0
        from compact_fields import CompactFields
        header=Gtk.Box(spacing=6) if self.is_master else CompactFields(spacing=6,row_spacing=3)
        header.set_halign(Gtk.Align.FILL);self.header=header
        self.title=context_title(context_name(number))
        self.title.get_style_context().add_class('looper-select')
        self.title.set_tooltip_text('Chocolate D · seleziona questo contesto')
        self.title.connect('clicked',lambda _:command(f'select:{number}'))
        self.info=Gtk.Label(label='In attesa',xalign=0)
        self.info.set_width_chars(9)
        self.undo=ContextButton(label='B · ↶')
        self.undo.get_style_context().add_class('looper-undo')
        self.undo.set_tooltip_text('Annulla ultimo DUB · B lungo')
        self.undo.get_accessible().set_name('Annulla ultimo DUB')
        self.undo.connect('clicked',lambda _:command('undo'))
        if self.is_master:header.pack_start(self.title,False,False,0)
        else:header.add(self.title)
        self.position=Gtk.Label(label='0.00 / 0.00 s',xalign=.5)
        self.position.set_width_chars(14)
        self.position.get_accessible().set_name('Tempo del loop · posizione e durata')
        if self.is_master:header.pack_start(self.position,True,True,0)
        else:header.add(self.position)
        self.header_section=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8)
        self.header_section.pack_start(header,False,False,0)
        self.pack_start(self.header_section,False,False,0)
        timeline=Gtk.Box(spacing=12);self.timeline=timeline
        self.cycle=LooperCycle()
        timeline.pack_end(self.cycle,False,False,0)
        readings=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=3)
        timeline.pack_start(readings,True,True,0)
        self.pack_start(timeline,self.is_master,self.is_master,0)
        row=Gtk.Box(spacing=3,homogeneous=True);self.control_row=row
        self.buttons={}
        if not self.is_master:
            from button_size import compact_button
            self.wait_loop=compact_button(Gtk.ToggleButton(label='A · Loop'))
            self.wait_loop.set_active(True)
            self.wait_loop.get_accessible().set_name('Attendi inizio loop per REC Sync')
            self.wait_loop.set_tooltip_text('Chocolate A lungo · Loop Restart On/Off per REC. On: attendi il prossimo inizio del loop senza ripetere l’intro. Off: ripeti l’intro. A batteria ferma usa l’intro normale.')
            self.wait_loop.connect('toggled',lambda button:command(json.dumps(dict(action='loop-record-mode',enabled=button.get_active()))) if not self.updating else None)
        actions_row=row
        actions=(('A · PLAY','record_play'),('B · Pause','overdub'),('C · Stop','pause'),('D · Switch','next')) if self.is_master else (('A · REC/PLAY','record_play'),('B · DUB/↶','overdub'),('C · STOP/↻','pause'),('D · Switch','next'))
        for label,action in actions:
            button=ContextToggleButton(label=label) if action=='overdub' and not self.is_master else Gtk.Button(label=label) if action=='next' else ContextButton(label=label)
            button.get_style_context().add_class({'record_play':'looper-rec','overdub':'looper-dub','pause':'looper-transport','clear':'looper-clear','next':'looper-select'}[action])
            button.set_tooltip_text({'record_play':'Chocolate A · registra un loop vuoto o chiude REC; con audio già registrato riavvia PLAY dall’inizio, sul prossimo giro della batteria con Sync attivo',
                                     'overdub':'Chocolate B breve: DUB · B lungo: Undo (anche con B · ↶)',
                                     'pause':'Chocolate C breve · ferma o riavvia il loop',
                                     'clear':'Chocolate C lungo (0,8 s) · cancella il loop selezionato',
                                     'next':'Chocolate D breve · contesto successivo; lungo (0,8 s) · precedente'}[action])
            button.get_accessible().set_name(label.replace('↶','Undo').replace('↻','Restart'))
            button.connect('clicked',lambda _,a=action:command(a) if not self.updating else None)
            if self.is_master:
                button.get_style_context().add_class({'record_play':'transport-play','overdub':'transport-pause','pause':'transport-stop','next':'context-switch'}[action])
                button.set_tooltip_text({'record_play':'Chocolate A · avvia tutto o riprende dalla pausa',
                                         'overdub':'Chocolate B · pausa / ripresa di batteria e tutti i loop',
                                         'pause':'Chocolate C · ferma batteria e tutti i loop',
                                         'next':'D breve · avanti; lungo (0,8 s) · indietro'}[action])
            actions_row.pack_start(button,True,True,0);self.buttons[action]=button
        if not self.is_master:
            clear=ContextButton(label='C · ×')
            clear.get_style_context().add_class('looper-clear')
            clear.set_tooltip_text('Chocolate C lungo (0,8 s) · cancella il loop selezionato')
            clear.get_accessible().set_name('Cancella loop · C lungo')
            clear.connect('clicked',lambda _:command('clear'))
            self.buttons['clear']=clear
            mouse_actions=Gtk.Box(spacing=3)
            mouse_actions.pack_start(self.wait_loop,False,False,0)
            mouse_actions.pack_start(self.undo,False,False,0)
            mouse_actions.pack_start(clear,False,False,0)
            mouse_actions.set_valign(Gtk.Align.CENTER)
            mouse_actions.set_halign(Gtk.Align.END)
            from compact_fields import PanelAside
            self.header_section.remove(header)
            self.header=PanelAside(header,mouse_actions,aside_width=0,min_main_width=0,spacing=4)
            self.header_section.pack_start(self.header,False,False,0)
            self.mouse_actions=mouse_actions
        from compact_fields import dock_controls
        if self.is_master:
            timeline.remove(readings)
            dock_controls(self,row)
        else:dock_controls(self,row)
        if self.is_master:
            self.update({});return
        meters=Gtk.Box(spacing=6,homogeneous=True)
        self.meters={}
        for key,label in (('in_peak_meter','IN'),('out_peak_meter','OUT')):
            meter=Gtk.ProgressBar(show_text=True)
            meter.get_style_context().add_class('tsma-meter')
            meter.get_style_context().add_class('tsma-vu')
            meter.get_accessible().set_name(label)
            meters.pack_start(meter,True,True,0);self.meters[key]=(meter,label)
        readings.pack_start(meters,False,False,0)
        volume_row=Gtk.Box(spacing=6)
        self.volume=Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL,LOOP_MIN_DB,0,.1)
        self.volume.set_draw_value(False);self.volume.set_hexpand(True)
        self.volume.get_accessible().set_name('Volume del loop in dB')
        self.volume.connect('value-changed',self.change_volume)
        self.volume.connect('button-press-event',self.volume_drag,True)
        self.volume.connect('button-release-event',self.volume_drag,False)
        self.volume_value=Gtk.Label(label='—',xalign=1);self.volume_value.set_width_chars(8)
        volume_row.pack_start(self.volume,True,True,0)
        volume_row.pack_start(self.volume_value,False,False,0)
        readings.pack_start(volume_row,False,False,0)
        self.update({})

    def set_header_content(self,content):
        content.set_valign(Gtk.Align.CENTER)
        self.timeline.pack_start(content,True,True,0)

    def set_context_active(self,active):
        set_action_context([self.undo,*self.buttons.values()],active)

    def volume_drag(self,widget,event,dragging):
        self.dragging=dragging
        return False

    def change_volume(self,slider):
        if self.updating:return
        db=slider.get_value()
        self.volume_value.set_text('−∞ dB' if db<=LOOP_MIN_DB else f'{db:.2f} dB')
        self.command(json.dumps(dict(action='loop-volume',db=db)))

    def update(self,state):
        ready=bool(state.get('ready'))
        names={0:'Vuoto',1:'Attesa REC',2:'REC',3:'REC',4:'Play',5:'DUB',14:'Stop'}
        self.info.set_text(names.get(state.get('state'),'Altro') if ready else 'Non pronto')
        self.title.set_tooltip_text('Chocolate D · seleziona questo contesto\n'+self.info.get_text())
        self.undo.set_sensitive(ready and bool(state.get('can_undo_dub')))
        position,length=self.cycle.update_loop(state)
        self.position.set_text(f'{position:.2f} / {length:.2f} s')
        for action,button in self.buttons.items():
            enabled=(action=='next' or ready) if self.is_master else (action=='next' or ready and (action!='overdub' or length>0 or state.get('state') in (2,3,5)))
            button.set_sensitive(enabled)
        if self.is_master:return
        style=self.buttons['record_play'].get_style_context()
        style.add_class('recording') if ready and state.get('state') in (2,3) else style.remove_class('recording')
        self.updating=True
        try:
            self.wait_loop.set_active(state.get('wait_loop',True))
            self.wait_loop.set_sensitive(ready and not state.get('transport_busy',False))
            self.buttons['overdub'].set_active(ready and state.get('state')==5)
            self.volume.set_sensitive(ready and 'wet' in state)
            if not self.dragging:
                if ready and 'wet' in state:
                    db=loop_db(state['wet']);self.volume.set_value(db)
                    self.volume_value.set_text('−∞ dB' if db<=LOOP_MIN_DB else f'{db:.2f} dB')
                else:self.volume_value.set_text('—')
        finally:self.updating=False
        for key,(meter,label) in self.meters.items():
            peak=state.get(key) if ready else None
            db=peak_db(peak)
            meter.set_fraction(meter_fraction(db));meter.set_text(f'{label} {db_text(db)}')
            style=meter.get_style_context()
            for name,active in (('clip',peak is not None and peak>=1),('warn',db is not None and -6<=db<0)):
                style.add_class(name) if active else style.remove_class(name)


class LooperBank(Gtk.Box):
    """Shared responsive looper bank with an explicit column limit."""
    def __init__(self,count,command_for,columns=2,include_master=True,config=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=3)
        from section_style import ModuleFrame
        self.count=count;self.panels=[];self.widgets=[]
        self.command_for=command_for;self.context_frames={};self.context_selected=1
        self.selected=Gtk.Label(xalign=0);self.selected.set_no_show_all(True)
        from context_legend import create_legend
        self.guide=create_legend(count,config or {},self.change_context)
        guide=self.guide;self.guide_captions=guide.captions
        self.master_panel=LooperPanel(0,lambda action:self.change_context() if action=='next' else command_for(0,action))
        self.master=ModuleFrame('', 'looper', self.master_panel)
        self.master.hide_heading()
        self.master.get_style_context().add_class('master-loop')
        self.master_title=self.master_panel.title
        self.master_buttons=self.master_panel.buttons
        self.context_button=self.master_buttons['next']
        group=Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        group.get_style_context().add_class('looper-bank')
        self.pack_start(group,False,False,0)
        from compact_fields import BalancedGrid
        self.flow=BalancedGrid(columns=columns,spacing=6)
        self.flow.get_style_context().add_class('looper-grid')
        group.pack_start(self.flow,False,False,0)
        if include_master:self.flow.add(self.master)
        for number in range(1,count+1):
            panel=LooperPanel(number,lambda action,n=number:self.change_context() if action=='next' else command_for(n,action))
            frame=ModuleFrame('','looper',panel)
            frame.get_style_context().add_class(f'looper-instance-{number}')
            frame.hide_heading()
            self.flow.add(frame);self.widgets.append(panel);self.panels.append((frame,panel.title,panel.info))
        self.part_heights=[]
        for part in ('header','timeline','control_row'):
            group=Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)
            panels=self.widgets if part=='timeline' else [self.master_panel,*self.widgets]
            for panel in panels:group.add_widget(getattr(panel,part))
            self.part_heights.append(group)
        self.pack_start(guide,False,False,0)
        self.render_selection(1)

    def attach_contexts(self,frames):
        self.context_frames=dict(frames)
        for context,frame in self.context_frames.items():
            frame.bind_context(context,lambda key:self.command_for(key,'select:'+key))
        sequence=' → '.join(context_name(c) for c in [0,*range(1,self.count+1),*frames])
        self.context_button.set_tooltip_text('Chocolate D · '+sequence)
        self.guide_captions['select'].set_tooltip_text(sequence)
        self.render_selection(self.context_selected)

    def change_context(self):
        self.command_for(self.context_selected,'next')

    def render_selection(self,selected):
        from section_style import highlight_context
        self.context_selected=selected
        self.guide.render_context(selected)
        self.selected.set_text('Chocolate → '+context_name(selected))
        highlight_context(self.master,selected==0)
        self.master_title.set_label('Master Loop Control')
        for context,frame in self.context_frames.items():highlight_context(frame,selected==context)
        for number,(frame,title,_) in enumerate(self.panels,1):
            title.set_label(context_name(number))
            highlight_context(frame,number==selected)

    def update_master(self,state):self.master_panel.update(state)

    def update(self,states,selected,master=None):
        if master is None:
            master=master_state(states)
        self.update_master(master)
        for index,panel in enumerate(self.widgets):panel.update(states[index] if index<len(states) else {})
        self.render_selection(selected)
