"""Shared drum activity badge with shape and text equivalents for each state."""
import math
from gi.repository import Gtk


class DrumsActivity(Gtk.DrawingArea):
    def __init__(self):
        super().__init__();self.set_size_request(100,40);self.set_valign(Gtk.Align.FILL);self.state='stopped'
        self.get_style_context().add_class('drums-activity')
        self.connect('draw',self.paint);self.set_state('stopped')
    def set_state(self,state):
        self.state=state
        text={'playing':'Batteria in riproduzione','paused':'Batteria in pausa','starting':'Preparazione batteria','error':'Errore batteria','stopped':'Batteria ferma'}[state]
        self.get_accessible().set_name(text);self.set_tooltip_text(text);self.queue_draw()
    def paint(self,widget,cr):
        Gtk.render_background(self.get_style_context(),cr,0,0,self.get_allocated_width(),self.get_allocated_height())
        Gtk.render_frame(self.get_style_context(),cr,0,0,self.get_allocated_width(),self.get_allocated_height())
        cr.set_source_rgb(.75,.88,.87);cr.select_font_face('Sans',0,1);cr.set_font_size(8)
        cr.move_to(8,12);cr.show_text('BATTERIA')
        text={'playing':'Play','paused':'Pausa','starting':'Avvio','error':'Errore','stopped':'Ferma'}[self.state]
        cr.set_source_rgb(.94,.98,1.);cr.set_font_size(12)
        cr.move_to(43,self.get_allocated_height()/2+9);cr.show_text(text)
        cr.translate(6,(self.get_allocated_height()-40)/2+4)
        color=(.2,.86,.7) if self.state=='playing' else (.96,.77,.29) if self.state in ('paused','starting') else (.8,.39,.41) if self.state=='error' else (.57,.66,.71)
        cr.set_source_rgba(*color,.12);cr.arc(16,20,15,0,2*math.pi);cr.fill()
        cr.set_source_rgb(*color);cr.set_line_width(1.8);cr.set_line_cap(1)
        cr.move_to(7,17);cr.line_to(7,29);cr.curve_to(7,34,25,34,25,29);cr.line_to(25,17);cr.stroke()
        cr.save();cr.translate(16,17);cr.scale(9,3);cr.arc(0,0,1,0,2*math.pi);cr.restore();cr.stroke()
        for a,b,c,d in ((8,7,20,16),(24,7,12,16),(11,21,13,29),(21,21,19,29)):
            cr.move_to(a,b);cr.line_to(c,d);cr.stroke()
        cr.set_source_rgb(.94,.98,1.)
        if self.state=='playing':cr.move_to(25,29);cr.line_to(31,33);cr.line_to(25,37);cr.close_path();cr.fill()
        elif self.state in ('paused','starting'):
            for x in (24,29):cr.rectangle(x,29,2,8);cr.fill()
        else:cr.rectangle(24,29,7,7);cr.fill()
        return False
