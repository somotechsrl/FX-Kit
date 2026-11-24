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
        .module-looper.looper-instance-1 {border-color:#168e81; background:#203532;}
        .module-looper.looper-instance-2 {border-color:#c79b39; background:#363122;}
        .module-looper.looper-instance-3 {border-color:#cb6468; background:#38282c;}
        .module-looper.looper-instance-4 {border-color:#819bb7; background:#26313f;}
        .module-frame.looper-selected {box-shadow:inset 0 0 0 2px #f0e1fc;}
        .module-frame button.context-title {min-height:0;min-width:0;padding:0 2px;border:0;background:transparent;color:inherit;box-shadow:none;}


        .looper-bank {border:1px solid #70858f; border-radius:7px; padding:5px; background:#20282d;}
        .looper-guide {border:1px solid #516674; border-radius:5px; padding:4px 6px; background:#26313b; font-size:11px;}
        .looper-guide label {color:#edf2f5;}
        .looper-guide flowboxchild {padding:0;}
        .looper-caption {border:0; border-radius:2px; padding:1px 3px; font-size:10px; opacity:.7;}

        .compact-looper label, .compact-looper progressbar {color:#f0e1fc; text-shadow:none; min-width:0;}
        .compact-looper button {min-width:0; min-height:26px; padding:0 6px; font-size:11px; color:#f0e1fc; background:#3b3444; border-color:#776686;}
        .looper-grid flowboxchild, .compact-looper flowboxchild {padding:0;}
        .compact-looper scale {min-height:18px; padding:0 6px;}
        .compact-looper scale slider {min-width:12px; min-height:12px; margin:-4px;}
        .compact-looper scale trough {min-height:4px;}
        .compact-looper button:checked {background:#7a5b26; border-color:#c79b39;}
        .compact-looper button:hover {background:#51435e;}
        .compact-looper button:disabled {color:#b2a4bc; background:#302a37;}
        .compact-looper button.looper-rec, .looper-caption.looper-rec {background:#60323b; border-color:#cb6468;}
        .compact-looper button.looper-rec:hover {background:#98434f;}
        .compact-looper button.looper-rec.recording {background:#60323b; box-shadow:inset 0 0 0 1px #f5bdc1;}
        .compact-looper button.looper-dub, .looper-caption.looper-dub {background:#5a4725; border-color:#c79b39;}
        .compact-looper button.looper-dub:hover {background:#88672b;}
        .compact-looper button.looper-dub:checked {background:#5a4725; box-shadow:inset 0 0 0 1px #e8c36e;}
        .compact-looper button.looper-transport, .looper-caption.looper-transport {background:#23524b; border-color:#168e81;}
        .compact-looper button.looper-transport:hover {background:#2a7468;}
        .compact-looper button.looper-clear, .looper-caption.looper-clear {background:#493039; border-color:#cb6468;}
        .compact-looper button.looper-clear:hover {background:#7c3c49;}
        .compact-looper button.looper-undo, .compact-looper button.looper-select, .looper-caption.looper-undo, .looper-caption.looper-select {background:#35434e; border-color:#84959c;}
        .compact-looper button:disabled {opacity:.5;}
        .compact-looper progressbar, .sonic-mixer progressbar { -GtkProgressBar-min-horizontal-bar-width: 0; }
        .compact-looper progressbar trough {min-width:0; min-height:10px;}
        .compact-looper progressbar progress {min-width:0;}
        .module-frame.master-loop {background:linear-gradient(to bottom,#343044,#282b38); border-color:#a995ce;}
        .sonic-drums {background:#203336; color:#e9f1f1; border:1px solid #4c8588; font-size:11px;}
        .module-frame .sonic-drums {background:transparent; border:0;}
        .sonic-drums button, .sonic-drums combobox button.combo {min-height:26px; padding:0 6px; font-size:11px;}
        .sonic-drums spinbutton {min-height:0; padding:0; font-size:11px;}
        .sonic-drums spinbutton entry {min-height:26px; padding:0 6px; margin:0; border:0; font-size:11px;}
        .sonic-drums scale {min-height:26px; padding:0 6px;}
        .sonic-drums scale slider {min-width:14px; min-height:14px; margin:-5px;}
        .sonic-drums scale trough {min-height:4px;}
        .sonic-drums button {min-width:0;padding:0 6px; background:#2b4144; color:#edf5f5; border-color:#496568;}
        .sonic-drums button:hover {background:#365558;}
        .sonic-drums button:checked {background:#286457; border-color:#79bfae;}
        .sonic-drums entry {min-width:0;min-height:0;padding:0 6px; background:#182b2e; color:#edf5f5; border-color:#496568;}
        .sonic-drums spinbutton {background:#182b2e; color:#edf5f5; border-color:#496568;}
        .sonic-drums menu {background:#2b4144; color:#edf5f5;}
        .sonic-drums scale trough {background:#14272a; border-color:#496568;}
        .sonic-drums scale highlight {background:#72b7b3;}
        .sonic-drums flowboxchild {padding:1px;}
        .sonic-drums .sonic-field-label {font-size:10px; color:#c4d9d9;}
        
        .module-frame button.transport-play {background:#23524b; border-color:#168e81; color:#edf5f5;}
        .module-frame button.transport-pause {background:#5a4725; border-color:#c79b39; color:#edf5f5;}
        .module-frame button.transport-stop {background:#60323b; border-color:#cb6468; color:#edf5f5;}
        .module-frame button.context-switch {background:#35434e; border-color:#84959c; color:#edf5f5;}
        .module-frame button.transport-play:hover {background:#2a7468;}
        .module-frame button.transport-pause:hover {background:#88672b;}
        .module-frame button.transport-stop:hover {background:#98434f;}
        .module-frame button.context-switch:hover {background:#516674;}
        .module-frame button.transport-play:disabled, .module-frame button.transport-pause:disabled,
        .module-frame button.transport-stop:disabled, .module-frame button.context-switch:disabled {opacity:.5;}
        .module-frame .effect-controls button {min-height:26px;min-width:0;padding:0 6px;font-size:11px;}
        .module-frame .effect-controls label {font-size:11px;}
        .effect-controller .effect-chain-card > border {border:2px solid #796746;border-radius:5px;}
        .effect-controller .effect-chain-card.selected > border {border-color:#f0ce76;}
        .effect-controller .effect-chain-card.selected {background:#48402a;}
        .effect-controller list row {min-height:26px;padding:0 6px;}
        .effect-controller list row:selected {background:#4c432b;}
        .module-editor spinbutton {min-height:0;padding:0;font-size:11px;}
        .module-editor spinbutton entry {min-height:26px;padding:0 6px;border:0;}
        .module-editor combobox button {min-height:26px;padding:0 6px;font-size:11px;}
        .module-frame button.context-select {min-height:26px;padding:0 6px;font-size:11px;color:#f0e1fc;background:#35434e;border:1px solid #84959c;}
        .module-frame button.context-select:hover {background:#516674;}
        .module-editor .editor-guide {background:#353121;border-color:#796746;}
        .module-frame .effect-controller button {min-height:26px;padding:0 6px;}
        .module-frame .sonic-field-label {font-size:10px;}

        .sonic-mixer {background:#26313f; color:#e5ebf3; border:1px solid #536d87;}
        .module-frame .sonic-mixer {background:transparent; border:0;}
        .sonic-mixer frame {background:#2d3a4b; border-color:#4e6075; border-radius:3px;}
        .sonic-mixer frame > border {border-color:#4e6075;}
        .sonic-mixer button {color:#e5ebf3;}
        .sonic-mixer button:hover {background:#40536a;}
        .module-frame .section-detail {font-size:12px;font-weight:bold;color:#f0ce76;}
        .module-frame button.standard-toggle, .sonic-drums button.standard-toggle,
        .sonic-mixer button.standard-toggle {min-width:52px;min-height:26px;padding:0 6px;font-size:11px;}

"""


def apply_section_style():
    global _PROVIDER
    if _PROVIDER is None:
        _PROVIDER = Gtk.CssProvider()
        _PROVIDER.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), _PROVIDER,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def context_title(text):
    button=Gtk.Button(label=text);button.set_halign(Gtk.Align.START)
    button.get_style_context().add_class('context-select');button.get_child().set_width_chars(20)
    return button


class ModuleFrame(Gtk.Box):
    """Common border, title, padding and alignment for all four modules."""
    def __init__(self,title,kind,content):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        apply_section_style()
        self.get_style_context().add_class('module-frame')
        self.get_style_context().add_class('module-'+kind)
        self.title=context_title(title)
        self.heading=Gtk.Box(spacing=8)
        self.heading.pack_start(self.title,False,False,0)
        self.pack_start(self.heading,False,False,0)
        self.content=None;self.set_content(content)
    def set_heading_detail(self,widget):
        parent=widget.get_parent()
        if parent is not None:parent.remove(widget)
        widget.set_halign(Gtk.Align.END)
        widget.get_style_context().add_class('section-detail')
        self.heading.pack_end(widget,False,False,0)
        widget.show()
    def bind_context(self,context,select):
        self.title.connect('clicked',lambda _:select(context));self.context_button=self.title
        self.title.set_tooltip_text('Chocolate D · seleziona questo contesto')

    def set_content(self,content):
        if self.content is not None:self.remove(self.content)
        self.content=content;self.pack_start(content,True,True,0)


def highlight_context(frame,selected):
    if frame.content is not None and hasattr(frame.content,'set_context_active'):frame.content.set_context_active(selected)
    style=frame.get_style_context()
    style.add_class('looper-selected') if selected else style.remove_class('looper-selected')
