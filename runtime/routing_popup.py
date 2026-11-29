"""Live audio signal flow, shared by every kit."""
import json,os,subprocess,sys
from pathlib import Path
import gi
gi.require_version('PangoCairo','1.0')
from gi.repository import Gtk,GLib,Pango,PangoCairo
from routing_model import MONITOR_CLIENT,monitor_graph,routing_layout
from button_size import STATUS_CONTROL_HEIGHT
from looper_panel import LooperCycle

POST_ROW_HEIGHT=34


class RoutingMap(Gtk.Overlay):
    def __init__(self):
        from section_style import apply_section_style
        apply_section_style()
        super().__init__();self.internal={};self.modules={};self.sources=();self.config={};self.ports={};self.layout=routing_layout({})
        self.canvas=Gtk.DrawingArea();self.canvas.connect('draw',self.paint);self.add(self.canvas)
        self.cycles={};self.loop_states=();self.drums_cycle=(0.,-1,False,0.)
        self.post_controls={};self.post_owners={};self.height_budget=None
        self.bypass_buttons={};self.monitor_button=None
        self.actions=Gtk.Fixed();self.actions.set_halign(Gtk.Align.CENTER);self.actions.set_valign(Gtk.Align.CENTER)
        self.add_overlay(self.actions)
        self.buttons={};self.widgets={};self.output_controls={};self.button_key=None;self.syncing=False;self.on_select=None;self.candidate=None;self.pair_buttons={}
        self.get_accessible().set_name('Flussi audio da sinistra a destra')
    def update_cycles(self,loops,drums_cycle):
        self.loop_states=loops;self.drums_cycle=drums_cycle
        for client,cycle in self.cycles.items():
            if client in self.sources:
                cycle.update(*drums_cycle)
            else:
                number=self.modules[client]['loop_number']
                state=loops[number-1] if number<=len(loops) else {}
                cycle.update_loop(state)
    def place_cycles(self):
        nodes={node['client']:node for node in self.layout['nodes'] if node.get('client') in self.sources
               or 'loop_number' in self.modules.get(node.get('client'),{})}
        for client in self.cycles.keys()-nodes.keys():
            self.actions.remove(self.cycles.pop(client))
        for client,node in nodes.items():
            cycle=self.cycles.get(client)
            if cycle is None:
                cycle=self.cycles[client]=LooperCycle(size=24)
                cycle.get_accessible().set_name(node['label']+' · Posizione nel ciclo')
                self.actions.put(cycle,0,0);cycle.show()
            self.actions.move(cycle,int(node['x']+6),int(node['y']+(node['height']-24)/2))
        self.update_cycles(self.loop_states,self.drums_cycle)
    def update(self,ports):
        from tonelib_inputs import routing_endpoints
        from output_control import OutputControl
        from post_fx import Rack
        self.ports=ports
        modules=dict(self.modules);sources=self.sources
        for client,module in self.modules.items():
            owner=self.post_owners.get(client)
            number=module.get('loop_number')
            if owner is None and number is None:continue
            rack=owner.rack if owner is not None else Rack(number)
            route=owner.route if owner else None
            target=route[2][0].partition(':')[0] if route else rack.client
            if owner or any(port in ports for port in rack.inputs+rack.outputs):
                modules[client]={**module,'height':POST_ROW_HEIGHT}
                modules[target]=dict(label=rack.label,column=3,order=module.get('order',number),heading='POST FX',
                                     height=POST_ROW_HEIGHT,align_with=client)
                sources=(*sources,client,target)
        display=ports
        if self.config.get('direct_pre_monitor'):
            modules[MONITOR_CLIENT]=dict(label='Monitor',column=2,order=0,height=POST_ROW_HEIGHT,heading='LOOP / BATTERIA')
            sources=(*sources,MONITOR_CLIENT)
            display=monitor_graph(ports,self.config)
        self.layout=routing_layout(display,self.internal,sources,endpoints=routing_endpoints(ports,self.config),modules=modules,node_heights={'input':32,'output':OutputControl.HEIGHT},height_budget=self.height_budget)
        ids={node.get('client'):node['id'] for node in self.layout['nodes'] if node.get('client')}
        linked={(source,target) for source,target,_ in self.layout['edges']}
        paired={}
        for node in self.layout['nodes']:
            peer=modules.get(node.get('client'),{}).get('align_with')
            if peer is not None:
                paired[ids[peer]]=node['id']
                node.update(post_loop=peer,bypassed=(ids[peer],node['id']) not in linked)
        drawn=set()
        for source,target,_ in self.layout['edges']:
            if paired.get(source)==target:continue
            if source in paired and target[0]=='output':source=paired[source]
            drawn.add((source,target))
        self.layout['draw_edges']=sorted(drawn)
        self.canvas.set_size_request(self.layout['width'],self.layout['height'])
        self.update_monitor()
        self.update_buttons()
        self.update_source_bypass()
        self.place_cycles()
        description='\n'.join(source[1]+' → '+target[1] for source,target,_ in self.layout['edges']) or 'Nessun collegamento JACK'
        description+=''.join('\n'+node['label']+': senza collegamenti audio' for node in self.layout['nodes'] if not node['connected'])
        description+=''.join('\n'+node['label']+(' · Bypass' if node['bypassed'] else ' · Nel percorso audio')
                             for node in self.layout['nodes'] if 'bypassed' in node)
        self.get_accessible().set_description(description);self.queue_draw()
    def update_monitor(self):
        from button_size import compact_button
        from device_settings import monitor_enabled
        if not self.config.get('direct_pre_monitor'):return
        if self.monitor_button is None:
            button=self.monitor_button=compact_button(Gtk.ToggleButton(label='Attiva'))
            button.get_style_context().add_class('post-fx-compact')
            button.get_accessible().set_name('Monitor · Attiva')
            button.set_tooltip_text('Collega il segnale live alle uscite selezionate')
            button.connect('clicked',self.toggle_monitor)
            button.connect('focus-in-event',self.ensure_visible)
            self.actions.put(button,0,0);button.show()
        self.monitor_button.set_active(monitor_enabled())

    def toggle_monitor(self,button):
        from device_settings import monitor_enabled,save
        try:save(monitor_enabled=button.get_active())
        except OSError as exc:
            button.set_active(monitor_enabled())
            if hasattr(self,'notice'):self.notice('Routings · '+str(exc))

    def update_source_bypass(self):
        from button_size import compact_button
        from device_settings import bypassed_sources
        eligible=set(self.sources)-{client for client,module in self.modules.items() if 'loop_number' in module}
        active=bypassed_sources()
        nodes={node['client']:node for node in self.layout['nodes'] if node.get('client') in eligible}
        for client in self.bypass_buttons.keys()-nodes.keys():
            self.actions.remove(self.bypass_buttons.pop(client))
        for client,node in nodes.items():
            button=self.bypass_buttons.get(client)
            if button is None:
                button=compact_button(Gtk.ToggleButton(label='Bypass'))
                button.get_style_context().add_class('post-fx-compact')
                button.get_accessible().set_name(node['label']+' · Bypass')
                button.set_tooltip_text('Escludi '+node['label']+' dal mix')
                button.connect('clicked',self.toggle_source_bypass,client)
                button.connect('focus-in-event',self.ensure_visible)
                self.actions.put(button,0,0);button.show()
                self.bypass_buttons[client]=button
            button.set_active(client in active)
        self.place_buttons()

    def toggle_source_bypass(self,button,client):
        from device_settings import bypassed_sources,set_source_bypass
        active=bypassed_sources()
        if button.get_active()==(client in active):return
        try:set_source_bypass(client,button.get_active())
        except OSError as exc:
            button.set_active(client in active)
            if hasattr(self,'notice'):self.notice('Routings · '+str(exc))

    def update_buttons(self):
        endpoints=[node for node in self.layout['nodes'] if node.get('ports')]
        key=tuple((node['id'],node['label']) for node in endpoints)
        if key!=self.button_key:
            present={node['id'] for node in endpoints}
            for ident in set(self.buttons)-present:
                self.actions.remove(self.widgets.pop(ident));self.buttons.pop(ident);self.output_controls.pop(ident,None);self.pair_buttons.pop(ident,None)
            for node in endpoints:
                if node['id'] in self.buttons:continue
                button=Gtk.ToggleButton();button.get_style_context().add_class('routing-endpoint')
                from button_size import compact_button
                compact_button(button)
                label=Gtk.Label();label.set_line_wrap(True);label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
                if node['role']=='input':
                    label.set_lines(2);label.set_ellipsize(Pango.EllipsizeMode.END)
                label.set_justify(Gtk.Justification.CENTER);button.add(label)
                button.set_tooltip_text(('Ingresso' if node['role']=='input' else 'Uscita')+' JACK · '+' / '.join(node['ports']))
                button.connect('toggled',self.choose,node['id'])
                widget=button
                if node['role']=='output':
                    from output_control import OutputControl
                    widget=OutputControl(button,node['ports'],getattr(self,'notice',lambda _:None))
                    self.output_controls[node['id']]=widget
                else:
                    widget=Gtk.Box(spacing=3);widget.pack_start(button,True,True,0)
                    pair_button=Gtk.Button()
                    compact_button(pair_button)
                    pair_button.get_style_context().add_class('routing-endpoint')
                    pair_button.set_no_show_all(True)
                    pair_button.connect('clicked',self.change_input_pair,node['id'])
                    pair_button.connect('focus-in-event',self.ensure_visible)
                    widget.pack_start(pair_button,False,False,0)
                    self.pair_buttons[node['id']]=pair_button
                self.widgets[node['id']]=widget;self.actions.put(widget,0,0)
                button.connect('focus-in-event',self.ensure_visible)
                self.buttons[node['id']]=button
            self.actions.show_all();self.button_key=key
        self.syncing=True
        try:
            for node in endpoints:
                button=self.buttons[node['id']];button.set_active(node['selected'])
                text=('✓ ' if node['selected'] else '')+node['label']
                button.get_child().set_text(text)
                button.get_accessible().set_name(('Ingresso ' if node['role']=='input' else 'Uscita ')+node['label'])
                button.get_accessible().set_description(
                    'Attivo' if node['selected'] else
                    'Seleziona ingresso' if node['role']=='input' else 'Attiva uscita')
                pair_button=self.pair_buttons.get(node['id'])
                if pair_button is not None:
                    joined=len(node['ports'])==2
                    action='Separa' if joined else 'Unisci'
                    pair_button.set_label(action)
                    pair_button.set_tooltip_text('Separa in due ingressi mono' if joined else 'Unisci i canali 1 e 2 in stereo')
                    pair_button.set_visible(bool(node['input_pair']))
                style=button.get_style_context()
                if node['role']=='input' and tuple(node['ports'])==self.candidate:style.add_class('input-candidate')
                else:style.remove_class('input-candidate')
        finally:self.syncing=False
        self.place_buttons()
        self.update_levels()
    def update_levels(self):
        from output_level import read_state
        import device_settings
        state=read_state();prefs=device_settings.load()
        for control in self.output_controls.values():control.update(state,prefs)
    def ensure_visible(self,button,event):
        scroll=self.get_ancestor(Gtk.ScrolledWindow)
        if scroll is not None:
            x,y=button.translate_coordinates(self,0,0)
            for adjustment,start,size in ((scroll.get_hadjustment(),x,button.get_allocated_width()),
                                           (scroll.get_vadjustment(),y,button.get_allocated_height())):
                value=adjustment.get_value();page=adjustment.get_page_size()
                if start<value:adjustment.set_value(start)
                elif start+size>value+page:adjustment.set_value(start+size-page)
        return False
    def place_buttons(self):
        self.actions.set_size_request(self.layout['width'],self.layout['height'])
        visible={node.get('post_loop') for node in self.layout['nodes']}
        for client,controls in self.post_controls.items():controls.set_visible(client in visible)
        for node in self.layout['nodes']:
            widget=self.widgets.get(node['id'])
            if widget is not None:
                widget.set_size_request(node['width'],node['height'])
                self.actions.move(widget,int(node['x']),int(node['y']))
            controls=self.node_controls(node)
            if controls is not None:
                width=controls.get_preferred_width()[1]
                height=controls.get_preferred_height()[1]
                self.actions.move(controls,int(node['x']+node['width']-width-6),
                                  int(node['y']+(node['height']-height)/2))

    def node_controls(self,node):
        client=node.get('client')
        if client==MONITOR_CLIENT:return self.monitor_button
        return self.post_controls.get(node.get('post_loop')) or self.bypass_buttons.get(client)

    def attach_post_fx(self,controls):
        from post_fx import DRUMS
        for client,module in self.modules.items():
            number=DRUMS if client in self.sources else module.get('loop_number')
            if number in controls:
                self.post_owners[client]=controls[number]
                row=self.post_controls[client]=controls[number].routing_controls()
                self.actions.put(row,0,0)
                row.show_all()
                row.set_no_show_all(True)
                row.hide()
    def change_input_pair(self,button,ident):
        from tonelib_inputs import set_input_pair
        node=next(node for node in self.layout['nodes'] if node['id']==ident)
        try:
            ports=set_input_pair(self.ports,node['input_pair'],len(node['ports'])==1)
        except (OSError,ValueError) as exc:
            if hasattr(self,'notice'):self.notice('Routings · '+str(exc))
            return
        self.candidate=ports
        if self.on_select:self.on_select(dict(role='input',ports=ports))
        self.update(self.ports)
        target=self.buttons.get(('input','\n'.join(ports)))
        if target is not None:target.grab_focus()
    def choose(self,button,ident):
        if self.syncing:return
        from tonelib_inputs import select_endpoint
        node=next(node for node in self.layout['nodes'] if node['id']==ident)
        try:
            if node['role']=='output':
                select_endpoint(self.ports,'output',node['ports'],self.config,active=button.get_active())
            else:
                select_endpoint(self.ports,'input',node['ports'] if button.get_active() else [],self.config)
            if self.on_select:self.on_select(node)
        except (OSError,ValueError) as exc:
            if hasattr(self,'notice'):self.notice('Routings · '+str(exc))
        self.update(self.ports)
    def paint(self,widget,cr):
        model=self.layout;cr.set_source_rgb(.07,.12,.14);cr.paint()
        cr.select_font_face('Sans',0,1);cr.set_font_size(11)
        offset_y=max(0,(self.get_allocated_height()-model['height'])/2)
        offset_x=max(0,(self.get_allocated_width()-model['width'])/2)
        cr.translate(offset_x,offset_y)
        for column,text in model['headings'].items():
            cr.set_source_rgb(.68,.79,.81);cr.move_to(model['column_x'][column],24);cr.show_text(text)
        nodes={node['id']:node for node in model['nodes']}
        def path(points):
            # Orthogonal routes with small rounded elbows.
            cr.move_to(*points[0])
            for index,point in enumerate(points[1:-1],1):
                previous=points[index-1];following=points[index+1]
                dx=point[0]-previous[0];dy=point[1]-previous[1];length=abs(dx)+abs(dy)
                nx=following[0]-point[0];ny=following[1]-point[1];next_length=abs(nx)+abs(ny)
                radius=min(7,length/2,next_length/2)
                if not length or not next_length:cr.line_to(*point);continue
                start=(point[0]-dx/length*radius,point[1]-dy/length*radius)
                end=(point[0]+nx/next_length*radius,point[1]+ny/next_length*radius)
                cr.line_to(*start);cr.curve_to(start[0]+(point[0]-start[0])*.552,start[1]+(point[1]-start[1])*.552,
                                           end[0]+(point[0]-end[0])*.552,end[1]+(point[1]-end[1])*.552,*end)
            cr.line_to(*points[-1]);cr.stroke()
        incoming={};outgoing={}
        for source,target in model.get('draw_edges',()):
            incoming.setdefault(target,[]).append(source)
            outgoing.setdefault(source,[]).append(target)
        lanes={column:sorted(source for source in outgoing if nodes[source]['column']==column)
               for column in range(model['columns'])}
        cr.set_source_rgba(.25,.78,.69,.85);cr.set_line_width(1.4)
        output_groups={}
        for target,sources in incoming.items():
            if nodes[target]['role']=='output' and all(nodes[source]['column']<nodes[target]['column'] for source in sources):
                output_groups.setdefault(tuple(sources),[]).append(target)
        shared={target for targets in output_groups.values() if len(targets)>1 for target in targets}
        def arrow(x,y):
            cr.move_to(x,y);cr.line_to(x-6,y-3);cr.line_to(x-6,y+3);cr.close_path();cr.fill()

        for sources,targets in output_groups.items():
            if len(targets)<2:continue
            first=nodes[targets[0]];trunk=first['x']-22
            joins=[]
            for source in sources:
                src=nodes[source]
                x=src['x']+src['width'];y=src['y']+src['height']/2
                join=model['bypasses'].get((source,targets[0]),y)
                path([(x,y),(x+18,y),(x+18,join),(trunk,join)])
                joins.append(join)
            for target in targets:
                dst=nodes[target];x=dst['x'];y=dst['y']+dst['height']/2
                path([(trunk,y),(x,y)]);arrow(x,y)
                joins.append(y)
            path([(trunk,min(joins)),(trunk,max(joins))])

        for target,sources in incoming.items():
            if target in shared:continue
            dst=nodes[target];tx=dst['x'];ty=dst['y']+dst['height']/2
            trunk=tx-22;joins=[]
            for source in sources:
                src=nodes[source];column=src['column']
                x=src['x']+src['width'];y=src['y']+src['height']/2
                lane=x+18+lanes[column].index(source)*min(8,28/max(1,len(lanes[column])-1))
                if column>=dst['column']:
                    # Real feedback returns to a separate top inlet.
                    end=dst['x']+dst['width'];ey=dst['y']+10
                    path([(x,y),(lane,y),(lane,ey),(end,ey)])
                    cr.move_to(end,ey);cr.line_to(end+7,ey-4);cr.line_to(end+7,ey+4);cr.close_path();cr.fill()
                    continue
                bypass=model['bypasses'].get((source,target))
                join=bypass if bypass is not None else y if len(sources)>1 or len(outgoing[source])==1 else ty
                path([(x,y),(lane,y),(lane,join),(trunk,join)])
                joins.append(join)
            if joins:
                # One collector and one arrow for every destination, including stereo.
                cr.move_to(trunk,min(joins+[ty]));cr.line_to(trunk,max(joins+[ty]));cr.stroke()
                path([(trunk,ty),(tx,ty)])
                arrow(tx,ty)
        for node in model['nodes']:
            if node.get('ports'):continue
            x,y,w,h=(node[key] for key in ('x','y','width','height'))
            cr.set_source_rgb(.12,.2,.23);cr.rectangle(x,y,w,h);cr.fill_preserve()
            cr.set_source_rgb(.26,.72,.65) if node['role']=='internal' else cr.set_source_rgb(.36,.55,.59)
            if node.get('bypassed'):cr.set_source_rgb(.66,.58,.36)
            cr.set_dash([] if node['connected'] else [4,3])
            cr.set_line_width(1.3);cr.stroke();cr.set_dash([])
            cr.select_font_face('Sans',0,1);cr.set_font_size(11);cr.set_source_rgb(.94,.98,1)
            label=PangoCairo.create_layout(cr);label.set_text(node['label'],-1)
            label.set_font_description(Pango.FontDescription('Sans Bold 10'))
            inset=32 if node.get('client') in self.cycles else 8
            controls=self.node_controls(node)
            if 'bypassed' in node:
                middle=y+h/2
                cr.set_source_rgb(*((.95,.76,.36) if node['bypassed'] else (.32,.85,.71)))
                cr.set_line_width(1.6)
                cr.move_to(x+7,middle);cr.line_to(x+11,middle)
                if node['bypassed']:
                    cr.curve_to(x+13,middle-10,x+20,middle-10,x+22,middle)
                else:
                    cr.rectangle(x+11,middle-4,11,8)
                    cr.move_to(x+11,middle);cr.line_to(x+22,middle)
                cr.line_to(x+26,middle);cr.stroke()
                cr.set_source_rgb(.94,.98,1)
                inset=32
            label_width=w-inset-(controls.get_preferred_width()[1]+9 if controls else inset)
            label.set_width(int(max(1,label_width)*Pango.SCALE));label.set_wrap(Pango.WrapMode.WORD_CHAR)
            label.set_alignment(Pango.Alignment.LEFT if controls else Pango.Alignment.CENTER)
            _,text_height=label.get_pixel_size()
            cr.move_to(x+inset,y+(h-text_height)/2);PangoCairo.show_layout(cr,label)
        return False


