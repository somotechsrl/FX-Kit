"""Bind exclusive input SOLO to the existing Ardour fader cells."""
from pathlib import Path
import os
import sys
from gi.repository import GLib

sys.path.insert(0, '/opt/fx-kit/runtime')
from tonelib_inputs import ARDOUR_TRACK, graph, input_routes, load_controls, save_controls


class InputSoloControls:
    def __init__(self, buttons):
        self.buttons = buttons
        self.names = ['—'] * len(buttons)
        self.routes = {}; self.controls = {'solo': None}
        self.available = False; self.syncing = False
        for index, button in enumerate(buttons):
            button.connect('toggled', self.changed, index)
        self.refresh()
        self.timer = GLib.timeout_add(500, self.refresh)

    def route_for(self, name):
        matches = [route for route in self.routes if route.partition(':')[2] == name]
        return matches[0] if len(matches) == 1 else None

    def changed(self, button, index):
        if self.syncing:
            return
        route = self.route_for(self.names[index])
        if not self.available or route is None:
            self.render(); return
        try:
            save_controls({'solo': route if button.get_active() else None})
        except (OSError, ValueError) as exc:
            self.render()
            button.set_tooltip_text('Impossibile salvare SOLO: '+str(exc))
            return
        self.refresh()

    def set_names(self, names):
        names = list(names[:len(self.buttons)])
        names += ['—'] * (len(self.buttons)-len(names))
        if names != self.names:
            self.names = names
            self.render()

    def render(self):
        self.syncing = True
        try:
            for name, button in zip(self.names, self.buttons):
                route = self.route_for(name)
                enabled = self.available and route is not None
                button.set_sensitive(enabled)
                button.set_active(enabled and route == self.controls['solo'])
                hint = ('Invia questo ingresso al looper · '+name+
                        '\nAttiva il Mute della traccia in Ardour; cambiando ingresso, disattivando SOLO o chiudendo il kit ripristina il mute precedente.'
                        '\nSenza SOLO attivo il looper non riceve audio dagli ingressi.') if enabled else f'Ingresso del looper non selezionabile per questa traccia ({ARDOUR_TRACK} esclusa).'
                if os.environ.get('FX_KIT_AUDIO_SOURCE')=='pocket':hint='Ingresso del looper: uscita audio USB della Pocket Master.'
                if os.environ.get('FX_KIT_AUDIO_SOURCE')=='tsmega':hint='Ingresso di ToneLib GFX: uscita audio USB della TS MEGA.'
                if self.controls['solo'] and self.controls['solo'] != route:
                    hint += '\nSOLO selezionato: '+self.controls['solo'].partition(':')[2]
                button.set_tooltip_text(hint)
        finally:
            self.syncing = False

    def refresh(self):
        try:
            self.routes = input_routes(graph())
            self.controls = load_controls()
            self.available = True
        except (OSError, ValueError, KeyError):
            self.available = False
        self.render()
        return True

    def close(self):
        GLib.source_remove(self.timer)
