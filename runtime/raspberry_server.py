"""Run FX-Kit headless with independent USB capture and HDMI playback clocks."""
import argparse
from contextlib import ExitStack
import fcntl
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

from app_resources import DEVICE_CAPTURE_CLIENT
import device_settings
from hardware import ASOUND_ROOT
from jack_graph import JackGraph


def audio_devices(asound=ASOUND_ROOT, sound_sys=Path('/sys/class/sound')):
    """Return stable ALSA device names from the kernel's PCM inventory."""
    usb, hdmi = [], []
    for line in (asound / 'pcm').read_text().splitlines():
        match = re.match(r'(\d+)-(\d+):\s*(.*)', line)
        if not match:
            continue
        card, pcm, description = match.groups()
        card_dir = f'card{int(card)}'
        card_id = (asound / card_dir / 'id').read_text().strip()
        address = f'hw:CARD={card_id},DEV={int(pcm)}'
        hardware = (sound_sys / card_dir / 'device').resolve()
        if 'capture ' in description and any(
                (ancestor / 'subsystem').resolve().name == 'usb'
                for ancestor in (hardware, *hardware.parents)):
            usb.append(address)
        if 'playback ' in description and 'hdmi' in (card_id + ' ' + description).lower():
            hdmi.append(address)
    return list(dict.fromkeys(usb)), list(dict.fromkeys(hdmi))


def choose(explicit, choices, option, label):
    if explicit:
        return explicit
    if len(choices) == 1:
        return choices[0]
    detected = ', '.join(choices) or 'nessuno'
    raise ValueError(f'{label}: rilevati {detected}. Specifica {option} con il dispositivo ALSA.')


def terminate(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=45)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def launch(resources, command):
    child = subprocess.Popen(command)
    resources.callback(terminate, child)
    return child


def wait_ports(process, prefix, count):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and process.poll() is None:
        try:
            graph = JackGraph('FXKit_Pi_Startup')
        except OSError:
            time.sleep(.25)
            continue
        try:
            ports = sorted(name for name, info in graph.read().items()
                           if name.startswith(prefix) and info.get('audio'))
        finally:
            graph.close()
        if len(ports) >= count:
            return ports[:count]
        time.sleep(.25)
    raise RuntimeError(f'Porte audio non disponibili: {prefix}. Controlla il dispositivo ALSA e i permessi audio.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', default=os.environ.get('FX_KIT_PI_INPUT'), help='Dispositivo ALSA USB')
    parser.add_argument('--output', default=os.environ.get('FX_KIT_PI_OUTPUT'), help='Dispositivo ALSA HDMI')
    parser.add_argument('--input-channels', type=int, choices=(1, 2),
                        default=os.environ.get('FX_KIT_PI_INPUT_CHANNELS', '1'))
    parser.add_argument('--input-rate', type=int, choices=(44100, 48000, 88200, 96000),
                        default=os.environ.get('FX_KIT_PI_INPUT_RATE', '48000'))
    parser.add_argument('--url', action='store_true', help='Stampa il collegamento Web della sessione')
    options = parser.parse_args()
    runtime = Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')) / 'fx-kit'
    if options.url:
        from local_client import session
        url = session(runtime / 'web.json')
        if not url:
            parser.error('Avvia prima il servizio FX-Kit Raspberry Pi')
        print(url)
        return
    if not os.access('/dev/snd/seq', os.R_OK | os.W_OK):
        raise OSError('Sequencer ALSA non accessibile. Controlla snd-seq e i permessi di /dev/snd/seq.')
    if not options.input or not options.output:
        usb, hdmi = audio_devices()
    else:
        usb, hdmi = (), ()
    capture = choose(options.input, usb, '--input', 'Ingressi USB')
    playback = choose(options.output, hdmi, '--output', 'Uscite HDMI')

    runtime.mkdir(parents=True, exist_ok=True)
    os.environ.update(FX_KIT_RASPBERRY='1', JACK_DEFAULT_SERVER='fx-kit-pi',
                      JACK_NO_START_SERVER='1', DISPLAY='', WAYLAND_DISPLAY='')
    with (runtime / 'raspberry.lock').open('w') as lock, ExitStack() as children:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        jack = launch(children, ['jackd', '-r', '-n', 'fx-kit-pi', '-d', 'alsa',
                                '-P', playback, '-r', '48000', '-p', '512', '-n', '3', '-o', '2'])
        wait_ports(jack, 'system:playback_', 2)
        bridge = launch(children, ['zita-a2j', '-d', capture, '-r', str(options.input_rate),
                                   '-p', '512', '-n', '3', '-c', str(options.input_channels),
                                   '-j', DEVICE_CAPTURE_CLIENT])
        inputs = wait_ports(bridge, DEVICE_CAPTURE_CLIENT + ':', options.input_channels)
        if 'direct_input' not in device_settings.load():
            device_settings.save(direct_input=inputs)
        engine = launch(children, [sys.executable, str(Path(__file__).with_name('entry.py')), 'web'])
        while engine.poll() is None:
            if jack.poll() is not None or bridge.poll() is not None:
                raise RuntimeError('Collegamento audio USB o HDMI interrotto')
            time.sleep(.5)
        raise SystemExit(engine.returncode)


def stop(*_):
    raise KeyboardInterrupt


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, stop)
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, RuntimeError) as error:
        print(f'FX-Kit Raspberry Pi: {error}', file=sys.stderr)
        raise SystemExit(1)
