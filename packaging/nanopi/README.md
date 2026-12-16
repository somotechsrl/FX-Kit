# FX-Kit per NanoPi NEO H3 (512 MB)

Pacchetto unico ARMv7 hard-float (`armhf`) per Debian 13 Trixie a 32 bit.
Usa lo stesso motore e lo stesso profilo Raspberry: quattro loop da due minuti,
batteria, accordatore, Guitarix, Carla con plugin LV2, Chocolate, controlli MIDI
Zoom e Pocket Master e interfaccia Web da un altro computer. Gli editor desktop
proprietari e Carla Control non sono inclusi: il rack Carla si carica da un
progetto `.carxp`, come descritto nella [guida Raspberry](../raspberry/README.md#plugin-carla).

Il pacchetto installa l'applicazione su Debian già funzionante: non contiene
bootloader, kernel o un'immagine SD. Il NEO non ha uscita HDMI: usare una scheda
audio USB oppure un'uscita analogica ALSA già configurata nel sistema.
Le prestazioni audio e il consumo di memoria devono essere verificati sul NEO
fisico; 512 MB richiedono attenzione soprattutto con Guitarix e tutti i loop.

## Installazione

Verificare `dpkg --print-architecture` (`armhf`) e `/etc/os-release`
(`VERSION_CODENAME=trixie`). Copiare il `.deb` e il relativo `.deb.sha256`
da `dist/` nella stessa directory del NanoPi, quindi:

```bash
pacchetto=fx-kit-bundle_1.0.68_armhf.deb
sha256sum -c "$pacchetto.sha256" && sudo apt install "./$pacchetto"
sudo modprobe snd-seq
mkdir -p ~/.config/fx-kit
arecord -l
aplay -l
```

Configurare `~/.config/fx-kit/nanopi.env` con i nomi ALSA effettivi mostrati
da `arecord` e `aplay`. L'esempio presuppone una scheda USB con ID `USB` e
ingresso mono: sostituire l'ID se diverso. Ingresso e uscita sulla stessa
scheda a 48 kHz usano il duplex nativo; schede distinte usano il ponte Zita.

```ini
FX_KIT_PI_INPUT=hw:CARD=USB,DEV=0
FX_KIT_PI_OUTPUT=hw:CARD=USB,DEV=0
FX_KIT_PI_INPUT_CHANNELS=1
FX_KIT_PI_INPUT_RATE=48000
FX_KIT_PI_BUFFER_SIZE=512
FX_KIT_PI_PERIODS=3
FX_KIT_WEB_HOST=0.0.0.0
```

Il prefisso `FX_KIT_PI_` è mantenuto per condividere la configurazione audio
con Raspberry. In alternativa all'uscita esplicita, `FX_KIT_PI_OUTPUT_KIND=usb`
rileva una singola uscita USB senza dipendere dal nome della scheda; se sono
presenti più uscite occorre scegliere `FX_KIT_PI_OUTPUT`. L'utente deve avere
accesso ai dispositivi audio, incluso `/dev/snd/seq` (normalmente gruppo
`audio`; un cambio dei gruppi richiede una nuova sessione).

Eseguire come utente dell'applicazione, anche via SSH:

```bash
systemctl --user daemon-reload
systemctl --user enable --now fx-kit-nanopi.service
fx-kit-nanopi --url
```

Aprire l'URL completo, token incluso, sul computer o telefono in rete locale.
Il token persistente è salvato in `~/.config/fx-kit/web-token`. Per avvio
anche senza login: `sudo loginctl enable-linger "$(id -un)"`.
Per applicare modifiche audio: `systemctl --user restart fx-kit-nanopi.service`.
Diagnostica: `journalctl --user -u fx-kit-nanopi.service -n 50`.

Partire da 512 frame e tre periodi. Ridurre a 256 o 128 soltanto dopo una prova
di registrazione e riproduzione senza interruzioni con gli effetti desiderati.
La parità di funzioni non garantisce la stessa latenza o capacità di elaborazione.

## SD predisposta

L'immagine locale per NanoPi NEO usa Armbian basato su Debian 13.8 Trixie,
con kernel sunxi 6.18.66. Il pacchetto è lo stesso del Raspberry Pi 3 B+ a
32 bit; l'immagine SD invece è specifica di ciascuna scheda.
Le immagini personalizzate che contengono accessi, registrazioni e preset
restano private sul PC e non vanno pubblicate.

La SD predisposta usa Ethernet con DHCP, nome `fx-kit-nanopi.local`, utente
`localuser` e avvio automatico di FX-Kit. Le credenziali e i salvataggi della
SD precedente sono conservati. Collegare la scheda audio USB prima di accendere:
l'uscita USB viene rilevata se è unica, mantenendo la selezione degli ingressi.

Per ottenere l'indirizzo Web completo dal PC:

```bash
ssh localuser@fx-kit-nanopi.local fx-kit-nanopi --url
```

Se il nome `.local` non viene risolto, usare l'IP assegnato dal router.
Il collegamento include il token, quindi va conservato come informazione privata.
L'avvio sulla scheda e le prestazioni audio richiedono il collaudo sul NanoPi fisico.

## Build

```bash
python3 packaging/build_raspberry_deb.py
```

Il builder Debian condiviso compila SooperLooper, gain audio e ponte MIDI per
`arm-linux-gnueabihf`. Produce in `dist/` soltanto il bundle ARMHF, unico per
NanoPi e Raspberry Pi 3 B+, e il relativo checksum. Nessuna installazione sul PC AMD64 o sul NanoPi viene eseguita dalla build.
