"""Shared functional section colors, also applicable to an already running GUI."""
from gi.repository import Gtk, Gdk, Pango

_PROVIDER = None
CSS = b"""
        button {min-height:26px;min-width:0;padding:0 6px;font-size:11px;background:#35434e;color:#edf5f5;border-color:#84959c;}
        button.compact-action {min-height:26px;padding:0 6px;}
        entry {min-height:26px;padding:0 6px;font-size:11px;background:#1b292f;color:#edf5f5;border-color:#52666f;}
        combobox button {min-height:26px;padding:0 6px;background:#26383f;color:#edf5f5;border-color:#52666f;}
        spinbutton {min-height:0;padding:0;}
        spinbutton entry {min-height:26px;padding:0 6px;}
        .effect-controls button {min-height:26px;padding:0 6px;font-size:11px;}
        .tsma-meter {font-size:10px;color:#edf5f5;}
        .tsma-meter trough {min-width:0;min-height:8px;background:#20272b;border:0;border-radius:2px;}
        .tsma-meter progress {min-height:8px;border:0;border-radius:2px;}
        .tsma-vu progress {background:linear-gradient(to right,#207943,#43b964);}
        .tsma-vu.warn progress {background:#c29528;}
        .tsma-vu.clip progress {background:#d64a43;}

        .module-frame {border:1px solid; border-left-width:3px; border-radius:6px; padding:6px;}
        .module-frame .module-title {font-size:10px; font-weight:bold; padding:0 2px 2px;}
        .module-drums, .global-status .drums-activity {background:#203336; border-color:#6aabaa; color:#e9f1f1;}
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
        .global-status {margin:0 6px 6px;padding:4px 6px;border:1px solid #516674;border-radius:5px;background:#26313b;color:#edf2f5;font-size:11px;}
        .global-status .beat-display {background:#142229;border:1px solid #516674;border-radius:4px;}
        .global-status .drums-activity {border-width:1px;border-style:solid;border-radius:5px;}
        .global-status scrolledwindow {border:0;background:transparent;}
        .global-status button.tuner-button {min-width:0;min-height:0;padding:0 8px;border:1px solid #168e81;border-radius:5px;background:#203d3b;color:#edf5f5;font-weight:bold;}
        .global-status button.tuner-button:checked {background:#235b50;border-color:#48d8b7;box-shadow:inset 0 0 0 1px #48d8b7;}
        .tuner-caption {font-size:10px;font-weight:bold;}
        .global-status button.connection-indicator {min-width:0;min-height:26px;padding:0 6px;font-size:11px;background:#35434e;border-color:#84959c;color:#edf5f5;}
        .global-status button.connection-indicator.effect-on {background:#23524b;border-color:#168e81;}
        .global-status button.connection-indicator.effect-off {background:#35434e;border-color:#84959c;color:#c4d0d5;}
        .looper-guide flowboxchild {padding:0;}
        .looper-caption {border:0; border-radius:2px; padding:1px 3px; font-size:10px; opacity:.7;}
        .looper-guide .looper-caption {min-width:0;min-height:20px;padding:2px 6px;border:1px solid;border-radius:3px;font-size:11px;font-weight:bold;opacity:1;color:#ffffff;text-shadow:none;box-shadow:none;}

        .compact-looper label, .compact-looper progressbar {color:#f0e1fc; text-shadow:none; min-width:0;}
        .compact-looper button {min-width:0; min-height:26px; padding:0 6px; font-size:11px; color:#f0e1fc; background:#3b3444; border-color:#776686;}
        .compact-looper entry {min-height:26px;padding:0 6px;font-size:11px;}
        .compact-looper .field-caption {font-size:10px;}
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
        .compact-looper progressbar { -GtkProgressBar-min-horizontal-bar-width: 0; }
        .compact-looper progressbar trough {min-width:0; min-height:10px;}
        .compact-looper progressbar progress {min-width:0;}
        .module-frame.master-loop {background:linear-gradient(to bottom,#343044,#282b38); border-color:#a995ce;}
        .sonic-drums {background:#203336; color:#e9f1f1; border:1px solid #4c8588; font-size:11px;}
        .module-frame .sonic-drums {background:transparent; border:0;}
        .sonic-drums button, .sonic-drums combobox button.combo {min-height:26px; padding:0 6px; font-size:11px;}
        .sonic-drums spinbutton {min-height:0; padding:0; font-size:11px;}
        .sonic-drums spinbutton entry {min-height:26px; padding:0 6px; margin:0; border:0; font-size:11px;}
        .sonic-drums scale, .module-drums scale {min-height:26px; padding:0 6px;}
        .sonic-drums scale slider, .module-drums scale slider {min-width:14px; min-height:14px; margin:-5px;}
        .sonic-drums scale trough, .module-drums scale trough {min-height:4px;}
        .sonic-drums button {min-width:0;padding:0 6px; background:#2b4144; color:#edf5f5; border-color:#496568;}
        .sonic-drums button:hover {background:#365558;}
        .sonic-drums button:checked {background:#286457; border-color:#79bfae;}
        .sonic-drums entry {min-width:0;min-height:0;padding:0 6px; background:#182b2e; color:#edf5f5; border-color:#496568;}
        .sonic-drums spinbutton {background:#182b2e; color:#edf5f5; border-color:#496568;}
        .sonic-drums menu {background:#2b4144; color:#edf5f5;}
        .sonic-drums scale trough, .module-drums scale trough {background:#14272a; border-color:#496568;}
        .sonic-drums scale highlight, .module-drums scale highlight {background:#72b7b3;}
        .sonic-drums flowboxchild {padding:1px;}
        .sonic-drums .sonic-field-label {font-size:10px; color:#c4d9d9;}
        
        button.transport-play {background:#23524b; border-color:#168e81; color:#edf5f5;}
        button.transport-pause {background:#5a4725; border-color:#c79b39; color:#edf5f5;}
        button.transport-stop {background:#60323b; border-color:#cb6468; color:#edf5f5;}
        button.context-switch {background:#35434e; border-color:#84959c; color:#edf5f5;}
        button.transport-play:hover {background:#2a7468;}
        button.transport-pause:hover {background:#88672b;}
        button.transport-stop:hover {background:#98434f;}
        button.context-switch:hover {background:#516674;}
        button.transport-play:disabled, button.transport-pause:disabled,
        button.transport-stop:disabled, button.context-switch:disabled {opacity:.5;}
        button.action-save, button.action-load, button.action-add, button.action-edit,
        button.action-copy, button.action-delete, button.action-neutral {min-height:26px;min-width:0;padding:0 6px;font-size:11px;}
        button.action-save, button.action-load, button.action-add {background:#23524b;border-color:#168e81;color:#edf5f5;}
        button.action-save:hover, button.action-load:hover, button.action-add:hover {background:#2a7468;}
        button.action-edit {background:#5a4725;border-color:#c79b39;color:#edf5f5;}
        button.action-edit:hover {background:#88672b;}
        button.action-copy {background:#304858;border-color:#819bb7;color:#edf5f5;}
        button.action-copy:hover {background:#41637b;}
        button.action-delete {background:#60323b;border-color:#cb6468;color:#edf5f5;}
        button.action-delete:hover {background:#98434f;}
        button.action-neutral {background:#35434e;border-color:#84959c;color:#edf5f5;}
        button.action-neutral:hover {background:#516674;}
        button.action-save:disabled, button.action-load:disabled, button.action-add:disabled,
        button.action-edit:disabled, button.action-copy:disabled, button.action-delete:disabled,
        button.action-neutral:disabled {opacity:.5;}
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
        .module-frame button.context-select {min-height:26px;padding:0 6px;font-size:11px;font-weight:bold;color:#f0e1fc;background:#35434e;border:1px solid #84959c;}
        .module-frame button.context-select:hover {background:#516674;}
        .module-frame.looper-selected button.context-select,
        .module-frame.looper-selected button.context-select:backdrop {background:#f2c94c;color:#201b0c;border-color:#ffe89a;box-shadow:none;opacity:1;text-shadow:none;}
        .module-frame.looper-selected button.context-select label,
        .module-frame.looper-selected button.context-select:backdrop label {color:#201b0c;opacity:1;text-shadow:none;}
        .module-frame.looper-selected button.context-select:hover {background:#ffdc70;}
        .module-frame.looper-selected button.context-select:active {background:#e5b936;}
        .module-editor .editor-guide {background:#353121;border-color:#796746;}
        .module-frame .effect-controller button {min-height:26px;padding:0 6px;}
        .module-frame .sonic-field-label {font-size:10px;}

        .module-frame .section-detail {font-size:12px;font-weight:bold;color:#f0ce76;}
        .module-frame button.standard-toggle, .sonic-drums button.standard-toggle,
        button.post-fx-compact {min-width:0;padding:0 5px;}
        button.post-fx-compact:checked {background:#60502b;border-color:#f0ce76;}
        button.routing-endpoint {min-height:0;min-width:0;padding:0 6px;background:#203336;border-color:#51696d;font-size:11px;}
        button.routing-endpoint:checked {background:#235b50;border-color:#48d8b7;color:#ffffff;}
        button.routing-endpoint:focus {outline:2px solid #f0ce76;outline-offset:-3px;}
        .routing-output {background:#14272a;border:1px solid #344e52;border-radius:7px;padding:3px;}
        .routing-output label {font-size:10px;color:#c4d9d9;}
        .routing-output button label {font-size:11px;}
        .routing-output scale {min-height:20px;padding:0 4px;}
        .routing-output scale slider {min-width:10px;min-height:10px;margin:-3px;}
        .routing-output scale trough {min-height:4px;}
        .routing-output scale highlight {background:#168e81;}
        .output-vu trough {min-height:4px;min-width:0;background:#0d1c1e;border:0;}
        .output-vu progress {min-height:4px;background:#168e81;border:0;}
        .output-vu.warn progress {background:#c79b39;}
        .output-vu.clip progress {background:#cb6468;}
        button.routing-endpoint.input-candidate {border-color:#f0ce76;box-shadow:inset 0 0 0 1px #f0ce76;}
        .global-status button.tuner-button.looper-selected {box-shadow:inset 0 0 0 2px #f0e1fc;}

"""


