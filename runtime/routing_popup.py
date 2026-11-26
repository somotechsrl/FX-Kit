"""Live audio signal flow, shared by every kit."""
import json,os,subprocess,sys
from pathlib import Path
import gi
gi.require_version('PangoCairo','1.0')
from gi.repository import Gtk,GLib,Pango,PangoCairo
from routing_model import routing_layout


class RoutingMap(Gtk.DrawingArea):
    def __init__(self):
        super().__init__();self.internal={};self.sources=();self.layout=routing_layout({});self.connect('draw',self.paint)
        self.get_accessible().set_name('Flussi audio da sinistra a destra')
    def update(self,ports):
        from tonelib_inputs import capture_sources
        self.layout=routing_layout(ports,self.internal,self.sources,inputs=capture_sources(ports));self.set_size_request(self.layout['width'],self.layout['height'])
        description='\n'.join(source[1]+' → '+target[1] for source,target,_ in self.layout['edges']) or 'Nessun collegamento JACK'
        description+=''.join('\n'+node['label']+': senza collegamenti audio' for node in self.layout['nodes'] if not node['connected'])
        self.get_accessible().set_description(description);self.queue_draw()
    def paint(self,widget,cr):
        model=self.layout;cr.set_source_rgb(.07,.12,.14);cr.paint()
        cr.select_font_face('Sans',0,1);cr.set_font_size(11)
        offset_y=max(0,(self.get_allocated_height()-model['height'])/2)
        offset_x=max(0,(self.get_allocated_width()-model['width'])/2)
        cr.translate(offset_x,offset_y)
        for column,text in ((0,'ENTRATE'),(model['columns']-1,'USCITE')):
            cr.set_source_rgb(.68,.79,.81);cr.move_to(18+column*(model['column_width']+74),24);cr.show_text(text)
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
        for source,target,_ in model['edges']:
            incoming.setdefault(target,[]).append(source)
            outgoing.setdefault(source,[]).append(target)
        lanes={column:sorted(source for source in outgoing if nodes[source]['column']==column)
               for column in range(model['columns'])}
        cr.set_source_rgba(.2,.83,.72,.8);cr.set_line_width(1.6)
        for target,sources in incoming.items():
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
                cr.move_to(tx,ty);cr.line_to(tx-7,ty-4);cr.line_to(tx-7,ty+4);cr.close_path();cr.fill()
        for node in model['nodes']:
            x,y,w,h=(node[key] for key in ('x','y','width','height'))
            cr.set_source_rgb(.12,.2,.23);cr.rectangle(x,y,w,h);cr.fill_preserve()
            cr.set_source_rgb(.26,.72,.65) if node['role']=='internal' else cr.set_source_rgb(.36,.55,.59)
            cr.set_dash([] if node['connected'] else [4,3])
            cr.set_line_width(1.3);cr.stroke();cr.set_dash([])
            cr.select_font_face('Sans',0,1);cr.set_font_size(11);cr.set_source_rgb(.94,.98,1)
            label=PangoCairo.create_layout(cr);label.set_text(node['label'],-1)
            label.set_font_description(Pango.FontDescription('Sans Bold 10'))
            label.set_width(int((w-16)*Pango.SCALE));label.set_wrap(Pango.WrapMode.WORD_CHAR)
            label.set_alignment(Pango.Alignment.CENTER)
            _,text_height=label.get_pixel_size()
            cr.move_to(x+8,y+(h-text_height)/2);PangoCairo.show_layout(cr,label)
        return False


class RoutingsButton(Gtk.ToggleButton):
    def __init__(self,status):
        super().__init__();self.status=status;self.process=None;self.timer=None;self.buffer=b'';self.closing=False;self.ports={}
        self.set_size_request(108,56);self.set_valign(Gtk.Align.FILL);self.get_style_context().add_class('tuner-button')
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
        from app_resources import routing_clients
        self.map.internal=routing_clients()
        from drums_config import AUDIO_CLIENT
        self.map.sources=(AUDIO_CLIENT,)
        self.scroll.add(self.map);box.pack_start(self.scroll,True,True,0)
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
        self.map.update(self.ports)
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
