"""Live port-level routing map, shared by every kit."""
import json,os,subprocess,sys
from pathlib import Path
from gi.repository import Gtk,GLib
from routing_model import routing_layout,visible_ports,focused_ports,port_group,boundary_ports


class RoutingMap(Gtk.DrawingArea):
    def __init__(self):
        super().__init__();self.internal={};self.layout=routing_layout({});self.connect('draw',self.paint)
        self.get_accessible().set_name('Mappa dei collegamenti audio e MIDI')
    def update(self,ports):
        self.layout=routing_layout(ports,self.internal);self.set_size_request(self.layout['width'],self.layout['height'])
        description='\n'.join(source[1]+' → '+target[1] for source,target,_ in self.layout['edges']) or 'Nessun collegamento JACK'
        self.get_accessible().set_description(description);self.queue_draw()
    def paint(self,widget,cr):
        model=self.layout;cr.set_source_rgb(.07,.12,.14);cr.paint()
        cr.select_font_face('Sans',0,1);cr.set_font_size(11)
        for column,text in enumerate(('SORGENTI','INTERNO APP','ESTERNO')):
            cr.set_source_rgb(.68,.79,.81);cr.move_to(18+column*(model['column_width']+110),24);cr.show_text(text)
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
        buses={}
        for source,target,audio in model['edges']:buses.setdefault((source,audio),[]).append(target)
        lanes={column:sorted({source for source,_ in buses if source[0]==column}) for column in range(3)}
        for (source,audio),targets in buses.items():
            src=nodes[source];x=src['x']+src['width'];y=src['y']+(30 if source[0]==1 else 22)
            color=(.2,.83,.72) if audio else (.94,.74,.3)
            cr.set_source_rgba(*color,.75);cr.set_line_width(1.6);cr.set_dash([] if audio else [5,3])
            lane=x+18+lanes[source[0]].index(source)*min(9,60/max(1,len(lanes[source[0]])-1))
            if len(targets)>1:
                cr.move_to(x,y);cr.line_to(lane,y);cr.stroke()
            for target in targets:
                dst=nodes[target];same=source[0]>=target[0]
                tx=dst['x']+dst['width'] if same else dst['x'];ty=dst['y']+(14 if same else 22)
                path([(x,y),(lane,y),(lane,ty),(tx,ty)])
                cr.set_dash([]);sign=1 if same else -1
                cr.move_to(tx,ty);cr.line_to(tx+sign*7,ty-4);cr.line_to(tx+sign*7,ty+4);cr.close_path();cr.fill()
                if len(targets)>1:
                    cr.rectangle(lane-2,ty-2,4,4);cr.fill()
                cr.set_dash([] if audio else [5,3])
        cr.set_dash([])
        for node in model['nodes']:
            x,y,w,h=(node[key] for key in ('x','y','width','height'))
            cr.set_source_rgb(.12,.2,.23);cr.rectangle(x,y,w,h);cr.fill_preserve()
            cr.set_source_rgb(.26,.72,.65) if node['column']==1 else cr.set_source_rgb(.36,.55,.59)
            cr.set_line_width(1.3);cr.stroke()
            cr.select_font_face('Sans',0,1);cr.set_font_size(11);cr.set_source_rgb(.94,.98,1)
            extent=cr.text_extents(node['label']);cr.move_to(x+(w-extent[4])/2,y+26);cr.show_text(node['label'])
        return False


