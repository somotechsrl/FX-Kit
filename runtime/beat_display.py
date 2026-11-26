"""A transport-driven beat display; no GUI timer advances the musical clock."""
import math
from gi.repository import Gtk


from transport_clock import beat_clock


class BeatDisplay(Gtk.DrawingArea):
    def __init__(self):
        super().__init__()
        self.set_size_request(168,56);self.set_valign(Gtk.Align.FILL)
        self.get_style_context().add_class('beat-display')
        self.clock=beat_clock(0,0,120,4)
        self.get_accessible().set_name('Avanzamento musicale: battuta e beat')
        self.connect('draw',self.paint)
    def update(self,clock):
        if clock==self.clock:return
        self.clock=clock
        description=('Trasporto fermo' if clock['bar'] is None else
                     f'Battuta {clock["bar"]} di {clock["bars"]}, beat {clock["beat"]} di {clock["meter"]} · '+
                     ('In riproduzione' if clock['running'] else 'Fermo o in pausa'))
        self.get_accessible().set_description(description);self.set_tooltip_text(description)
        self.queue_draw()
    def paint(self,widget,cr):
        width=self.get_allocated_width();height=self.get_allocated_height();clock=self.clock
        Gtk.render_background(self.get_style_context(),cr,0,0,width,height)
        Gtk.render_frame(self.get_style_context(),cr,0,0,width,height)
        cr.select_font_face('Sans',0,1);cr.set_font_size(8)
        cr.set_source_rgb(.65,.75,.8)
        cr.move_to(8,12);cr.show_text('BATTUTA')
        cr.move_to(width*.55,12);cr.show_text('BEAT')
        cr.select_font_face('Monospace',0,1)
        def number(text,x,available):
            cr.set_font_size(23)
            measured=cr.text_extents(text)[4]
            if measured>available:cr.set_font_size(23*available/measured)
            cr.set_source_rgb(.94,.98,1.) if clock['running'] else cr.set_source_rgb(.65,.75,.8)
            cr.move_to(x,height-21);cr.show_text(text)
        number('--' if clock['bar'] is None else f'{clock["bar"]:02d}/{clock["bars"]:02d}',8,width*.48-12)
        number('--' if clock['beat'] is None else f'{clock["beat"]}/{clock["meter"]}',width*.55,width*.45-8)
        count=clock['meter']*2;spacing=(width-20)/count
        active=((clock['beat'] or 1)-1)*2+int(clock['phase']>=.5)
        for division in range(count):
            x=10+spacing*(division+.5);y=height-11
            half=bool(division%2);radius=min(2 if half else 5,spacing*.34)
            lit=clock['running'] and clock['beat'] is not None and active==division
            color=(.96,.77,.29) if division==0 else (.2,.91,.74)
            intensity=.35+.65*max(0.,1-(clock['phase']*2%1)*2)
            if lit:
                cr.set_source_rgba(*color,.12);cr.arc(x,y,radius*1.7,0,2*math.pi);cr.fill()
            cr.set_source_rgba(*color,intensity if lit else .23);cr.arc(x,y,radius,0,2*math.pi);cr.fill()
            if not half:
                cr.select_font_face('Sans',0,1);cr.set_font_size(7)
                cr.set_source_rgb(.04,.14,.15) if lit else cr.set_source_rgb(.76,.85,.87)
                text=str(division//2+1);extent=cr.text_extents(text)
                cr.move_to(x-extent[4]/2,y+2.5);cr.show_text(text)
        cr.set_source_rgb(.18,.27,.3);cr.rectangle(8,height-4,width-16,2);cr.fill()
        cr.set_source_rgb(.2,.8,.69);cr.rectangle(8,height-4,(width-16)*clock['fraction'],2);cr.fill()
        return False
