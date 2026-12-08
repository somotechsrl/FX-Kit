# FX-Kit per Raspberry Pi 3 Model B+

Il pacchetto ARM64 è destinato a Raspberry Pi OS Lite a 64 bit, basato su
Debian 13 (Trixie). Il motore usa JACK con riproduzione HDMI a 48 kHz. Un ponte
Zita acquisisce l'interfaccia audio USB e compensa la differenza di clock tra i
due dispositivi. Il browser si usa da un altro computer.

Il pacchetto include SooperLooper, quattro loop, batteria, accordatore, controllo
Chocolate e la UI Web. Guitarix funziona senza aprire un editor grafico. Restano
disponibili i controlli MIDI per Zoom e Pocket Master. Gli editor desktop
proprietari e il rack Carla non fanno parte di questa build.

## Installazione

Copia sul Raspberry il pacchetto ARM64 e il relativo file `.deb.sha256` da
`dist/`. Dalla cartella che contiene entrambi i file, verifica il checksum e
installa il pacchetto. Sostituisci la versione nell'esempio se usi un'altra build.

```bash
pacchetto=fx-kit-raspberry_1.0.0~pi1_arm64.deb
sha256sum -c "$pacchetto.sha256" && sudo apt install "./$pacchetto"
```

Collega e accendi il monitor HDMI e collega l'interfaccia audio USB. Esegui i
comandi `systemctl --user` con l'utente che userà FX-Kit, anche se accedi via SSH.
L'utente deve poter aprire i dispositivi ALSA, incluso `/dev/snd/seq`. Il
pacchetto carica `snd-seq` al boot. Per il primo avvio senza riavviare, caricalo
manualmente.

```bash
sudo modprobe snd-seq
systemctl --user daemon-reload
systemctl --user start fx-kit-raspberry.service
systemctl --user status fx-kit-raspberry.service
fx-kit-pi --url
```

## Configurazione audio

Se il Raspberry ha una sola cattura USB e una sola uscita HDMI, FX-Kit le
riconosce da ALSA. Se per un lato ALSA rileva più dispositivi o nessuno,
specifica il dispositivo per quel lato. Usa `arecord -l` per l'ingresso e
`aplay -l` per l'uscita. Crea la cartella con `mkdir -p ~/.config/fx-kit` e
salva i tuoi valori in `~/.config/fx-kit/raspberry.env`.

```ini
FX_KIT_PI_INPUT=hw:CARD=USB,DEV=0
FX_KIT_PI_OUTPUT=hw:CARD=vc4hdmi,DEV=0
FX_KIT_PI_INPUT_CHANNELS=2
FX_KIT_PI_INPUT_RATE=48000
```

L'ingresso predefinito è mono sul primo canale a 48 kHz. Per la cattura puoi
scegliere uno o due canali e una frequenza supportata dall'interfaccia tra
44100, 48000, 88200 e 96000 Hz. L'uscita HDMI lavora in stereo a 48000 Hz.

```bash
systemctl --user restart fx-kit-raspberry.service
journalctl --user -u fx-kit-raspberry.service -n 50
```

## Controllo da un altro computer

Con il servizio in esecuzione, apri un tunnel SSH dal computer con il browser.
Sostituisci nome utente e host e lascia aperto il terminale del tunnel.

```bash
ssh -N -L 17890:127.0.0.1:17890 pi@raspberrypi.local
```

Sul Raspberry, esegui `fx-kit-pi --url` con lo stesso utente del servizio e
apri l'indirizzo completo nel browser dell'altro computer. La parte dopo `#`
contiene il token di accesso. Se la porta locale 17890 è occupata, usa per
esempio `-L 17891:127.0.0.1:17890` e cambia solo la porta nell'indirizzo che
apri nel browser.

## Avvio automatico

Per avviare il motore al login usa
`systemctl --user enable fx-kit-raspberry.service`. Per avviarlo anche prima
del login, attiva la permanenza del gestore utente con
`sudo loginctl enable-linger "$(id -un)"`.

## Build

Dalla radice del repository esegui `python3 packaging/build_raspberry_deb.py`.
Lo script usa `sudo -n docker` per impostazione predefinita. Se il tuo utente
può usare Docker direttamente, esegui
`FX_KIT_BUILD_ENGINE=docker python3 packaging/build_raspberry_deb.py`.
Il builder Debian compila per ARM64 e scrive in `dist/` il pacchetto e il
relativo file SHA256. La versione del pacchetto è quella di `VERSION` con il
suffisso `~pi1`.