class RoutingsButton(Gtk.ToggleButton):
    def __init__(self,status):
        super().__init__();self.status=status;self.process=None;self.timer=None;self.buffer=b'';self.closing=False;self.ports={};self.groups=None;self.updating=False
        self.set_size_request(108,56);self.set_valign(Gtk.Align.FILL);self.get_style_context().add_class('tuner-button')
        self.get_accessible().set_name('Routings · collegamenti interni ed esterni')
        face=Gtk.Box(spacing=6);face.set_halign(Gtk.Align.CENTER)
        face.pack_start(Gtk.Image.new_from_icon_name('network-wired-symbolic',Gtk.IconSize.BUTTON),False,False,0)
        face.pack_start(Gtk.Label(label='Routings'),False,False,0);self.add(face)
        self.popup=Gtk.Window(title='Routings');self.popup.set_resizable(True)
        self.popup.set_default_size(1100,650)
        self.popup.connect('delete-event',lambda *_:(self.close() or True))
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8);box.set_border_width(10);self.popup.add(box)
        title=Gtk.Label(label='FLUSSI DEL KIT',xalign=0);box.pack_start(title,False,False,0)
        filters=Gtk.Box(spacing=8);self.kind=Gtk.ComboBoxText()
        for ident,text in (('audio','Audio'),('midi','MIDI'),('all','Audio + MIDI')):self.kind.append(ident,text)
        self.kind.set_active_id('audio');self.kind.get_accessible().set_name('Tipo di collegamenti')
        self.free=Gtk.CheckButton(label='Blocchi inattivi');filters.pack_start(self.kind,False,False,0);filters.pack_start(self.free,False,False,0)
        box.pack_start(filters,False,False,0)
        self.kind.connect('changed',lambda *_:self.render());self.free.connect('toggled',lambda *_:self.render())
        from compact_fields import compact_selector
        self.focus=compact_selector('Blocco da esplorare',chars=22);self.focus.append('','Tutti i blocchi');self.focus.set_active_id('')
        self.focus.connect('changed',lambda *_:self.render());box.pack_start(self.focus,False,False,0)
        self.scroll=Gtk.ScrolledWindow();self.scroll.set_policy(Gtk.PolicyType.AUTOMATIC,Gtk.PolicyType.AUTOMATIC)
        self.map=RoutingMap()
        from app_resources import routing_clients
        self.map.internal=routing_clients();self.scroll.add(self.map);box.pack_start(self.scroll,True,True,0)
        legend=Gtk.Label(label='● Audio —   ■ MIDI - -   → Direzione del segnale',xalign=0);legend.set_line_wrap(True);legend.set_max_width_chars(36)
        box.pack_start(legend,False,False,0)
        self.connect('toggled',self.toggle);self.connect('destroy',lambda *_:self.close());self.popup.connect('hide',lambda *_:self.close())
    def toggle(self,*_):
        if self.closing:return
        if not self.get_active():self.close();return
        top=self.get_toplevel();self.popup.set_default_size(min(1180,max(320,top.get_allocated_width()-32)),650)
        self.scroll.set_min_content_width(240);self.scroll.set_min_content_height(140)
        self.map.update({});self.buffer=b''
        try:
            self.process=subprocess.Popen([sys.executable,str(Path(__file__).with_name('routing_service.py'))],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            os.set_blocking(self.process.stdout.fileno(),False);self.timer=GLib.timeout_add(150,self.poll)
            self.popup.show_all();self.popup.present()
        except OSError as exc:self.status.notify('Routings · '+str(exc));self.close()
    def render(self):
        if self.updating:return
        ports=boundary_ports(visible_ports(self.ports,self.kind.get_active_id(),self.free.get_active()),self.map.internal)
        groups=sorted({port_group(name)[0] for name in ports})
        if groups!=self.groups:
            selected=self.focus.get_active_id();self.updating=True;self.focus.remove_all();self.focus.append('','Tutti i blocchi')
            for name in groups:self.focus.append(name,name)
            self.focus.set_active_id(selected if selected in groups else '');self.groups=groups;self.updating=False
        selected=self.focus.get_active_id();self.focus.set_tooltip_text(selected or 'Tutti i blocchi · scegli un blocco per vedere i suoi collegamenti diretti')
        self.map.update(focused_ports(ports,selected))
    def poll(self):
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
                self.ports=data['ports'];self.render()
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