class RoutingsButton(Gtk.ToggleButton):
    def __init__(self,status):
        super().__init__();self.status=status;self.process=None;self.timer=None;self.buffer=b'';self.closing=False;self.ports={}
        self.selection=None;self.selection_timer=None;self.select_context=lambda:None
        self.fit_on_snapshot=False;self.column_fit_pending=False
        self.set_size_request(108,STATUS_CONTROL_HEIGHT);self.set_valign(Gtk.Align.FILL);self.get_style_context().add_class('tuner-button')
        self.get_accessible().set_name('Routings · collegamenti interni ed esterni')
        face=Gtk.Box(spacing=6);face.set_halign(Gtk.Align.CENTER)
        face.pack_start(Gtk.Image.new_from_icon_name('network-wired-symbolic',Gtk.IconSize.BUTTON),False,False,0)
        face.pack_start(Gtk.Label(label='Routings'),False,False,0);self.add(face)
        self.popup=Gtk.Window(title='Routings');self.popup.set_resizable(True)
        self.popup.set_default_size(1100,650)
        self.popup.connect('delete-event',lambda *_:(self.close() or True))
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8);box.set_border_width(10);self.popup.add(box)
        self.scroll=Gtk.ScrolledWindow();self.scroll.set_policy(Gtk.PolicyType.AUTOMATIC,Gtk.PolicyType.AUTOMATIC)
        self.map=RoutingMap()
        self.map.notice=status.notify;self.map.on_select=self.endpoint_selected
        from app_resources import routing_clients,routing_modules
        self.map.internal=routing_clients();self.map.modules=routing_modules()
        from drums_config import AUDIO_CLIENT
        self.map.sources=(AUDIO_CLIENT,)
        self.scroll.add(self.map);box.pack_start(self.scroll,True,True,0)
        self.scroll.connect('size-allocate',self.fit_columns)
        self.chocolate_button=Gtk.Button(label='Controlla Routings con Chocolate')
        self.chocolate_button.set_halign(Gtk.Align.END)
        self.chocolate_button.set_no_show_all(True)
        self.chocolate_button.connect('clicked',lambda *_:self.select_context())
        box.pack_start(self.chocolate_button,False,False,0)
        self.connect('toggled',self.toggle);self.connect('destroy',lambda *_:self.shutdown());self.popup.connect('hide',lambda *_:self.close())
    def configure(self,config,runtime):
        from routing_selection import RoutingSelection
        self.map.config=config;self.selection=RoutingSelection(config,runtime)
        self.selection_timer=GLib.timeout_add(150,self.poll_selection)
    def bind_context(self,context,select):
        self.select_context=lambda:select(context)
        self.chocolate_button.show()
    def endpoint_selected(self,node):
        if node['role']=='input' and self.selection:
            self.selection.candidate=tuple(node['ports']);self.map.candidate=self.selection.candidate
    def set_context_active(self,active):
        if self.selection:self.selection.context_active=bool(active)
        self.chocolate_button.set_sensitive(not active)
    def poll_selection(self):
        try:
            if self.selection.poll():
                self.map.candidate=self.selection.candidate
                if self.ports:self.render()
        except (OSError,ValueError) as exc:self.status.notify('Routings · '+str(exc))
        return True
    def shutdown(self):
        self.close()
        if self.selection_timer:GLib.source_remove(self.selection_timer);self.selection_timer=None
        if self.selection:self.selection.close();self.selection=None
    def toggle(self,*_):
        if self.closing:return
        if not self.get_active():self.close();return
        self.scroll.set_min_content_width(240);self.scroll.set_min_content_height(140)
        self.map.update(self.ports);self.fit_popup();self.fit_on_snapshot=True
        self.buffer=b''
        try:
            self.process=subprocess.Popen([sys.executable,str(Path(__file__).with_name('routing_service.py'))],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            os.set_blocking(self.process.stdout.fileno(),False);self.timer=GLib.timeout_add(150,self.poll)
            self.popup.show_all();self.popup.present()
        except OSError as exc:self.status.notify('Routings · '+str(exc));self.close()
    def fit_columns(self,scroll,allocation):
        if not self.column_fit_pending:
            self.column_fit_pending=True
            GLib.idle_add(self.apply_column_fit)
    def apply_column_fit(self):
        self.column_fit_pending=False
        height=int(self.scroll.get_vadjustment().get_page_size())
        if self.popup.get_visible() and height>1 and self.map.height_budget!=height:
            self.map.height_budget=height
            self.map.update(self.ports)
        return False
    def fit_popup(self):
        from window_layout import content_geometry
        display=self.get_display()
        parent=self.get_toplevel().get_window()
        monitor=display.get_monitor_at_window(parent) if parent else display.get_primary_monitor()
        if monitor is None:monitor=display.get_monitor(0)
        area=monitor.get_workarea()
        controls_height=self.chocolate_button.get_preferred_height()[1]+8 if self.chocolate_button.get_visible() else 0
        self.map.height_budget=max(140,area.height-48-22-controls_height)
        self.map.update(self.ports)
        layout=self.map.layout
        desired=content_geometry(max(320,layout['width']+22),max(220,layout['height']+22+controls_height),
                                 (area.x,area.y,area.width,area.height))
        size=desired['width'],desired['height']
        self.popup.set_default_size(*size)
        self.popup.resize(*size)
        self.popup.move(desired['x'],desired['y'])
    def render(self):
        previous=frozenset(node['id'] for node in self.map.layout['nodes'])
        self.map.update(self.ports)
        if self.popup.get_visible() and previous!=frozenset(node['id'] for node in self.map.layout['nodes']):
            self.fit_popup()
    def poll(self):
        self.map.update_levels()
        try:
            while True:
                part=os.read(self.process.stdout.fileno(),65536)
                if not part:break
                self.buffer+=part
        except BlockingIOError:pass
        rows=self.buffer.split(b'\n');self.buffer=rows.pop()
        if rows:
            try:
                data=json.loads(rows[-1])
                if data.get('error'):self.status.notify('Routings · '+data['error']);self.close();return False
                previous_size=(self.map.layout['width'],self.map.layout['height'])
                self.ports=data['ports'];self.render()
                if self.fit_on_snapshot:
                    self.fit_on_snapshot=False
                    if previous_size!=(self.map.layout['width'],self.map.layout['height']):
                        self.fit_popup()
            except (ValueError,KeyError):self.status.notify('Routings · risposta non valida');self.close();return False
        if self.process.poll() is not None:self.status.notify('Routings · lettura JACK interrotta');self.close();return False
        return True
    def close(self):
        if self.closing:return
        self.closing=True
        if self.timer:GLib.source_remove(self.timer);self.timer=None
        if self.process:
            self.process.terminate()
            try:self.process.wait(timeout=.5)
            except subprocess.TimeoutExpired:self.process.kill();self.process.wait()
            self.process.stdout.close();self.process=None
        self.popup.hide();self.set_active(False);self.closing=False
