# FX-Kit per Raspberry Pi 3 Model B+

Il pacchetto ARMHF è destinato a Raspberry Pi OS Lite a 32 bit, basato su
Debian 13 (Trixie). È lo stesso bundle `armhf` del NanoPi: contiene i profili
di entrambe le schede. La versione ARM64 non è più prodotta perché troppo
pesante per il Pi 3 B+. Il motore usa JACK con riproduzione HDMI a 48 kHz. Un ponte
Zita acquisisce l'interfaccia audio USB e compensa la differenza di clock tra i
due dispositivi. Il browser si usa da un altro computer.

Il pacchetto include SooperLooper, quattro loop da due minuti, batteria, accordatore, controllo
Chocolate e la UI Web. Guitarix funziona senza aprire un editor grafico. Restano
disponibili i controlli MIDI per Zoom e Pocket Master. Gli editor desktop
proprietari e Carla Control non fanno parte di questa build.

## Plugin Carla

Il profilo **Carla** carica plugin LV2 senza interfaccia grafica. Prepara il
rack con Carla sul PC, usando plugin disponibili anche sulla scheda, e salvalo
come progetto `.carxp`. Dalla UI Web scegli **Carla** e **Carica progetto…**:
se un plugin manca, il caricamento viene annullato e resta il rack precedente.
Parametri, file dei plugin (per esempio i modelli NAM) e On/Off si regolano
dalla UI Web. I plugin si installano dai pacchetti Debian, per esempio
`x42-plugins`, `guitarix-lv2`, `calf-plugins` e
`dragonfly-reverb-lv2`; i plugin VST3 per PC x86 non funzionano su ARM.

La selezione mostra i motori installati e le pedaliere collegate; Zoom e Pocket
Master compaiono quando ALSA ne rileva il MIDI. Guitarix è il processore
predefinito delle nuove installazioni.

Gli ingressi USB vengono rilevati anche a caldo, con nomi e frequenze letti
da ALSA. Nel routing puoi selezionare un ingresso fra quelli disponibili;
collegare una seconda scheda non cambia quella già scelta. Senza ingressi
USB restano utilizzabili interfaccia Web e riproduzione dei loop salvati.

## Scheda SD pronta: nessuna installazione, nessun monitor

Dalla 5.0.3 le release contengono `fx-kit-X.Y.Z-raspberry-pi3-armhf.img.xz`: sistema,
FX-Kit e plug-in LV2 già installati. Serve una scheda SD da almeno 8 GB, che
viene cancellata per intero.

1. Scrivi il file, senza estrarlo, con Raspberry Pi Imager (**Usa
   personalizzato**, senza applicare personalizzazioni) o balenaEtcher.
2. Togli e reinserisci la scheda nel computer. Nel disco `bootfs` apri
   `fx-kit.txt` e **cambia `wifi_password`**: quella presente, `chitarra2026`,
   è pubblica e chi la conosce può comandare batteria e loop.
3. Metti la scheda nel Raspberry, collega la scheda audio USB e accendi. Al
   primo avvio crea i propri codici, usa tutta la SD, passa in sola lettura e
   si riavvia da solo: attendi qualche minuto senza togliere la corrente.
4. Collega telefono o tablet alla rete `FX-Kit`: si apre la vista da palco.

Per configurare da un computer serve l'indirizzo completo di accesso Web: spegni,
rimetti la scheda nel computer e apri `FX-Kit-accesso.txt` nel disco `bootfs`.
Contiene password e indirizzi, sia dal Wi-Fi sia dal cavo Ethernet; copialo e
poi toglilo dalla scheda.

L'uscita audio è la prima disponibile fra scheda USB, monitor HDMI e presa
cuffie. L'utente è `fxkit`, senza password; SSH resta spento, a meno di mettere
una chiave pubblica in `ssh_key` di `fx-kit.txt` prima del primo avvio.

L'immagine si ricostruisce con `packaging/raspberry/image/build.sh`, partendo
da Raspberry Pi OS Lite a 32 bit e dal pacchetto ARMHF.

## Installazione su un sistema esistente

