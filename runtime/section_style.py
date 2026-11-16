"""Shared functional section colors, also applicable to an already running GUI."""
from gi.repository import Gtk, Gdk

_PROVIDER = None
CSS = b"""
        .module-frame {border:1px solid; border-left-width:3px; border-radius:6px; padding:3px;}
        .module-frame .module-title {font-size:10px; font-weight:bold; padding:0 2px 2px;}
        .module-drums {background:#203336; border-color:#6aabaa; color:#e9f1f1;}
        .module-mixer {background:#26313f; border-color:#819bb7; color:#e5ebf3;}
        .module-editor {background:#302e24; border-color:#c2a65b; color:#f5e8bd;}
        .module-looper {background:#30273b; border-color:#ad87c8; color:#f0e1fc;}

        .sonic-drums {background:#203336; color:#e9f1f1; border:1px solid #4c8588; font-size:11px;}
        .module-frame .sonic-drums {background:transparent; border:0;}
        .sonic-drums button, .sonic-drums combobox button.combo, .sonic-drums spinbutton, .sonic-drums spinbutton entry {min-height:22px; padding:0 5px; font-size:11px;}
        .sonic-drums button {min-width:0;min-height:0;padding:0 5px; background:#2b4144; color:#edf5f5; border-color:#496568;}
        .sonic-drums button:hover {background:#365558;}
        .sonic-drums button:checked {background:#286457; border-color:#79bfae;}
        .sonic-drums entry {min-width:0;min-height:0;padding:0 5px; background:#182b2e; color:#edf5f5; border-color:#496568;}
        .sonic-drums spinbutton {background:#182b2e; color:#edf5f5; border-color:#496568;}
        .sonic-drums menu {background:#2b4144; color:#edf5f5;}
        .sonic-drums scale trough {background:#14272a; border-color:#496568;}
        .sonic-drums scale highlight {background:#72b7b3;}
        .sonic-drums flowboxchild {padding:1px;}
        .sonic-drums .sonic-field-label {font-size:10px; color:#c4d9d9;}
        
        .sonic-mixer {background:#26313f; color:#e5ebf3; border:1px solid #536d87;}
        .module-frame .sonic-mixer {background:transparent; border:0;}
        .sonic-mixer frame {background:#2d3a4b; border-color:#4e6075; border-radius:3px;}
        .sonic-mixer frame > border {border-color:#4e6075;}
        .sonic-mixer button {color:#e5ebf3;}
        .sonic-mixer button:hover {background:#40536a;}
"""


def apply_section_style():
    global _PROVIDER
    if _PROVIDER is None:
        _PROVIDER = Gtk.CssProvider()
        _PROVIDER.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), _PROVIDER,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


class ModuleFrame(Gtk.Box):
    """Common border, title, padding and alignment for all four modules."""
    def __init__(self,title,kind,content):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        apply_section_style()
        self.get_style_context().add_class('module-frame')
        self.get_style_context().add_class('module-'+kind)
        self.title=Gtk.Label(label=title,xalign=0)
        self.title.get_style_context().add_class('module-title')
        self.pack_start(self.title,False,False,0)
        self.content=None;self.set_content(content)
    def set_content(self,content):
        if self.content is not None:self.remove(self.content)
        self.content=content;self.pack_start(content,True,True,0)
