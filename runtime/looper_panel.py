"""Shared compact view of a looper, independent of the native editor's size."""
import math,json
from gi.repository import Gtk
from midimix_panel import db_text, meter_fraction
from controls import LOOP_MIN_DB,loop_db
from multi_loop import context_name,master_state
from context_controls import ContextButton,ContextToggleButton,set_action_context
from section_style import context_title


class LooperCycle(Gtk.DrawingArea):
    """Circular playback position driven by engine telemetry, never a UI clock."""
    def __init__(self):
        super().__init__()
        self.set_size_request(40,40)
        self.fraction=0.;self.state=-1;self.ready=False
        self.connect('draw',self.draw_cycle)
        self.get_accessible().set_name('Posizione nel ciclo del loop')

    def update(self,fraction,state,ready):
        self.fraction=fraction;self.state=state;self.ready=ready
        self.get_accessible().set_description(f'Ciclo {fraction*100:.0f}%')
        self.queue_draw()

    def draw_cycle(self,widget,cr):
        width=self.get_allocated_width();height=self.get_allocated_height()
        x=width/2;y=height/2;radius=min(width,height)/2-5
        cr.set_line_width(4)
        cr.set_source_rgba(.85,.9,.95,.18)
        cr.arc(x,y,radius,0,2*math.pi);cr.stroke()
        recording=self.ready and self.state in (1,2,3)
        dubbing=self.ready and self.state==5
        color=(.95,.34,.38) if recording else (.95,.72,.25) if dubbing else (.25,.8,.68) if self.ready and self.state==4 else (.65,.7,.75)
        cr.set_source_rgb(*color)
        angle=-math.pi/2+self.fraction*2*math.pi
        if self.ready:
            cr.arc(x,y,radius,-math.pi/2,angle);cr.stroke()
            cr.arc(x+radius*math.cos(angle),y+radius*math.sin(angle),3,0,2*math.pi);cr.fill()
        if recording or dubbing:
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
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.get_style_context().add_class('compact-looper')
        self.updating=False;self.dragging=False;self.command=command;self.is_master=number==0
        header=Gtk.Box(spacing=6);self.header=header
        self.title=context_title('Master Loop Control' if self.is_master else f'SooperLooper {number}')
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
        header.pack_start(self.title,False,False,0)
        header.pack_start(self.info,True,True,0)
        if not self.is_master:header.pack_start(self.undo,False,False,0)
        self.pack_start(header,False,False,0)
        self.position=Gtk.ProgressBar(show_text=True)
        self.position.set_text('0.00 / 0.00 s')
        timeline=Gtk.Box(spacing=8);self.timeline=timeline
        self.cycle=LooperCycle();timeline.pack_start(self.cycle,False,False,0)
        readings=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4)
        readings.pack_start(self.position,False,False,0)
        timeline.pack_start(readings,True,True,0)
        self.pack_start(timeline,False,False,0)
        row=Gtk.Box(spacing=4,homogeneous=True);self.control_row=row
        self.buttons={}
        actions=(('A · PLAY','record_play'),('B · Pause','overdub'),('C · Stop','pause'),('D · Switch','next')) if self.is_master else (('A · REC/PLAY','record_play'),('B · DUB/↶','overdub'),('C · STOP/↻','pause'),('D · Switch','next'))
        for label,action in actions:
            button=ContextToggleButton(label=label) if action=='overdub' and not self.is_master else Gtk.Button(label=label) if action=='next' else ContextButton(label=label)
            button.get_style_context().add_class({'record_play':'looper-rec','overdub':'looper-dub','pause':'looper-transport','clear':'looper-clear','next':'looper-select'}[action])
            button.set_tooltip_text({'record_play':'Chocolate A · registra o chiude la registrazione',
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
            row.pack_start(button,True,True,0);self.buttons[action]=button
        if not self.is_master:
            clear=ContextButton(label='C · ×')
            clear.get_style_context().add_class('looper-clear')
            clear.set_tooltip_text('Chocolate C lungo (0,8 s) · cancella il loop selezionato')
            clear.get_accessible().set_name('Cancella loop · C lungo')
            clear.connect('clicked',lambda _:command('clear'))
            self.buttons['clear']=clear
        self.pack_start(row,False,False,0)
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
        volume_row.pack_start(clear,False,False,0)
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
        self.undo.set_sensitive(ready and bool(state.get('can_undo_dub')))
        length=max(0.,state.get('loop_seconds',0.)) if ready else 0.
        position=max(0.,state.get('loop_pos',0.)) if ready else 0.
        self.position.set_fraction(min(1.,position/length) if length else 0.)
        self.position.set_text(f'{position:.2f} / {length:.2f} s')
        self.cycle.update(self.position.get_fraction(),state.get('state',-1),ready)
        for action,button in self.buttons.items():
            enabled=(action=='next' or ready) if self.is_master else (action=='next' or ready and (action!='overdub' or length>0 or state.get('state') in (2,3,5)))
            button.set_sensitive(enabled)
        if self.is_master:return
        style=self.buttons['record_play'].get_style_context()
        style.add_class('recording') if ready and state.get('state') in (2,3) else style.remove_class('recording')
        self.updating=True
        try:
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
            db=20*math.log10(peak) if peak and peak>0 else -121. if peak is not None else None
            meter.set_fraction(meter_fraction(db));meter.set_text(f'{label} {db_text(db)}')
            style=meter.get_style_context()
            for name,active in (('clip',peak is not None and peak>=1),('warn',db is not None and -6<=db<0)):
                style.add_class(name) if active else style.remove_class(name)


class LooperBank(Gtk.Box):
    """Shared responsive looper bank with an explicit column limit."""
    def __init__(self,count,command_for,columns=2,include_master=True):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=3)
        from section_style import ModuleFrame
        self.count=count;self.panels=[];self.widgets=[]
        self.command_for=command_for;self.context_frames={};self.context_selected=1
        self.selected=Gtk.Label(xalign=0);self.selected.set_no_show_all(True)
        guide=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=2)
        guide.get_style_context().add_class('looper-guide')
        captions=Gtk.FlowBox();captions.set_selection_mode(Gtk.SelectionMode.NONE)
        captions.set_min_children_per_line(1);captions.set_max_children_per_line(6)
        captions.set_column_spacing(4);captions.set_row_spacing(3)
        self.guide_captions={}
        for text,kind in (('A · REC/PLAY','rec'),('B · DUB','dub'),('B lungo · Undo','undo'),
                          ('C · Stop/Restart','transport'),('C lungo · Clear','clear'),
                          ('D · Avanti / Indietro','select')):
            label=Gtk.Button(label=text) if kind=='select' else Gtk.Label(label=text,xalign=0)
            if kind=='select':label.connect('clicked',lambda _:self.change_context())
            label.get_style_context().add_class('looper-caption');label.get_style_context().add_class('looper-'+kind)
            captions.add(label);self.guide_captions[kind]=label
        guide.pack_start(captions,False,False,0)
        label=Gtk.Label(label='Loop: B breve DUB, lungo Undo · C breve Stop/Restart, lungo Clear (0,8 s). Master: A Play, B Pause, C Stop · Batteria: A Start, B Stop, C Pause · D breve avanti, lungo indietro. Gli altri contesti seguono le assegnazioni del kit.',xalign=0)
        label.set_line_wrap(True);label.set_selectable(True);guide.pack_start(label,False,False,0)
        self.master_panel=LooperPanel(0,lambda action:self.change_context() if action=='next' else command_for(0,action))
        self.master=ModuleFrame('', 'looper', self.master_panel)
        self.master.title.set_no_show_all(True);self.master.title.hide()
        self.master.get_style_context().add_class('master-loop')
        self.master_title=self.master_panel.title
        self.master_buttons=self.master_panel.buttons
        self.context_button=self.master_buttons['next']
        group=Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        group.get_style_context().add_class('looper-bank')
        self.pack_start(group,False,False,0)
        self.flow=Gtk.FlowBox();self.flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.flow.set_homogeneous(True);self.flow.set_min_children_per_line(1);self.flow.set_max_children_per_line(columns)
        self.flow.set_column_spacing(6);self.flow.set_row_spacing(6)
        self.flow.get_style_context().add_class('looper-grid')
        group.pack_start(self.flow,False,False,0)
        if include_master:self.flow.add(self.master)
        for number in range(1,count+1):
            panel=LooperPanel(number,lambda action,n=number:self.change_context() if action=='next' else command_for(n,action))
            frame=ModuleFrame('','looper',panel)
            frame.get_style_context().add_class(f'looper-instance-{number}')
            frame.title.set_no_show_all(True);frame.title.hide()
            self.flow.add(frame);self.widgets.append(panel);self.panels.append((frame,panel.title,panel.info))
        self.part_heights=[]
        for part in ('header','timeline','control_row'):
            group=Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)
            for panel in [self.master_panel,*self.widgets]:group.add_widget(getattr(panel,part))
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
        self.selected.set_text('Chocolate → '+context_name(selected))
        highlight_context(self.master,selected==0)
        self.master_title.set_label(('▶ ' if selected==0 else '')+'Master Loop Control')
        for context,frame in self.context_frames.items():highlight_context(frame,selected==context)
        for number,(frame,title,_) in enumerate(self.panels,1):
            title.set_label(f'{"▶ " if number==selected else ""}SooperLooper {number}')
            highlight_context(frame,number==selected)

    def update_master(self,state):self.master_panel.update(state)

    def update(self,states,selected,master=None):
        if master is None:
            master=master_state(states)
        self.update_master(master)
        for index,panel in enumerate(self.widgets):panel.update(states[index] if index<len(states) else {})
        self.render_selection(selected)