Verifica che `dpkg --print-architecture` restituisca `armhf` e che
`/etc/os-release` indichi `VERSION_CODENAME=trixie`.
Copia sul Raspberry il pacchetto ARMHF e il relativo file `.deb.sha256` da
`dist/`. Dalla cartella che contiene entrambi i file, verifica il checksum e
installa il pacchetto. Sostituisci la versione nell'esempio se usi un'altra build.

```bash
pacchetto=fx-kit-bundle_1.0.68_armhf.deb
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

## Rete Wi-Fi per il palco

La scheda può creare una propria rete Wi-Fi, senza dipendere da quella del
locale (serve NetworkManager, presente in Raspberry Pi OS):

```bash
sudo raspi-config nonint do_wifi_country IT   # il Paese in cui la usi, una volta
sudo fx-kit-pi-wifi on una-password           # almeno 8 caratteri
```

L'accesso Web (`fx-kit-pi --url`) serve a configurare tutto da un computer;
l'accesso Telefono solo a controllare l'esecuzione e a verificare lo stato.

Accendi anche **Telefono** nell'interfaccia. Chi si collega alla rete `FX-Kit`
viene portato alla vista da palco: scegli quindi una password che conosci solo
tu. La rete torna attiva a ogni avvio e il cavo Ethernet resta utilizzabile.
`sudo fx-kit-pi-wifi off` la rimuove.

## Spegnere senza danni: sistema in sola lettura

Sul palco la corrente si stacca senza preavviso. `protect-image.sh` prepara la
scheda SD perché non sia un problema: il sistema resta in sola lettura e le
modifiche vivono in memoria; loop salvati e impostazioni di FX-Kit stanno in
una partizione separata (`FXDATA`), scritta subito e con journal.

Si esegue su un PC Linux, con la scheda SD inserita ma non montata. Fai prima
una copia della scheda:

```bash
sudo packaging/raspberry/protect-image.sh /dev/sdX 5 -   # 5 GiB al sistema, il resto ai dati
```

Aggiornamenti, plug-in, rete e Wi-Fi si modificano dopo avere sbloccato il sistema:

```bash
sudo fx-kit-pi-root rw && sudo reboot    # modificabile
sudo fx-kit-pi-root ro && sudo reboot    # di nuovo protetto
fx-kit-pi-root status
```

Un loop in registrazione e non ancora salvato va comunque perso. Una scheda SD
può guastarsi anche da sola: conserva una copia dei loop esportati.

## Prova senza scheda (DUT)

`packaging/raspberry/dut/` accende la stessa immagine su un ARM a 32 bit
emulato, in un contenitore Incus: `hook.sh` la adatta, `setup.sh` prepara il
contenitore, `run.sh` è la scheda. Serve per avvio, aggiornamenti e
spegnimenti improvvisi; è troppo lento per giudicare l'audio.

## Configurazione audio

JACK e i ponti USB usano priorità real-time. Il pacchetto configura i limiti
del servizio audio e dei gestori utente senza riavviare sessioni o servizi
di rete; `--no-realtime` è disponibile soltanto per diagnosi.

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

Per l'accesso diretto dalla rete locale, aggiungi `FX_KIT_WEB_HOST=0.0.0.0`
a `~/.config/fx-kit/raspberry.env` e riavvia il servizio. Il comando
`fx-kit-pi --url` restituisce il collegamento completo con il nome `.local`
del Raspberry e il token di sessione. Puoi usare anche il suo indirizzo IP,
conservando porta e token. Senza questa impostazione il server resta locale.
Apri il collegamento completo una prima volta: il browser ricorda l'accesso
anche nelle nuove schede. In modalità LAN il token è conservato nel file
privato `~/.config/fx-kit/web-token`, così il collegamento resta valido dopo
il riavvio del servizio o del Raspberry.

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

Se ingresso e uscita appartengono alla stessa scheda USB, JACK usa il duplex
nativo senza ponte di ricampionamento. `FX_KIT_PI_BUFFER_SIZE` e
`FX_KIT_PI_PERIODS` configurano i buffer; 128 frame e 3 periodi sono una
base a bassa latenza da verificare sulla propria scheda.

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
Il builder Debian compila per ARMHF e scrive in `dist/` il pacchetto e il
relativo file SHA256. La versione del pacchetto è quella di `VERSION` senza suffissi specifici della scheda.
