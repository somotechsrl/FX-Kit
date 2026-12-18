"""Chocolate gesture descriptions derived from the same dispatcher as the pedals."""
from copy import copy
from multi_loop import ACTIONS,Selection,context_name

COMMAND_LABELS={
    'record_play':'REC/PLAY','record_in_place':'REC senza intro','overdub':'DUB','pause':'Stop/Restart','pause_toggle':'Pause On/Off','stop':'Stop istantaneo','stop_fade':'Stop con fade',
    'post-fx-toggle':'Post FX On/Off','loop-record-toggle':'Loop Restart On/Off','undo':'Undo','clear':'Clear','save':'Salva',
    'master:start':'Play','master:pause':'Pause On/Off','master:stop':'Stop con fade','master:stop-now':'Stop istantaneo','master:sync-toggle':'Sync On/Off',
    'master:toggle':'Play/Stop',
    'drums:start':'Start','drums:stop':'Stop con fade','drums:pause':'Pause On/Off','drums:fill':'Fill','drums:sync-toggle':'Sync On/Off','drums:toggle':'Play/Stop',
    'routing:input-next':'Ingresso successivo','routing:input-previous':'Ingresso precedente',
    'routing:input-toggle':'PLAY On/Off',
    'editor:patch-next':'Patch successiva','editor:patch-previous':'Patch precedente',
    'editor:effect-next':'Effetto successivo','editor:effect-previous':'Effetto precedente','editor:toggle':'On/Off',
    'editor:channel-next':'Ingresso successivo','editor:channel-mute':'Mute ingresso',
}


def configured_selection(count, config):
    return Selection(count, config.get('chocolate_contexts', ()), config.get('chocolate_bindings'),
                     config.get('chocolate_hold_bindings'), post_fx=config.get('looper_post_fx', False))


def gesture_bindings(selection):
    """The eight gestures, resolved through the hardware dispatcher without mutation."""
    holds = selection.long_actions()
    result = []
    for index, letter in enumerate('ABCD'):
        for held in (False, True):
            action = ('previous' if held else 'next') if letter == 'D' else holds.get(80+index) if held else ACTIONS[index]
            resolved = copy(selection)
            commands = resolved.dispatch(action) if action else []
            label = context_name(resolved.selected) if action in ('next', 'previous') else ' / '.join(
                dict.fromkeys(COMMAND_LABELS.get(command, command) for _, command in commands)) or '—'
            result.append(dict(letter=letter, held=held, action=action, label=label,
                               commands=[dict(target=target, action=command) for target, command in commands],
                               available=bool(commands) or action in ('next', 'previous')))
    return result


def gesture_labels(selection):
    """Resolve configured short/held actions without sending any command."""
    bindings = gesture_bindings(selection)
    return [(short['letter'], short['label'], long['label'] if long['action'] else None)
            for short, long in zip(bindings[::2], bindings[1::2])]


# Import GTK only for the widget; gesture_labels is also useful to headless tools.
def create_legend(count,config,change_context):
    from gi.repository import Gtk
    selection=configured_selection(count,config)
    guide=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=2)
    guide.get_style_context().add_class('looper-guide')
    captions=Gtk.FlowBox();captions.set_selection_mode(Gtk.SelectionMode.NONE)
    captions.set_homogeneous(True);captions.set_min_children_per_line(1);captions.set_max_children_per_line(4)
    captions.set_column_spacing(4);captions.set_row_spacing(3)
    labels={};rows=[Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)]
    for letter,short_kind,long_kind in (('A','rec','rec_hold'),('B','dub','undo'),('C','transport','clear'),('D','select','select_hold')):
        column=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=2)
        for kind in (short_kind,long_kind):
            label=Gtk.Button(label='D') if kind=='select' else Gtk.Label(xalign=0)
            if kind=='select':
                label.connect('clicked',lambda _:change_context())
                label.get_child().set_xalign(0);label.get_child().set_width_chars(22)
            else:label.set_width_chars(22)
            label.get_style_context().add_class('looper-caption')
            label.get_style_context().add_class('looper-'+('rec' if kind=='rec_hold' else 'select' if kind=='select_hold' else kind))
            column.pack_start(label,False,False,0);labels[kind]=label
            rows[0].add_widget(label)
        captions.add(column)
    guide.pack_start(captions,False,False,0)
    guide.selection=None
    def render(context):
        if context==guide.selection:return
        guide.selection=context;selection.selected=context
        for (letter,short,long),short_kind,long_kind in zip(gesture_labels(selection),('rec','dub','transport','select'),('rec_hold','undo','clear','select_hold')):
            labels[short_kind].set_label(f'{letter} · {short}')
            labels[long_kind].set_label(f'{letter} lungo · {long}' if long not in (None,'—') else '')
        labels['select'].get_child().set_halign(Gtk.Align.FILL)
        labels['select'].get_child().set_xalign(0)
    guide.render_context=render
    guide.row_groups=rows
    guide.captions=labels
    render(1)
    return guide
