"""Gain and metering for direct JACK matrix connections."""
import hashlib
import math
import time

from output_engine import OutputEngine, library_path
from routing_labels import is_external_port


class MatrixAudio:
    def __init__(self, graph):
        self.graph = graph
        self.stages = {}
        self.taps = {}
        self.gains = {}
        self.watch_until = 0

    def _open(self, identity):
        suffix = hashlib.blake2s(repr(identity).encode(), digest_size=8).hexdigest()
        client = 'FXKit_Matrix_' + suffix
        return OutputEngine(library_path(), client), client

    def _paths(self, pair, client):
        source, target = pair
        return [[source, client + ':input_1'], [client + ':output_1', target]]

    def _process(self, pairs, db, direct):
        opened = {}
        try:
            for pair in pairs:
                if pair in self.stages or db[pair] == 0:
                    continue
                engine, client = opened[pair] = self._open(pair)
                self.graph.set_audio_connections(self._paths(pair, client), True)
            if direct:
                self.graph.set_audio_connections(direct, False)
        except (OSError, ValueError):
            for engine, _ in opened.values():
                engine.close()
            raise
        self.stages.update(opened)
        for pair in pairs:
            if pair in self.stages:
                self.stages[pair][0].gain(0 if db[pair] <= -60 else 10 ** (db[pair] / 20))
        self.gains.update(db)

    def _unity(self, pairs):
        stages = {pair: self.stages[pair][0] for pair in pairs if pair in self.stages}
        for engine in stages.values():
            engine.gain(0, reset=True)
        try:
            if stages:
                self.graph.set_audio_connections(list(stages), True)
        except (OSError, ValueError):
            for pair, engine in stages.items():
                db = self.gains[pair]
                engine.gain(0 if db <= -60 else 10 ** (db / 20))
            raise
        for pair, engine in stages.items():
            engine.close()
            del self.stages[pair]

    def view(self, ports):
        """Show gain stages as connections between the original JACK ports."""
        connections = {}
        for pair, (engine, client) in list(self.stages.items()):
            paths = self._paths(pair, client)
            if not engine.alive or not all(
                    target in ports.get(source, {}).get('connections', ()) for source, target in paths):
                engine.close()
                del self.stages[pair]
                continue
            source, target = pair
            connections.setdefault(source, set()).add(target)
            connections.setdefault(target, set()).add(source)
        return {name: dict(info, connections=sorted(set(info['connections']) | connections[name]))
                if name in connections else info for name, info in ports.items()}

    def change(self, operation, pairs, value):
        pairs = [tuple(pair) for pair in pairs]
        raw = self.graph.read()
        ports = self.view(raw)
        for source, target in pairs:
            send, receive = ports.get(source, {}), ports.get(target, {})
            if not (send.get('audio') and send['output'] and receive.get('audio') and not receive['output']):
                raise ValueError('Porte audio non disponibili')

        active = [pair for pair in pairs if pair[1] in ports[pair[0]]['connections']]
        if operation == 'gain':
            if not active:
                raise ValueError('Attiva prima il collegamento')
            if value == 0:
                self._unity(active)
                self.gains.update(dict.fromkeys(active, 0))
            else:
                direct = [pair for pair in active if pair[1] in raw[pair[0]]['connections']]
                self._process(active, dict.fromkeys(active, value), direct)
        elif value:
            new = [pair for pair in pairs if pair not in active]
            db = {pair: self.gains.get(pair, 0) for pair in new}
            unity = [pair for pair in new if db[pair] == 0]
            if unity:
                self.graph.set_audio_connections(unity, True)
            try:
                self._process(new, db, [])
            except (OSError, ValueError):
                if unity:
                    self.graph.set_audio_connections(unity, False)
                raise
        else:
            direct = [pair for pair in active if pair[1] in raw[pair[0]]['connections']]
            if direct:
                self.graph.set_audio_connections(direct, False)
            for pair in active:
                if pair in self.stages:
                    self.stages.pop(pair)[0].close()

    def watch(self, ports):
        from app_resources import routing_modules

        self.watch_until = time.monotonic() + 4
        clients = routing_modules()
        sources = {source for source, info in ports.items()
                   if info.get('audio') and info['output'] and is_external_port(source, clients)
                   and any(target in ports and is_external_port(target, clients)
                           and (source, target) not in self.stages for target in info['connections'])}
        for source, (engine, client) in list(self.taps.items()):
            if (source not in sources or not engine.alive or
                    client + ':input_1' not in ports[source]['connections']):
                self.taps.pop(source)[0].close()
        for source in sources - self.taps.keys():
            try:
                engine, client = self._open(source)
                try:
                    self.graph.set_audio_connections([[source, client + ':input_1']], True)
                    engine.gain(1)
                except (OSError, ValueError):
                    engine.close()
                    raise
                self.taps[source] = (engine, client)
            except (OSError, ValueError):
                # Failure to open a meter must not affect audio routing.
                continue

    def levels(self):
        if time.monotonic() > self.watch_until:
            self._close_taps()
            return {}
        return dict(
            sources={source: self._peak(engine) for source, (engine, _) in self.taps.items()},
            routes=[dict(pair=pair, peak=self._peak(engine))
                    for pair, (engine, _) in self.stages.items()],
        )

    @staticmethod
    def _peak(engine):
        value = engine.peaks()[0]
        return round(max(-121, 20 * math.log10(value)), 1) if value > 0 else -121

    def volumes(self):
        return [dict(pair=pair, db=db) for pair, db in self.gains.items() if db != 0]

    def _close_taps(self):
        for engine, _ in self.taps.values():
            engine.close()
        self.taps.clear()

    def close(self):
        self._close_taps()
        for engine, _ in self.stages.values():
            engine.close()
        self.stages.clear()
