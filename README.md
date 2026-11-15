# FX-Kit

Bundle personale delle cinque applicazioni separate: TSMega-kit, Tonelib-kit,
TlZoom-kit, SonicMaster-kit e GLZoom-kit. Un solo pacchetto Debian amd64 include
il motore container privato, una sola immagine con runtime Linux e Wine, gli
editor e i launcher. Non scarica pacchetti o immagini durante l'installazione.

Ubuntu 24.04, sessione desktop X11/XWayland, systemd e kernel con supporto
container sono la piattaforma di sistema. Ardour rimane la DAW dell'utente.
Il servizio `fx-kit-engine` ha socket e archivio separati da Docker di sistema;
usa il proprio bridge `fx-kit0` senza modificare firewall o inoltro IP. Le app
usano la rete della sessione per comunicare con Ardour. I membri del gruppo `fx-kit`
possono controllare questo motore privilegiato, come con il gruppo Docker.
Se JACK è già attivo nella sessione viene riutilizzato. Altrimenti il bundle
avvia un container JACK dedicato, che rimane disponibile dopo la chiusura del kit.

Installazione: `sudo apt install ./fx-kit_0.1.0_amd64.deb`.
Controllo senza aprire hardware: `fx-kit self-test`.
Avvio: `fx-kit`, oppure uno dei cinque launcher.
Le app condividono i controller fisici: aprire un kit alla volta e chiudere
le precedenti installazioni prima di avviare il bundle.

Dati modificabili in `~/.local/share/fx-kit/<app>`; configurazioni originali,
registrazioni e preset già presenti non vengono cancellati. Le configurazioni
audio esistenti sono lette dalla sessione utente. Zoom e Pocket Master sono
usati per il controllo; TlZoom, GLZoom e SonicMaster prendono l'audio dagli
ingressi del mixer Ardour. Per selezionare l'ingresso usare SOLO nel mixer.

GLZoom usa Guitar Lab ufficiale su Wine. Il lancio dell'editor è verificato;
il riconoscimento della pedaliera su Wine richiede ancora collaudo hardware.
Non considerare questa versione una sostituzione già collaudata di TlZoom.

Il pacchetto contiene editor proprietari per uso locale. Le loro licenze
rimangono applicabili: questo progetto non concede diritti di redistribuzione.
I binari, le immagini e i dati personali non fanno parte dei sorgenti Git.

Build locale: `python3 packaging/prepare.py`, poi
`sudo docker build -t fx-kit-runtime:0.1.0 .cache-build/context`,
`sudo docker run --rm fx-kit-runtime:0.1.0 self-test`,
`python3 packaging/build_deb.py`.
I sorgenti delle app sono in `apps/`, le parti condivise in `runtime/`.
Il builder richiede l'immagine Wine (`packaging/Dockerfile.wine`) e gli input
locali in `.cache-build/vendor`: ToneLib-GFX, SonicMaster e Guitar Lab.
Il runtime WebKit di compatibilità proviene dall'AppDir di TlZoom-kit.
Questi input proprietari e i prodotti della build sono esclusi da Git.
