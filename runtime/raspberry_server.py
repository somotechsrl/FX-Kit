"""Run FX-Kit headless with ALSA playback and independent USB capture clocks."""
import argparse
from contextlib import ExitStack
import fcntl
import hashlib
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

from app_resources import DEVICE_CAPTURE_CLIENT
import device_settings
from hardware import ASOUND_ROOT, alsa_capture_format
from jack_graph import JackGraph


def audio_devices(asound=ASOUND_ROOT, sound_sys=Path('/sys/class/sound'), *, output_kind='hdmi'):
    """Return stable ALSA device names from the kernel's PCM inventory."""
    usb, hdmi = [], []
    try:lines=(asound / 'pcm').read_text().splitlines()
    except OSError:return usb,hdmi
    for line in lines:
        match = re.match(r'(\d+)-(\d+):\s*(.*)', line)
        if not match:
            continue
        card, pcm, description = match.groups()
        card_dir = f'card{int(card)}'
        try:card_id = (asound / card_dir / 'id').read_text().strip()
        except OSError:continue
        address = f'hw:CARD={card_id},DEV={int(pcm)}'
        hardware = (sound_sys / card_dir / 'device').resolve()
        is_usb = any(
                (ancestor / 'subsystem').resolve().name == 'usb'
                for ancestor in (hardware, *hardware.parents))
        if 'capture ' in description and is_usb:
            usb.append(address)
        is_hdmi = 'hdmi' in (card_id + ' ' + description).lower()
        if 'playback ' in description and (output_kind == 'all' or
                (output_kind == 'usb' and is_usb) or (output_kind == 'hdmi' and is_hdmi)):
            hdmi.append(address)
    return list(dict.fromkeys(usb)), list(dict.fromkeys(hdmi))


def choose(explicit, choices, option, label):
    if explicit:
        return explicit
    if len(choices) == 1:
        return choices[0]
    detected = ', '.join(choices) or 'nessuno'
    raise ValueError(f'{label}: rilevati {detected}. Specifica {option} con il dispositivo ALSA.')


def capture_candidates(preferred_rate=48000, channels=1):
    addresses,_=audio_devices()
    return [dict(device=address,label=device_settings.audio_device_label(address),
                 **alsa_capture_format(address,preferred_rate,channels)) for address in addresses]


