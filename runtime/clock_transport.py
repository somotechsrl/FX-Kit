"""Deliver the same audio-clock events over the configured engine transport."""
import socket
from osc import encode


class OscClock:
    def __init__(self):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send_clock(self, target, message):
        paths = {0xFA: '/sl/midi_start', 0xF8: '/sl/midi_tick', 0xFC: '/sl/midi_stop'}
        if message not in paths:
            raise ValueError('Only MIDI clock/start/stop is accepted.')
        self.socket.sendto(encode(paths[message]), ('127.0.0.1', target['port']))

    def close(self):
        self.socket.close()


def osc_targets(config, names):
    from multi_loop import instance
    specs = [instance(config, i)['config'] for i in range(1, config['instances']+1)] if config.get('instances', 1)>1 else [config]
    targets = [dict(port=spec['osc_port']) for spec in specs if spec['jack_client'] in names]
    if len(targets) != len(names):
        raise ValueError('Destinazioni clock non presenti nella configurazione')
    return targets
