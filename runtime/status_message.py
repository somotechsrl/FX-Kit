"""A fixed status viewport; long messages remain readable by scrolling."""
from gi.repository import Gtk


class StatusMessage(Gtk.ScrolledWindow):
    def __init__(self,text=''):
        super().__init__()
        self.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
        self.set_min_content_height(40);self.set_max_content_height(40)
        self.set_size_request(100,40)
        self.label=Gtk.Label(label=text,xalign=0,yalign=0)
        self.label.set_line_wrap(True);self.label.set_max_width_chars(28)
        self.label.set_selectable(True);self.add(self.label)
    def set_text(self,text):self.label.set_text(text)
    def get_text(self):return self.label.get_text()
