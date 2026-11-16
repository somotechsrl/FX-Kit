# FX-Kit

Bundle personale delle cinque applicazioni separate: TSMega, Tonelib,
TlZoom, SonicMaster e GLZoom. Un solo pacchetto Debian amd64 include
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

Installazione: `sudo apt install ./fx-kit_0.1.4_amd64.deb`.
Controllo senza aprire hardware: `fx-kit self-test`.
Avvio: `fx-kit`, oppure uno dei cinque launcher.
Il selettore FX-Kit resta aperto quando si avvia un'app. I cinque pulsanti
rimangono disabilitati finché il kit attivo non viene chiuso.
Le cinque finestre condividono la struttura Batteria, MIDImix, editor e
SooperLooper, senza il pulsante Check nell’intestazione; il pannello Batteria mostra l'icona del kit in alto a destra.
L'installazione e l'avvio sono offline: editor, Wine, librerie e motore container
sono inclusi. Non servono Docker, Wine o editor installati sul PC e il launcher
non scarica immagini. Restano esterni il sistema Ubuntu supportato e Ardour.
Le app condividono i controller fisici: aprire un kit alla volta e chiudere
le precedenti installazioni prima di avviare il bundle.

Dati modificabili in `~/.local/share/fx-kit/<app>`; configurazioni originali,
registrazioni e preset già presenti non vengono cancellati. Le configurazioni
audio esistenti sono lette dalla sessione utente. TlZoom e GLZoom prendono
l'audio dagli ingressi del mixer Ardour, selezionati con SOLO nel mixer.
SonicMaster riceve automaticamente l'audio USB stereo dalla Pocket Master
nell'ingresso del looper; Zita ricampiona da 44,1 kHz alla frequenza JACK.
TSMega collega automaticamente l'ingresso USB TS MEGA a ToneLib GFX, poi al
looper. Il menu principale di ToneLib GFX è disabilitato nei due kit GFX.
Tutte e cinque le app collegano automaticamente le uscite stereo alla traccia
`FX-Kit` di Ardour. Il nome viene aggiornato anche nelle configurazioni utente
esistenti; la traccia di ritorno è esclusa dagli ingressi del looper.

GLZoom usa Guitar Lab ufficiale su Wine. Il lancio dell'editor è verificato;
il riconoscimento della pedaliera su Wine richiede ancora collaudo hardware.
Non considerare questa versione una sostituzione già collaudata di TlZoom.

Il pacchetto contiene editor proprietari per uso locale. Le loro licenze
rimangono applicabili: questo progetto non concede diritti di redistribuzione.
I binari, le immagini e i dati personali non fanno parte dei sorgenti Git.
I pannelli Batteria, MIDImix e gli stili comuni sono in `runtime/`; le app
mantengono separati impostazioni, client audio e stato dei propri looper.

Build locale: `python3 packaging/prepare.py`, poi
`sudo docker build -t fx-kit-runtime:0.1.4 .cache-build/context`,
`sudo docker run --rm fx-kit-runtime:0.1.4 self-test`,
`python3 packaging/build_deb.py`.
I sorgenti delle app sono in `apps/`, le parti condivise in `runtime/`.
Il builder richiede l'immagine Wine (`packaging/Dockerfile.wine`) e gli input
locali in `.cache-build/vendor`: ToneLib-GFX, SonicMaster e Guitar Lab.
Il runtime WebKit di compatibilità è conservato in `.cache-build/vendor/tlzoom-legacy`.
Questi input proprietari e i prodotti della build sono esclusi da Git.

Chocolate, in tutti i kit: A = Record (avvia/termina registrazione), B = Dub
(attiva/termina sovraincisione), C = Stop/Restart (ferma, poi riparte dall’inizio),
D = Clear (cancella il loop). Con quantizzazione attiva, Restart attende la
battuta successiva sul clock audio della batteria; se ferma, la batteria viene
avviata automaticamente e il loop entra solo dopo tutte le battute di intro
impostate. Una seconda pressione di C annulla il restart in attesa.
Il controllo «Fade Stop/Clear (s)» nella batteria salva per ciascun kit la durata
della sfumatura di batteria e SooperLooper su Stop e Clear del pedale: da 0 a 10
secondi, predefinito 2; 0 ferma immediatamente. La registrazione o il Dub
vengono chiusi subito; il loop si ferma al termine della sfumatura. I volumi
impostati vengono ripristinati solo dopo la conferma di pausa o cancellazione
del motore audio, evitando ritorni del loop dopo la sfumatura anche con
quantizzazione attiva. Durante la sfumatura ulteriori
pressioni di Stop vengono ignorate; Clear richiede la cancellazione al termine
della stessa sfumatura, senza riavviarla. Lo Stop nella barra batteria sfuma solo
la batteria con la stessa durata.
I pedali usano CC80–83; i rilasci vengono ignorati.

Verifica delle cinque finestre dal checkout, senza hardware:
`/usr/bin/python3 tests/host_gui_smoke.py` (richiede GTK3, Xvfb, Xephyr e Openbox).
Il controllo usa impostazioni e display temporanei e isola le variabili GTK
ereditate da VS Code Snap, evitando conflitti con gli schemi di sistema.