class CaptureBridges:
    """Keep independent USB capture bridges aligned with the actual inventory."""
    def __init__(self,runtime,discover,primary=None,*,buffer_size=512,periods=3,native=None):
        self.runtime=Path(runtime);self.discover=discover;self.primary=primary
        self.buffer_size=buffer_size;self.periods=periods;self.native=native
        self.bridges={};self.retry={};self.inventory=None

    def sync(self):
        from performance_scenes import write_json
        candidates={item['device']:item for item in self.discover()}
        prefs=device_settings.load()
        if self.primary is None:
            self.primary=prefs.get('capture_device')
            if not self.primary and len(candidates)==1:
                self.primary=next(iter(candidates));device_settings.save(capture_device=self.primary)
        if self.native:candidates.pop(self.native['device'],None)
        for address,bridge in list(self.bridges.items()):
            if address not in candidates or bridge['process'].poll() is not None:
                bridge['scope'].close();del self.bridges[address]
                self.retry[address]=time.monotonic()+2
        for address,item in candidates.items():
            if address in self.bridges or time.monotonic()<self.retry.get(address,0):continue
            client=DEVICE_CAPTURE_CLIENT if address==self.primary else DEVICE_CAPTURE_CLIENT+'_'+hashlib.sha256(address.encode()).hexdigest()[:10]
            scope=ExitStack()
            try:
                process=launch(scope,['zita-a2j','-d',address,'-r',str(item['rate']),
                                      '-p',str(self.buffer_size),'-n',str(self.periods),'-c',str(item['channels']),'-j',client])
                ports=wait_ports(process,client+':',item['channels'])
            except (OSError,RuntimeError) as error:
                scope.close();self.retry[address]=time.monotonic()+3
                print(f'FX-Kit ingresso {item["label"]}: {error}',file=sys.stderr,flush=True)
                continue
            self.bridges[address]=dict(scope=scope,process=process,
                record=dict(item,client=client,ports=ports))
        records=([self.native] if self.native else [])+[bridge['record'] for bridge in self.bridges.values()]
        if records!=self.inventory:
            write_json(self.runtime/'audio-inputs.json',dict(inputs=records))
            self.inventory=records
        selected_primary=next((item for item in records if item['device']==self.primary),None)
        if selected_primary:
            prefs=device_settings.load();ports=selected_primary['ports']
            if prefs.get('capture_ports')!=ports:
                previous=prefs.get('capture_ports',[f'{DEVICE_CAPTURE_CLIENT}:capture_{i+1}' for i in range(len(ports))])
                mapping=dict(zip(previous,ports));changes=dict(capture_ports=ports)
                if 'direct_input' in prefs:changes['direct_input']=[mapping.get(port,port) for port in (prefs.get('direct_input') or [])]
                if 'input_groups' in prefs:changes['input_groups']=[[mapping.get(port,port) for port in group] for group in (prefs.get('input_groups') or [])]
                device_settings.save(**changes)
        if 'direct_input' not in device_settings.load() and len(records)==1:
            device_settings.save(direct_input=records[0]['ports'])

    def close(self):
        for bridge in self.bridges.values():bridge['scope'].close()
        self.bridges.clear()
        (self.runtime/'audio-inputs.json').unlink(missing_ok=True)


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
    parser.add_argument('--output', default=os.environ.get('FX_KIT_PI_OUTPUT'), help='Dispositivo ALSA di uscita (USB, HDMI o analogico)')
    parser.add_argument('--output-kind', choices=('hdmi', 'usb', 'all'),
                        default=os.environ.get('FX_KIT_PI_OUTPUT_KIND', 'hdmi'),
                        help='Tipo di uscita da rilevare automaticamente se --output è assente')
    parser.add_argument('--input-channels', type=int, choices=(1, 2),
                        default=os.environ.get('FX_KIT_PI_INPUT_CHANNELS', '1'))
    parser.add_argument('--input-rate', type=int, choices=(44100, 48000, 88200, 96000),
                        default=os.environ.get('FX_KIT_PI_INPUT_RATE', '48000'))
    parser.add_argument('--url', action='store_true', help='Stampa il collegamento Web della sessione')
    parser.add_argument('--realtime',action=argparse.BooleanOptionalAction,
                        default=os.environ.get('FX_KIT_PI_REALTIME','1')!='0')
    parser.add_argument('--buffer-size',type=int,choices=(64,128,256,512,1024),
                        default=os.environ.get('FX_KIT_PI_BUFFER_SIZE','512'))
    parser.add_argument('--periods',type=int,choices=(2,3),default=os.environ.get('FX_KIT_PI_PERIODS','3'))
    options = parser.parse_args()
    runtime = Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')) / 'fx-kit'
    if options.url:
        from local_client import session
        url = session(runtime / 'web.json')
        if not url:
            parser.error('Avvia prima il servizio audio FX-Kit')
        print(url)
        return
    if not os.access('/dev/snd/seq', os.R_OK | os.W_OK):
        raise OSError('Sequencer ALSA non accessibile. Controlla snd-seq e i permessi di /dev/snd/seq.')
    _,outputs=audio_devices(output_kind=options.output_kind) if not options.output else ((),())
    playback = choose(options.output, outputs, '--output', f'Uscite ALSA ({options.output_kind})')
    capture=options.input or device_settings.load().get('capture_device','')
    candidates=capture_candidates(options.input_rate,options.input_channels) if not options.input else [dict(
        device=options.input,label=device_settings.audio_device_label(options.input),
        **alsa_capture_format(options.input,options.input_rate,options.input_channels))]
    native=next((item for item in candidates if item['device']==playback and item['rate']==48000),None)
    if native:capture=native['device']

    runtime.mkdir(parents=True, exist_ok=True)
    os.environ.update(FX_KIT_RASPBERRY='1', JACK_DEFAULT_SERVER='fx-kit-pi',
                      JACK_NO_START_SERVER='1', DISPLAY='', WAYLAND_DISPLAY='',
                      FX_KIT_AUDIO_INPUT=capture, FX_KIT_AUDIO_OUTPUT=playback)
    with (runtime / 'raspberry.lock').open('w') as lock, ExitStack() as children:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        scheduling=['-R','--realtime-priority=70'] if options.realtime else ['-r']
        duplex=['-C',native['device'],'-i',str(native['channels'])] if native else []
        jack = launch(children, ['jackd', *scheduling, '-n', 'fx-kit-pi', '-d', 'alsa',
                                '-P', playback, *duplex, '-r', '48000', '-p',str(options.buffer_size),
                                '-n',str(options.periods),'-o','2'])
        wait_ports(jack, 'system:playback_', 2)
        if native:
            native=dict(native,client='system',ports=wait_ports(jack,'system:capture_',native['channels']))
        def discover():
            if options.input:
                return [dict(device=options.input,label=device_settings.audio_device_label(options.input),
                             **alsa_capture_format(options.input,options.input_rate,options.input_channels))]
            return capture_candidates(options.input_rate,options.input_channels)
        captures=CaptureBridges(runtime,discover,primary=options.input,
            buffer_size=max(64,options.buffer_size//2),periods=options.periods,native=native)
        children.callback(captures.close)
        engine = launch(children, [sys.executable, str(Path(__file__).with_name('entry.py')), 'web'])
        next_scan=0
        while engine.poll() is None:
            if jack.poll() is not None:
                raise RuntimeError('Uscita audio ALSA interrotta')
            if time.monotonic()>=next_scan:
                captures.sync();next_scan=time.monotonic()+2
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
        print(f'FX-Kit audio: {error}', file=sys.stderr)
        raise SystemExit(1)