def apply_section_style():
    from window_paint import install
    install()
    global _PROVIDER
    if _PROVIDER is None:
        _PROVIDER = Gtk.CssProvider()
        _PROVIDER.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), _PROVIDER,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


class ContextTitle(Gtk.Button):
    """Keep title measurements stable when selection replaces the label child."""
    def __init__(self,text):
        super().__init__()
        self.set_halign(Gtk.Align.START)
        self.get_style_context().add_class('context-select')
        self.set_label(text)

    def set_label(self,text):
        super().set_label(text)
        label=self.get_child()
        label.set_width_chars(-1);label.set_max_width_chars(20)
        label.set_ellipsize(Pango.EllipsizeMode.END)


def context_title(text):
    return ContextTitle(text)


class ModuleFrame(Gtk.Box):
    """Common border, title, padding and alignment for all four modules."""
    def __init__(self,title,kind,content,heading_spacing=4):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=heading_spacing)
        apply_section_style()
        self.get_style_context().add_class('module-frame')
        self.get_style_context().add_class('module-'+kind)
        self.title=context_title(title)
        self.heading=Gtk.Box(spacing=8)
        self.heading.pack_start(self.title,False,False,0)
        self.pack_start(self.heading,False,False,0)
        self.content=None;self.set_content(content)
    def get_heading_row(self):
        return self.content.header if self.heading.get_no_show_all() and hasattr(self.content,'header') else self.heading

    def hide_heading(self):
        self.title.set_no_show_all(True);self.title.hide()
        self.heading.set_no_show_all(True);self.heading.hide()

    def set_heading_detail(self,widget):
        parent=widget.get_parent()
        if parent is not None:parent.remove(widget)
        self.title.set_valign(Gtk.Align.CENTER)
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
    content=getattr(frame,'content',frame)
    if content is not None and hasattr(content,'set_context_active'):content.set_context_active(selected)
    style=frame.get_style_context()
    style.add_class('looper-selected') if selected else style.remove_class('looper-selected')


def style_action(button,role):
    """Use the same semantic colors and dimensions for panel and dialog actions."""
    apply_section_style()
    from button_size import compact_button
    compact_button(button)
    button.get_style_context().add_class('action-'+role)
    return button


def action_button(label,role):
    return style_action(Gtk.Button(label=label),role)


class ConnectionIndicator(Gtk.Button):
    """Connection labels keep their bounds when GTK replaces the label child."""
    def __init__(self,text,chars=22):
        self.width_chars=chars
        super().__init__()
        self.set_focus_on_click(False);self.set_valign(Gtk.Align.CENTER)
        self.get_style_context().add_class('connection-indicator')
        self.set_label(text)

    def set_label(self,text):
        super().set_label(text)
        label=self.get_child()
        label.set_width_chars(self.width_chars);label.set_max_width_chars(self.width_chars)
        label.set_ellipsize(Pango.EllipsizeMode.END)
