"""Live port-level routing map, shared by every kit."""
import json,math,os,subprocess,sys
from pathlib import Path
from gi.repository import Gtk,GLib
from routing_model import routing_layout,visible_ports,focused_ports,port_group


class RoutingMap(Gtk.DrawingArea):
    def __init__(self):
        super().__init__();self.layout=routing_layout({});self.connect('draw',self.paint)
        self.get_accessible().set_name('Mappa dei collegamenti audio e MIDI')
    def update(self,ports):
        self.layout=routing_layout(ports);self.set_size_request(self.layout['width'],self.layout['height'])
        description='\n'.join(source+' → '+target for source,target in self.layout['edges']) or 'Nessun collegamento JACK'
        self.get_accessible().set_description(description);self.queue_draw()
    def paint(self,widget,cr):
        model=self.layout;cr.set_source_rgb(.07,.12,.14);cr.paint()
        cr.select_font_face('Sans',0,1);cr.set_font_size(11)
        for column,text in enumerate(('INGRESSI','ELABORAZIONE / APPLICAZIONI','USCITE')):
            cr.set_source_rgb(.68,.79,.81);cr.move_to(16+column*((model['width']-252)/3+110),22);cr.show_text(text)
        audio={row['name']:row.get('audio') for node in model['nodes'] for row in node['ports']}
        for source,target in model['edges']:
            x,y=model['anchors'][source];tx,ty=model['anchors'][target]
            color=(.2,.83,.72) if audio[source] else (.94,.74,.3)
            cr.set_source_rgba(*color,.55);cr.set_line_width(1.4)
            cr.set_dash([] if audio[source] else [5,3])
            bend=max(40,abs(tx-x)*.45)
            cr.move_to(x,y);cr.curve_to(x+bend,y,tx-bend,ty,tx,ty);cr.stroke();cr.set_dash([])
            cr.move_to(tx,ty);cr.line_to(tx-7,ty-4);cr.line_to(tx-7,ty+4);cr.close_path();cr.fill()
        for node in model['nodes']:
            x,y,w,h=(node[key] for key in ('x','y','width','height'))
            cr.set_source_rgb(.12,.2,.23);cr.rectangle(x,y,w,h);cr.fill_preserve();cr.set_source_rgb(.36,.55,.59);cr.set_line_width(1);cr.stroke()
            cr.set_source_rgb(.2,.31,.34);cr.rectangle(x,y,w,28);cr.fill()
            cr.select_font_face('Sans',0,1);cr.set_font_size(11);cr.set_source_rgb(.94,.98,1);cr.move_to(x+10,y+18);cr.show_text(node['name'])
            cr.select_font_face('Monospace',0,0);cr.set_font_size(10)
            for row in node['ports']:
                ax,ay=model['anchors'][row['name']];output=row.get('output')
                cr.set_source_rgb(*((.2,.83,.72) if row.get('audio') else (.94,.74,.3)))
                if row.get('audio'):cr.arc(ax,ay,3,0,math.tau);cr.fill()
                else:cr.rectangle(ax-3,ay-3,6,6);cr.fill()
                text=row['label']+(' →' if output else '')
                cr.move_to(x+10,ay+3);cr.show_text(text)
        return False


class RoutingsButton(Gtk.ToggleButton):
    def __init__(self,status):
        super().__init__();self.status=status;self.process=None;self.timer=None;self.buffer=b'';self.closing=False;self.ports={};self.groups=None;self.updating=False
        self.set_size_request(108,56);self.set_valign(Gtk.Align.FILL);self.get_style_context().add_class('tuner-button')
        self.get_accessible().set_name('Routings · collegamenti interni ed esterni')
        face=Gtk.Box(spacing=6);face.set_halign(Gtk.Align.CENTER)
        face.pack_start(Gtk.Image.new_from_icon_name('network-wired-symbolic',Gtk.IconSize.BUTTON),False,False,0)
        face.pack_start(Gtk.Label(label='Routings'),False,False,0);self.add(face)
        self.popup=Gtk.Popover.new(self);self.popup.set_position(Gtk.PositionType.TOP)
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8);box.set_border_width(10);self.popup.add(box)
        title=Gtk.Label(label='ROUTINGS · JACK',xalign=0);box.pack_start(title,False,False,0)
        filters=Gtk.Box(spacing=8);self.kind=Gtk.ComboBoxText()
        for ident,text in (('audio','Audio'),('midi','MIDI'),('all','Audio + MIDI')):self.kind.append(ident,text)
        self.kind.set_active_id('audio');self.kind.get_accessible().set_name('Tipo di collegamenti')
        self.free=Gtk.CheckButton(label='Porte libere');filters.pack_start(self.kind,False,False,0);filters.pack_start(self.free,False,False,0)
        box.pack_start(filters,False,False,0)
        self.kind.connect('changed',lambda *_:self.render());self.free.connect('toggled',lambda *_:self.render())
        from compact_fields import compact_selector
        self.focus=compact_selector('Blocco da esplorare',chars=22);self.focus.append('','Tutti i blocchi');self.focus.set_active_id('')
        self.focus.connect('changed',lambda *_:self.render());box.pack_start(self.focus,False,False,0)
        self.scroll=Gtk.ScrolledWindow();self.scroll.set_policy(Gtk.PolicyType.AUTOMATIC,Gtk.PolicyType.AUTOMATIC)
        self.map=RoutingMap();self.scroll.add(self.map);box.pack_start(self.scroll,True,True,0)
        legend=Gtk.Label(label='● Audio —   ■ MIDI - -   → Direzione del segnale',xalign=0);legend.set_line_wrap(True);legend.set_max_width_chars(36)
        box.pack_start(legend,False,False,0)
        self.connect('toggled',self.toggle);self.connect('destroy',lambda *_:self.close());self.popup.connect('closed',lambda *_:self.close())
    def toggle(self,*_):
        if self.closing:return
        if not self.get_active():self.close();return
        top=self.get_toplevel();width=max(240,min(920,top.get_allocated_width()-72));height=max(140,min(480,top.get_allocated_height()-200))
        self.scroll.set_min_content_width(width);self.scroll.set_max_content_width(width)
        self.scroll.set_min_content_height(height);self.scroll.set_max_content_height(height)
        self.scroll.set_propagate_natural_width(False);self.scroll.set_propagate_natural_height(False)
        self.scroll.set_size_request(width,height);self.map.update({});self.buffer=b''
        try:
            self.process=subprocess.Popen([sys.executable,str(Path(__file__).with_name('routing_service.py'))],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            os.set_blocking(self.process.stdout.fileno(),False);self.timer=GLib.timeout_add(150,self.poll)
            self.popup.show_all();self.popup.popup()
        except OSError as exc:self.status.notify('Routings · '+str(exc));self.close()
    def render(self):
        if self.updating:return
        ports=visible_ports(self.ports,self.kind.get_active_id(),self.free.get_active())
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
        self.popup.popdown();self.set_active(False);self.closing=False
