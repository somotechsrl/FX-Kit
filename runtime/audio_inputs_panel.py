"""Bind exclusive input PLAY to the existing Ardour fader cells."""
from gi.repository import GLib

from tonelib_inputs import ARDOUR_TRACK, graph, input_routes, load_controls, update_controls,ardour_active,available_inputs


class InputSoloControls:
    def __init__(self, buttons, on_graph=None):
        self.on_graph=on_graph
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
            self.select_route(route,button.get_active())
        except (OSError, ValueError) as exc:
            self.render()
            button.set_tooltip_text('Impossibile salvare PLAY: '+str(exc))
            return

    def select_route(self,route,active):
        if not self.available or route not in self.routes:
            raise ValueError('Ingresso non disponibile')
        update_controls({'solo':route if active else None})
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
                        '\nPLAY ascolta l’ingresso anche se la traccia è in Mute su Ardour.'
                        '\nAttiva il Mute della traccia in Ardour; cambiando ingresso, disattivando PLAY o chiudendo il kit ripristina il mute precedente.'
                        '\nSenza PLAY attivo il looper non riceve audio dagli ingressi.') if enabled else f'Ingresso del looper non selezionabile per questa traccia ({ARDOUR_TRACK} esclusa).'
                if self.controls['solo'] and self.controls['solo'] != route:
                    hint += '\nPLAY selezionato: '+self.controls['solo'].partition(':')[2]
                button.set_tooltip_text(hint)
        finally:
            self.syncing = False

    def refresh(self):
        try:
            ports=graph()
            self.routes = input_routes(ports)
            if self.on_graph:self.on_graph(ports)
            self.controls = load_controls()
            self.available = True
        except (OSError, ValueError, KeyError):
            self.available = False
            if self.on_graph:self.on_graph({})
        self.render()
        return True

    def close(self):
        GLib.source_remove(self.timer)
