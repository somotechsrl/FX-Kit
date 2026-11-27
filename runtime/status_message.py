"""A fixed status viewport; long messages remain readable by scrolling."""
import time
from gi.repository import Gtk
from button_size import STATUS_CONTROL_HEIGHT


class StatusMessage(Gtk.ScrolledWindow):
    def __init__(self,text=''):
        super().__init__()
        self.notice_until=0;self.output_issue=None
        self.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
        self.set_min_content_height(40);self.set_max_content_height(40)
        self.set_size_request(100,40)
        self.label=Gtk.Label(label=text,xalign=0,yalign=0)
        self.label.set_line_wrap(True);self.label.set_max_width_chars(28)
        self.label.set_selectable(True);self.add(self.label)
        from beat_display import BeatDisplay
        self.beats=BeatDisplay()
        from drums_activity import DrumsActivity
        self.activity=DrumsActivity();self.bar=None
    def do_get_preferred_width(self):return 120,120
    def set_text(self,text):
        if time.monotonic()>=self.notice_until:self.label.set_text(text)
    def notify(self,text,seconds=4):
        self.notice_until=time.monotonic()+seconds;self.label.set_text(text)
    def get_text(self):return self.label.get_text()
    def update_transport(self,clock,activity=None):
        self.beats.update(clock);self.activity.set_state(activity or ('playing' if clock['running'] else 'stopped'))
        from output_level import read_state
        issue=read_state().get('error')
        if issue and issue!=self.output_issue:self.notify('Uscite · '+issue)
        self.output_issue=issue


class ConnectionIndicators(Gtk.Box):
    """Equal-width connection controls filling the complete status-bar height."""
    def __init__(self):
        super().__init__(spacing=6,homogeneous=True)
        self.set_size_request(-1,STATUS_CONTROL_HEIGHT);self.set_valign(Gtk.Align.CENTER)
    def add(self,button):
        button.set_valign(Gtk.Align.FILL)
        self.pack_start(button,True,True,0)


def with_status_bar(content,status,indicators=None):
    """Keep the one shared operational status visible outside scrolling panels."""
    from section_style import apply_section_style
    apply_section_style()
    parent=status.get_parent()
    if parent is not None:parent.remove(status)
    status.get_accessible().set_name('Stato generale')
    status.label.set_max_width_chars(-1)
    status.set_hexpand(True)
    status.set_valign(Gtk.Align.CENTER)
    from tuner_popup import TunerButton
    from compact_fields import PanelAside,CompactFields
    from routing_popup import RoutingsButton
    instruments=CompactFields(spacing=8,row_spacing=8)
    status.routings=RoutingsButton(status);instruments.add(status.routings)
    status.tuner=TunerButton(status)
    instruments.add(status.tuner)
    instruments.add(status.activity)
    instruments.add(status.beats)
    status.control_heights=Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)
    for control in (status.routings,status.tuner,status.activity,status.beats):status.control_heights.add_widget(control)
    line=PanelAside(status,instruments,aside_width=500,min_main_width=120,spacing=8,aside_first=True)
    bar=Gtk.Box(orientation=Gtk.Orientation.VERTICAL);bar.get_style_context().add_class('global-status')
    status.bar=bar
    if indicators is not None:
        bar.pack_start(PanelAside(line,indicators,aside_width=320,min_main_width=480,spacing=8),False,False,0)
    else:bar.pack_start(line,False,False,0)
    shell=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4)
    shell.pack_start(content,True,True,0);shell.pack_start(bar,False,False,0)
    return shell
