# FX-Kit

Bundle personale di sei applicazioni: TSMega, Tonelib,
TlZoom, SonicMaster, GLZoom e Quad Looper. Un solo pacchetto Debian amd64 include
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

Installazione: `sudo apt install ./fx-kit_0.1.9_amd64.deb`.
Controllo senza aprire hardware: `fx-kit self-test`.
Avvio: `fx-kit`, oppure uno dei sei launcher.
Il selettore FX-Kit resta aperto quando si avvia un'app. I sei pulsanti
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
`sudo docker build -t fx-kit-runtime:0.1.9 .cache-build/context`,
`sudo docker run --rm fx-kit-runtime:0.1.9 self-test`,
`python3 packaging/build_deb.py`.
I sorgenti delle app sono in `apps/`, le parti condivise in `runtime/`.
Il builder richiede l'immagine Wine (`packaging/Dockerfile.wine`) e gli input
locali in `.cache-build/vendor`: ToneLib-GFX, SonicMaster e Guitar Lab.
Il runtime WebKit di compatibilità è conservato in `.cache-build/vendor/tlzoom-legacy`.
Questi input proprietari e i prodotti della build sono esclusi da Git.

Chocolate, nei cinque kit con editor: A = Record (avvia/termina registrazione), B = Dub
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

Quad Looper è il sesto kit: quattro motori SooperLooper stereo indipendenti,
senza editor o effetti intermedi. Avvio: `fx-kit quad-looper-kit` oppure
pulsante Quad Looper nel selettore. Il nome tecnico `triple-looper-kit` rimane
compatibile per conservare configurazioni e registrazioni dei primi tre loop.
Selezionare la traccia di ingresso Ardour con SOLO nella barra MIDImix;
il segnale entra nei quattro looper in parallelo e torna alla traccia `FX-Kit`.
Il monitoraggio diretto passa una sola volta. Loop e batteria vengono sommati
dopo i looper. Le quattro sessioni sono separate e vengono riaperte ferme.

Gli altri cinque kit hanno due looper affiancati, con lo stesso pannello e
le stesse funzioni di Quad Looper. Il primo conserva client JACK, routing e
sessione esistenti; il secondo riceve gli stessi ingressi e invia alle stesse
uscite, mantenendo una sola copia del monitoraggio diretto.

Il pannello del looper è condiviso da tutti i sei kit: anello del ciclo,
posizione/durata, livelli IN/OUT, volume del singolo loop in dB e controlli
REC/PLAY, DUB, Stop/Restart e Clear. La barra sopra il riquadro contiene il
micro-manuale Chocolate; didascalie e pulsanti condividono gli stessi sfondi.
DUB entra/esce subito, anche fuori battuta, senza intro o reset. Undo annulla
solo l’ultimo DUB della sessione corrente, anche ancora attivo, e conserva la
registrazione di base. Un loop in pausa resta fermo dopo Undo. Il pulsante «⋯» apre l'interfaccia originale
separata per i parametri avanzati. Quad Looper dispone i pannelli in una griglia
2×2; su finestre strette passa a una colonna e dispone i pulsanti in due righe.
La finestra conserva le dimensioni scelte dall'utente. I controlli della
batteria hanno altezza compatta uniforme, indipendente dalla barra di stato.

Con Sync On ogni nuova registrazione, anche con altri loop in Play, riparte
con l'intro impostata. Durante la preparazione e l'intro i loop
precedentemente in Play attendono in pausa, dopo conferma del motore via OSC. Al primo beat del groove si azzerano batteria e conteggio
e si riallineano i loop già in Play, mantenendo le loro durate indipendenti.
I loop in pausa rimangono in pausa. Stop e Clear agiscono solo sul selezionato
e fermano/azzerano anche la batteria con Sync On; gli altri loop si conservano.
La ripartenza rispetta l'intro e riallinea i loop in Play. Con Sync Off i
trasporti dei loop restano indipendenti dalla batteria.

Chocolate in tutti i kit: A = REC/PLAY, B breve = DUB, B lungo = Undo ultimo DUB,
C breve = Stop/Restart,
C lungo (0,8 s) = Clear del selezionato, D = selezione ciclica (1 → 2 negli altri kit, 1 → 2 → 3 → 4 in Quad Looper).
Le pressioni brevi di B/C vengono riconosciute al rilascio; una pressione lunga
esegue solo Undo/Clear, senza inviare prima il comando breve. Il looper destinatario è quello selezionato quando si preme B/C.

## Pacchetti autonomi per le singole app

Sono disponibili sei installer offline separati: `fx-kit-tsmega`,
`fx-kit-tonelib`, `fx-kit-tlzoom`, `fx-kit-sonicmaster`, `fx-kit-glzoom` e
`fx-kit-quad-looper`. Ogni `.deb` contiene il proprio motore container, una
sola applicazione, le librerie necessarie e una sola copia dei banchi batteria.
Wine viene mantenuto soltanto in GLZoom; il runtime legacy di ToneLib Zoom
soltanto in TlZoom. Non dipendono dal pacchetto completo `fx-kit`.

I pacchetti possono essere installati insieme: file, launcher, immagini,
servizi, socket e directory del daemon hanno nomi distinti. I dati personali
restano negli stessi percorsi per-app; una sola performance può essere attiva
alla volta, anche tra bundle completo e app autonome. Il motore autonomo non
crea un bridge di rete: le applicazioni continuano a usare le interfacce audio
e desktop esplicitamente condivise dal launcher.

Esempio di installazione e avvio:

```sh
sudo apt install ./dist/standalone/fx-kit-quad-looper_0.1.9-1_amd64.deb
fx-kit-quad-looper
```

Le icone autonome hanno il suffisso “(autonomo)”. Dal relativo menu contestuale
si apre il [manuale d’uso PDF](docs/manuale-fx-kit.pdf), installato anche in
`/usr/share/doc/<pacchetto>/manuale-fx-kit.pdf`. Il manuale comprende schermate,
Chocolate, intro/Sync, DUB/Undo, routing JACK, ritorno Ardour `FX-Kit`, MIDImix
e uso delle porte con altre DAW.

Build dal checkout, dopo aver preparato gli input locali e l’immagine completa
`fx-kit-runtime:0.1.9`:

```sh
python3 -m venv .cache-build/pdf-venv
.cache-build/pdf-venv/bin/pip install reportlab
.cache-build/pdf-venv/bin/python packaging/build_manual.py
python3 packaging/build_standalone_debs.py
python3 packaging/validate_standalone_debs.py
```

`--apps <id> ...` limita la build alle app indicate; `--rebuild-images` ricrea
le immagini filtrate. Il builder usa di default il motore privato installato;
`FX_KIT_BUILD_ENGINE` permette di scegliere un endpoint di build diverso.
Le immagini vengono appiattite prima dell’esportazione, evitando che gli
installer includano ancora i layer con gli editor rimossi. Ogni immagine viene
controllata senza rete; la validazione verifica anche interfaccia GTK, hash dei
banchi, assenza di collisioni tra i file dei pacchetti e indipendenza dai layer
del bundle completo.

I risultati sono in `dist/standalone/`: sei `.deb`, manuale PDF, `manifest.json`
con dimensioni in byte, `SHA256SUMS` e rapporto di validazione. Questi prodotti
di build e gli input proprietari rimangono esclusi dal repository Git.
