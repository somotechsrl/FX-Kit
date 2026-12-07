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

Copia il pacchetto sul Raspberry e installalo con:

```bash
sudo apt install ./fx-kit-raspberry_0.1.110~pi1_arm64.deb
```

Collega e accendi il monitor HDMI e collega l'interfaccia audio USB. Avvia il
servizio con il tuo utente, che deve poter aprire i dispositivi ALSA:

```bash
sudo modprobe snd-seq
systemctl --user start fx-kit-raspberry.service
fx-kit-pi --url
```

Se il Raspberry ha una sola cattura USB e una sola uscita HDMI, FX-Kit le
riconosce da ALSA. L'ingresso parte in mono sul primo canale. Per indicare
esplicitamente le schede o scegliere stereo, consulta `arecord -l` e
`aplay -l` e crea `~/.config/fx-kit/raspberry.env` con i tuoi valori:

```ini
FX_KIT_PI_INPUT=hw:CARD=USB,DEV=0
FX_KIT_PI_OUTPUT=hw:CARD=vc4hdmi,DEV=0
FX_KIT_PI_INPUT_CHANNELS=2
FX_KIT_PI_INPUT_RATE=48000
```

Applica le modifiche con `systemctl --user restart fx-kit-raspberry.service`.
Per vedere gli errori di avvio usa
`journalctl --user -u fx-kit-raspberry.service -n 50`.

## Controllo da un altro computer

Apri un tunnel SSH dal computer con il browser, sostituendo nome utente e host:

```bash
ssh -N -L 17890:127.0.0.1:17890 pi@raspberrypi.local
```

Apri nel browser l'indirizzo completo stampato da `fx-kit-pi --url`. La parte
dopo `#` autentica la sessione. Il traffico passa nel tunnel SSH.

Per avviare il motore al login usa
`systemctl --user enable fx-kit-raspberry.service`. Per avviarlo anche prima
del login, attiva la permanenza del gestore utente con
`sudo loginctl enable-linger "$(id -un)"`.

## Build

Dal repository esegui `python3 packaging/build_raspberry_deb.py`. Il builder
Debian usa il compilatore incrociato ARM64 e produce il pacchetto in `dist/`.
