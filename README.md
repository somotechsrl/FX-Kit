# FX-Kit

> Il branch `rust-migration` contiene il motore Rust condiviso, il desktop Rust GTK 4 con interfaccia condivisa WebKitGTK 6 e il client Web. Architettura e verifiche in [rust/MIGRATION.md](rust/MIGRATION.md).

[Scarica FX-Kit](https://github.com/somotechsrl/FX-Kit/releases/latest) · [Manuale (PDF)](docs/manuale-fx-kit.pdf) · [Manual in English (PDF)](docs/fx-kit-manual-en.pdf)

**Mac, Windows e Raspberry Pi:** scarica la [5.3.5](https://github.com/somotechsrl/FX-Kit/releases/tag/v5.3.5), che corregge l’arresto del motore quando JACK si interrompe. Per Linux l’ultima versione pubblicata è la 5.3.3.

<table>
  <tr>
    <th>Finestra principale</th>
    <th>Routings</th>
    <th>Matrice JACK</th>
    <th>Telefono</th>
  </tr>
  <tr>
    <td width="30%"><a href="docs/images/main.jpg"><img width="100%" src="docs/images/main.jpg" alt="FX-Kit 5.3.6, finestra principale: batteria, Master Loop Control, Elaborazione ingresso con due ingressi in colonna e la catena di Carla, sei Loop, pedaliera A B C D e Audio loop"></a></td>
    <td width="29%"><a href="docs/images/routings.jpg"><img width="100%" src="docs/images/routings.jpg" alt="Routings, schema: entrate, effetti PRE, loop e batteria, Master Out e uscite; l’audio del PC entra nel Master Out, che va in cuffia e a OBS"></a></td>
    <td width="29%"><a href="docs/images/grid.jpg"><img width="100%" src="docs/images/grid.jpg" alt="Routings, matrice JACK: l’audio del PC collegato a Master Out, con il volume di ogni collegamento e i pulsanti Separa per dividere le coppie stereo"></a></td>
    <td width="12%"><a href="docs/images/phone.jpg"><img width="100%" src="docs/images/phone.jpg" alt="Vista Telefono: riquadri di batteria, Master, ingresso e sei loop, con i pulsanti A B C D della pedaliera"></a></td>
  </tr>
</table>

Clic su un'immagine per vederla a grandezza piena.

## Demo

[![Demo di FX-Kit: chitarra dal vivo con batteria e loop](docs/images/demo.jpg)](https://github.com/somotechsrl/FX-Kit/raw/main/docs/demo/fx-kit-demo.mp4)

Chitarra dal vivo con batteria Funk a 98 BPM e quattro loop sincronizzati
(FX-Kit 4.4.10, 4 minuti e mezzo, con audio). [Scarica il video](https://github.com/somotechsrl/FX-Kit/raw/main/docs/demo/fx-kit-demo.mp4)
(MP4, 9,7 MB).

**FX-Kit GUI** apre l’interfaccia in una finestra desktop (`fx-kit-gui`).
**FX-Kit Web** apre il client Web nel browser (`fx-kit-web`).
Entrambi i client possono restare aperti e controllano lo stesso motore
nativo via HTTP locale su `127.0.0.1:17890`. Il primo client avvia
il motore se necessario. Anche `fx-kit server` può avviarlo direttamente.

Il motore gestisce audio, MIDI e salvataggi. Chiudere la finestra o la scheda
lascia continuare la performance. Il pulsante **Motore**, prima di **Routings**,
arresta o riavvia l’audio per entrambi i client. I controlli audio sono
disabilitati a motore fermo. Per chiudere anche il server locale usa
`fx-kit stop-server`.
Il server audio non crea finestre GTK e funziona anche senza una sessione
grafica. Gli editor dei produttori si aprono sul desktop se il motore è stato
avviato da una sessione grafica. `fx-kit tlzoom-kit` apre la stessa GUI nativa.
FX-Kit è sviluppato e distribuito esclusivamente per Linux.

Nelle interfacce desktop e Web, i nodi di **Routings** permettono di attivare
il PLAY degli ingressi e commutare l’effetto PRE selezionato. I nodi delle uscite includono volume e VU stereo.

Routings identifica esplicitamente il ponte desktop **PipeWire**, anche
quando usa il servizio compatibile PulseAudio, sia in ingresso sia in uscita.

Su Linux AMD64, il bundle include il motore, la GUI desktop e il lanciatore
Web. Scarica il pacchetto dalle [release di FX-Kit](https://github.com/somotechsrl/FX-Kit/releases)
e installalo dalla cartella in cui lo hai salvato.

```bash
sudo apt install ./fx-kit-bundle_1.0.84_amd64.deb
```

Per Raspberry Pi 3 Model B+ con Raspberry Pi OS a 32 bit, consulta la
[guida al pacchetto ARMHF](packaging/raspberry/README.md). Per usarlo senza
installare nulla c'è una scheda SD già pronta, da scrivere e accendere.

Per NanoPi NEO H3 con 512 MB e Debian 13 a 32 bit, consulta la
[guida al bundle ARMHF](packaging/nanopi/README.md): è lo stesso pacchetto del Raspberry.

Un'unica applicazione GTK per una performance con sei loop indipendenti,
master, batteria, ingressi JACK e controller effetti. La tendina Dispositivo
sceglie **Nessuno (bypass)**, **Zoom G Series**, **Pocket Master**, **Guitarix**,
oppure **Carla**. Con **Nessuno (bypass)**, primo della lista,
l'ingresso raggiunge loop e monitor senza effetti PRE. La scelta viene conservata
per l'avvio successivo.

Patch, selezione effetti e On/Off si gestiscono dal pannello comune o da
Chocolate. Il nome della patch è evidenziato in alto a destra. Cliccando una
scheda si aprono i parametri della patch corrente: popup condiviso per i modelli
supportati di Zoom, Pocket Master, Guitarix e Carla; finestra propria per i plug-in
con troppi parametri, come ToneLib GFX.
Le modifiche vengono validate e rilette dal dispositivo. Il controller non invia
comandi di salvataggio dei preset alle pedaliere.

**Apri editor** apre Guitarix o Carla.
Con **Carla** la catena si compone nel pannello: **Aggiungi effetto** apre l’elenco di tutti i
plug-in riconosciuti da Carla sul PC che esegue FX-Kit (LV2, VST2, VST3, LADSPA,
DSSI, JSFX, SF2/SFZ e quelli interni), con ricerca, categoria, formato, preferiti
e usati di recente; un clic aggiunge in fondo. Le schede si trascinano con il
mouse, con il dito tenendole premute un istante oppure con Alt+frecce.
Ogni scheda ha quattro pulsanti: accensione (un plug-in spento si ferma e la catena
resta muta), bypass (il suono passa senza quell’effetto), finestra
(apre la GUI del plug-in, se ne ha una) e cestino; **Annulla
rimozione** riporta l’ultimo plug-in con le sue regolazioni.
La catena si salva da sola. Se un plug-in ferma Carla mentre viene aggiunto, torna
la catena precedente.
ToneLib GFX è un plug-in della catena Carla come gli altri: installalo e attivalo
con l’installer ufficiale, aggiungilo con **Aggiungi effetto** e clicca la sua scheda per aprirne
la finestra. Gli ingressi e le scene che usavano il vecchio dispositivo «ToneLib
GFX» passano da soli a una catena Carla con GFX e le stesse impostazioni; la
catena Carla precedente resta in `session.before-gfx.carxp`.
**Zoom G Series** è provato con la G5n; altri modelli Zoom possono non essere
riconosciuti. Gli editor ToneLib Zoom e SonicMaster si possono avviare separatamente. FX-Kit controlla
Zoom e Pocket Master direttamente via USB MIDI.

L'audio rimane locale: JACK, SooperLooper e GStreamer; nessun Web Audio.
Pocket Master usa il proprio ingresso USB a 44,1 kHz, adattato ai 48 kHz del
kit. In **Routings**, il clic su un nodo di entrata seleziona un solo ingresso alla volta, anche con Pocket Master;
disattivandolo nessun ingresso entra nel kit. Il clic su un nodo di uscita sceglie una sola destinazione, indipendente dall’ingresso.
Guitarix e Carla elaborano la stessa sorgente prima dei loop. Non è
presente una seconda tendina audio. La batteria viene miscelata dopo i loop,
senza essere registrata. I ritorni del kit sono esclusi dagli ingressi.

**Routings** mostra nell’albero tutti gli ingressi e le uscite disponibili,
anche scollegati. Un segno di spunta e il verde identificano la scelta attiva in ciascuna direzione.
Le scelte vengono conservate; se una porta selezionata scompare il kit attende il suo ritorno.
Le coppie di uscita stereo sono una singola scelta. Disattivando l’uscita attiva si silenziano loop e batteria.
Prima di una scelta esplicita si conserva il ritorno su Ardour o l’uscita predefinita del PC. Si riusa JACK quando è attivo; altrimenti viene
avviato JACK interno e collegato a PipeWire (anche tramite il servizio Pulse
compatibile) oppure ad ALSA. Non si avvia Ardour automaticamente.

Carla usa un rack stereo isolato, prima dei loop. **Apri editor** permette di
aggiungere plugin e modificarne i parametri. B seleziona il plugin, C lo
attiva o disattiva; la scelta patch non è disponibile per la singola sessione
Carla. Nei parametri di un plugin compatibile, **Apri GUI** apre la sua finestra
originale sul desktop. Usa **Carica progetto…** nel pannello Elaborazione ingresso per sostituire il progetto
con un file `.carxp` e **Salva progetto…** per esportare quello corrente.
La sessione viene salvata e ripristinata automaticamente in
`state/native-rust/carla/session.carxp` nella cartella dati del kit. Anche chiudendo
la finestra dell'editor, il motore continua a elaborare l'audio.

Carla legge i plugin del PC (LV2, LADSPA, VST2, VST3 e DSSI) da cartelle
condivise in sola lettura, insieme ai relativi dati. La raccolta non viene
ricopiata nel pacchetto. Le librerie necessarie sono incluse nel runtime;
in Carla usa **Add Plugin → Refresh** per aggiornare il catalogo.

I plugin LV2 che caricano un file, come il modello di **Neural Amp Modeler**,
mostrano nel pannello parametri una riga con il nome del parametro, l'elenco
della libreria e **Importa**. La libreria si trova in `state/plugin-files`
nella cartella dati del kit; Importa vi copia un file scelto dal computer da
cui usi il pannello, anche via Web, e lo carica subito nel plugin. Il pannello
mostra il file attivo anche quando è stato scelto dalla GUI nativa. Funziona allo stesso modo su Linux e Windows: su Windows il
bundle LV2 di Neural Amp Modeler non ha una GUI nativa e il modello si sceglie
solo da qui.

## Chocolate

D breve seleziona la funzione successiva, D lungo la precedente; i due pulsanti mostrano il nome della destinazione. Il titolo di ciascun pannello seleziona lo stesso contesto.
Tutti i comandi Chocolate sono concentrati nella barra inferiore, con tre file A–D per pressione breve, lunga e doppia. La barra mostra il contesto selezionato e resta visibile anche durante lo scorrimento. Il tasto premuto sulla pedaliera illumina il riquadro corrispondente: prima Breve, poi Lungo quando scatta la pressione lunga.
Il pannello attivo ha la cornice verde acqua e uno sfondo leggermente tinto dello stesso colore.

| Contesto | A | B | C |
| --- | --- | --- | --- |
| Loop | REC/PLAY; lungo Clear | DUB; lungo Undo | Pause On/Off; lungo Stop con fade |
| Master | Play | Sync On/Off | Pause On/Off; lungo Stop con fade |
| Batteria | Start | Sync On/Off; lungo Fill | Pause On/Off; lungo Stop con fade |
| Ingresso | Ingresso successivo; lungo Patch successiva (dopo l’ultima torna alla prima) | Effetto successivo; lungo precedente | On/Off (con Carla: Bypass; lungo On/Off) |
| Routings | Ingresso successivo; lungo precedente | PLAY On/Off | — |

Il **Fill** (B lungo nella Batteria) suona il fill del groove al posto della battuta successiva e poi il suo crash di atterraggio, senza cambiare la frase.

**Programma** e **Ripristina**, nell’intestazione della barra Chocolate, configurano il Chocolate USB standard (SINCO, modalità U). Programma scrive il profilo FX-Kit: modo Custom CC, canale 1, A–D = CC80–83 momentanei (127 alla pressione, 0 al rilascio). Prima di scrivere legge l’intera area delle impostazioni e la salva in `state/chocolate`; la prima copia resta come `original.json`. Sono scritti solo modo, canale e le quattro coppie CC/latch, ciascuno verificato con una rilettura; in caso di differenza la procedura si ferma. Ripristina riscrive le impostazioni originali. Durante la programmazione i tasti del Chocolate sono ignorati; Chocolate Plus e Bluetooth non sono supportati.

Con Plettro attivo e selezionato in **Elaborazione ingresso**, C doppio avvia o ferma Esercizio. Premi C una seconda volta entro 250 ms dal rilascio, oppure fai un solo clic su **C → Doppio**. C breve conserva il bypass e C lungo On/Off. La finestra di attesa vale soltanto sui tasti con un doppio comando disponibile. Gli altri slot della fila Doppio restano liberi. La configurazione è in `chocolate_double_bindings` e identifica il parametro per nome.

Le pressioni lunghe durano 0,8 secondi. Il circolo del master segue il loop
registrato più lungo; senza loop usa l'avanzamento della batteria.
Nel contesto Routings, A evidenzia la sorgente candidata senza cambiare l’audio;
B attiva o disattiva il suo PLAY. La navigazione include tutti gli ingressi fisici disponibili. D conserva il cambio di contesto.

## Ingressi e effetti PRE

Ogni ingresso acceso nei Routings ha i propri effetti PRE. Il pannello **Elaborazione ingresso** mostra una scheda per ogni ingresso acceso, intitolata con il nome dell’ingresso (rinominabile, al massimo 24 caratteri), con indicatore di segnale. Suona solo l’ingresso selezionato, gli altri restano muti; la scheda selezionata riceve i comandi del pannello e del Chocolate (A ingresso successivo, A lungo patch successiva, entrambi a rotazione).

- **On/Off** spegne gli effetti di Guitarix e Carla: l’ingresso passa diretto e il processore si ferma, conservando il dispositivo. Ogni ingresso usa istanze proprie (client JACK, porte MIDI/RPC e stato in `state/pre-fx/<n>`).
- **Zoom G Series** e **Pocket Master** hanno una sola istanza: servono un solo ingresso acceso alla volta e nella tendina risultano occupati dall’altro ingresso.
- Senza effetto attivo il pannello mostra l’ingresso con «Bypass».
- Un ingresso spento conserva le impostazioni e non avvia processori né stadi JACK: nessun consumo di CPU o memoria. Si ricordano fino a 16 ingressi (`pre_channels` nel kit).
- Una porta fisica appartiene a un solo ingresso acceso: accendere una coppia stereo spegne gli ingressi singoli che la usano; unire due porte già accese separatamente è rifiutato.
- Le scene salvano dispositivo, impostazioni e progetto Carla di ogni ingresso; il primo resta nel formato precedente.
- **Master Out**, in Routings tra i loop e le uscite, è il mix di tutto ciò che si ascolta, con il proprio volume e indicatore di livello. Nella Matrice JACK riceve anche altre sorgenti, per esempio l’audio del PC; tutte le uscite accese, OBS compreso, ricevono lo stesso mix, ognuna con il suo volume.
- Ogni ingresso ha un **volume dopo gli effetti PRE**, con indicatore di livello, nel pannello Elaborazione ingresso e nel suo blocco in Routings.

## Portare i loop nel DAW di IntervalsMaster

**IntervalsMaster**, nell’intestazione, collega FX-Kit al tuo account con il codice mostrato dalla pagina «FX-Kit» del sito. Si suona e si registra qui, con la pedaliera; poi la pagina del sito legge BPM, metro, batteria e loop e li importa nel DAW: la batteria come traccia modificabile, i loop su tracce separate oppure uniti in una sola con i volumi e i pan di FX-Kit. Il sito non può suonare, registrare o cambiare impostazioni. Ogni loop può durare al massimo 120 secondi; se manca Internet, l’invio riprende al ritorno. Il collegamento si toglie da entrambe le parti. Usa `https://intervalsmaster.com`; per un’altra installazione si scrive il suo indirizzo nel campo **Sito** (senza `https` solo su questo computer).

## Telefono o tablet come telecomando

L’accesso Web è l’interfaccia completa e serve a configurare: schede, Routings, effetti, pedaliera, file. L’accesso Telefono serve solo a controllare l’esecuzione e a verificare lo stato.

**Telefono**, nell’intestazione, accende l’accesso dalla rete locale e mostra un codice QR: inquadrandolo si apre nel browser la vista da palco, con batteria, Master, ingresso, loop e i pulsanti A–D della pedaliera. L’accesso è spento finché non lo accendi; usa una porta separata (17891, o un’altra se occupata) e un codice proprio, che scade quando lo spegni. Dal telefono si suona e si avvia il motore, ma non si raggiungono file, Routings e impostazioni. Il collegamento non è cifrato: usalo su una rete fidata.

## Schede audio e parametri JACK

FX-Kit rileva da solo le schede audio USB e le uscite HDMI con un monitor collegato, anche se vengono collegate durante la sessione, e apre i relativi ponti JACK (`zita-a2j`/`zita-j2a`, dipendenza del pacchetto). Gli ingressi sono sempre disponibili; un’uscita si apre quando la scegli in Routings, per non esaurire la banda del bus USB condiviso. In Routings ogni scheda compare con il suo nome fisico breve (per esempio «TSMEGA», «UMC404HD 192k»). Non servono script o driver personalizzati.

**I parametri di JACK non si impostano in FX-Kit.** Frequenza di campionamento, dimensione del buffer (frame per periodo) e driver vanno configurati con gli strumenti di JACK, ad esempio **QjackCtl** (o `jack_control` per jackdbus), e restano salvati nella configurazione di JACK. FX-Kit li legge e li mostra nell’intestazione; i ponti seguono la frequenza di JACK e ricampionano le schede che non la supportano. Su Windows FX-Kit avvia JACK in duplex sui dispositivi audio predefiniti di Windows e lo riavvia quando cambiano. Se una scheda appena collegata non è ancora pronta, JACK parte con la sola uscita e FX-Kit ritenta il duplex fino a tre volte. Il JACK per Windows apre una sola scheda di ingresso e una di uscita alla volta.

## Interfaccia

I controlli dei SooperLooper sono su una sola riga: ciclo, Pan L/R e volume. Anche Batteria usa questa disposizione; nel Master il cerchio è in basso a sinistra e Fade in basso a destra. La barra Chocolate segue subito i pannelli, con quattro gruppi incorniciati A–D: la lettera compare una sola volta in un badge circolare colorato; Breve è sopra e Lungo sotto. I messaggi della barra standard condividono la riga inferiore di Chocolate con la connessione: spazio stabile per due righe, scorrimento interno e nessuna sovrapposizione ai loop. La finestra desktop adatta la propria altezza iniziale al contenuto.

Gli editor desktop si aprono in finestre separate: chiudendole l’effetto continua a suonare e «Apri editor desktop» le riapre.

**REC/PLAY** registra se il loop è vuoto e chiude la registrazione se REC è già attivo. Se esiste già una registrazione, riavvia PLAY dall’inizio: alla prossima battuta con Sync attivo, immediatamente con Sync disattivato. Per incidere una nuova base, cancella prima il loop con Clear. Nei contesti dei looper, **A lungo** è **Clear**. Lo schema è uguale per loop e Master: **A** suona e riparte sempre dalla battuta, **B** ha le funzioni speciali, **C breve** è **Pause On/Off** e **C lungo** è **Stop con fade** (sfumatura Fade del Master). Pause On/Off mette in pausa all’istante, ignorando Fade, e riprende dallo stesso punto senza attendere la battuta; per tornare in battuta premi A (REC/PLAY nei loop, Play nel Master, che riparte dalla battuta anche durante la pausa). Nel Master **B** commuta **Sync On/Off** come il pulsante Sync. Prima del volume, ogni loop ha un knob **Pan L/R** con scatto magnetico sul centro **C**; un doppio clic lo ricentra. Il pan agisce in tempo reale e si conserva nelle sessioni e nelle scene.

La riga superiore contiene **Batteria** e **Master Loop Control**, con altezze uniformi. Allargando o restringendo la finestra i pannelli si ridispongono mantenendo questo ordine. Batteria mostra Kit, Genere e Groove sulla prima riga; BPM, Battute, Intro e Fill sulla seconda. Batteria e SooperLooper mostrano il cerchio di esecuzione in basso a sinistra e il volume a destra. Nel Master il cerchio è in basso a sinistra; Sync e Fade sono in basso a destra. I comandi di trasporto sono nella barra Chocolate.

Il blocco Ingressi è sostituito dai nodi selezionabili nell’albero di **Routings**, utilizzabili con clic, touch e tastiera. Le entrate sono porte di cattura JACK, senza uscite di Ardour o degli effetti. Le destinazioni sono uscite audio fisiche, il ponte audio del PC e la traccia di ritorno «FX-Kit» di Ardour. Cambiare scelta scollega la precedente soltanto dal kit; le connessioni delle altre applicazioni restano gestite dall’utente.

Effetti occupa una riga propria; seguono i sei pannelli compatti **Loop 1…6**, affiancati sulla stessa riga da 1200 px di larghezza; sotto si dispongono su due righe pari (tre colonne, poi due) e in una colonna sotto 420 px. Il tempo è nell'intestazione; Undo e Cancella sono nella barra Chocolate, senza comandi duplicati nei pannelli. Il Master mostra lo stesso circolo dei loop, in basso a sinistra. La barra Chocolate segue il contesto selezionato. Le schede effetti mostrano il nome e il pulsante On/Off, cliccabile con il mouse o attivabile da tastiera e touch. La barra Chocolate controlla l’effetto selezionato. Le righe di effetti scorrono dentro uno spazio stabile, con le schede interamente visibili. Pulsanti, campi e selettori condividono le stesse dimensioni compatte.

L’header è riquadrato e, sotto il titolo FX-Kit, ospita Motore, Routings, Tuner, lingua, contatore battuta/beat e connessione FX. La barra inferiore è riquadrata, con il titolo Chocolate, il contesto attivo e la connessione Chocolate in basso a destra; contiene soltanto i comandi e lo stato operativo, senza linee di separazione.
Routings apre una finestra indipendente, ridimensionabile e massimizzabile, con i soli flussi audio da sinistra a destra: entrate, elaborazioni e uscite, batteria compresa. I blocchi di ogni colonna sono centrati verticalmente. I canali stereo sono uniti in un flusso logico con diramazioni e linee ortogonali dagli angoli smussati. Sono visibili tutti gli ingressi fisici, anche inutilizzati, e i collegamenti effettivi del kit. I flussi convergono su una linea comune prima di ogni uscita. La batteria resta visibile anche da ferma, con bordo tratteggiato quando non ha collegamenti audio. Il popup Tuner legge il segnale
pulito dell’ingresso selezionato, prima degli effetti, con
riferimento A4 a 440 Hz, frequenza e scarto in cent. L’acquisizione termina alla
chiusura del popup; senza PLAY non entra alcun segnale.
La finestra segue l'altezza del contenuto e scorre su schermi più piccoli.
Le informazioni complete si aprono con i pulsanti «i». Gli esiti operativi
usano la barra di stato generale in fondo alla finestra, sempre visibile e con dimensioni stabili.
La connessione FX è nell’header; la connessione Chocolate è in basso a destra nel suo riquadro.

## Audio dei loop

Il pannello **Audio loop**, a destra della barra Chocolate e separato dai suoi comandi, importa ed esporta **solo l’audio** di un loop, senza scene né impostazioni, tramite `load_loop` e `save_loop` di SooperLooper. Il selettore Loop segue il pannello selezionato e si può cambiare a mano; il formato scelto viene ricordato.

- **Importa loop** accetta WAV, FLAC, OGG Vorbis, Opus, MP3 e AIFF. Il motore converte il file con libsndfile in WAV stereo alla frequenza di JACK (libsamplerate se serve). Con Sync attivo l’audio viene troncato a battute intere di tempo e metro correnti, come una registrazione REC Sync: almeno una battuta; se all’ultima battuta manca meno del 5% (arrotondamenti dei codec) viene completata con silenzio. Senza Sync conserva la durata originale, entro la memoria del loop. Il loop deve essere fermo o vuoto e resta in pausa, pronto per REC/PLAY; la barra di stato indica battute e durata, per esempio «Loop 6 · importato · 9 batt. · 10.12 s / 10.30 s».
- **Esporta loop** salva l’audio del loop nel formato scelto (WAV e FLAC a 24 bit, OGG Vorbis, Opus, MP3, AIFF). Concludi prima REC, DUB e sfumature.

I file temporanei della conversione stanno in `state/loop-audio` e vengono rimossi a fine trasferimento.

## Loop salvati

Nel **Master Loop Control** i comandi sono allineati a sinistra: **Nuovo**, **Carica**, **Salva**, **Elimina**, **Importa**, **Esporta**. Nuovo chiede conferma, azzera tutte le tracce correnti e svuota il nome. I loop salvati restano disponibili. **Loop salvato** elenca sempre tutti i salvataggi; **Nome del loop** serve per salvarne uno nuovo. Salva con lo stesso nome per sovrascrivere quella voce; un nome nuovo crea un nuovo salvataggio. Sono conservate fino a sei tracce WAV con le sessioni SooperLooper, le impostazioni della batteria e degli effetti PRE supportati. I routings restano indipendenti: ingressi, uscite, connessioni e livelli correnti non vengono salvati né modificati dal caricamento, anche per i vecchi loop. Concludi REC, DUB e sfumature prima di salvare; ferma il Master prima di caricare. Il caricamento verifica i WAV e conserva una copia di recupero dello stato precedente. Esporta chiede cartella e nome del file, proponendo il nome della scena, e trasferisce la voce salvata selezionata in un archivio `.fxloop` con audio e impostazioni. Importa aggiunge l’archivio alla libreria senza cambiare l’audio corrente; se il nome esiste già aggiunge un suffisso numerico. Premi Carica per usare il loop importato. I dati sono in `state/performances`. Le scene con meno di sei tracce restano compatibili: gli slot aggiuntivi vengono svuotati. Le scene con più tracce caricano le prime sei; le tracce aggiuntive restano conservate negli archivi.

L’archivio `.fxloop` contiene la **voce già salvata**, quindi premi **Salva** prima di esportare le modifiche correnti. Nella GUI, Esporta apre la finestra di salvataggio; nel browser supportato usa il selettore di destinazione del browser. Il nome proposto deriva dalla scena ed è modificabile. L’importazione conserva i nomi esistenti aggiungendo un suffisso numerico e richiede **Carica** per applicare la scena.

L’esportazione non è una copia completa dell’installazione: **routings, ingressi, uscite e livelli del mixer sono esclusi**. I livelli dei singoli loop contenuti nelle sessioni restano salvati. Carla conserva il progetto PRE; i plugin e le loro risorse esterne devono essere disponibili sul PC di destinazione. Gli altri dispositivi richiedono i modelli compatibili.

Il clock MIDI segue la posizione audio a ogni battuta. Sync tronca la coda oltre il confine musicale senza modificare i WAV originali. La batteria attende il collegamento audio prima dell’intro.

Carla conserva il progetto completo; le pedaliere richiedono i modelli originali del preset. Scalette e integrazione MIDImix sono state rimosse; i dati precedenti restano sul disco.

## Installazione e aggiornamenti

FX-Kit viene distribuito e installato esclusivamente con un unico `.deb` completo: **fx-kit-bundle** include motore, GUI desktop e lanciatore Web. Non vengono più prodotti pacchetti separati per questi componenti.

Il `.deb` installa il motore nativo in `/opt/fx-kit`, senza Docker o altri
container: SooperLooper con le patch FX-Kit e la libreria Carla corretta sono
inclusi, mentre JACK, Guitarix, Carla e GStreamer arrivano dai pacchetti
Ubuntu 24.04 indicati nelle dipendenze. Motore, JACK e ponte isolato girano
come servizi utente di systemd (`fx-kit-server`, `fx-kit-jack`,
`fx-kit-bridge`). Avvio: `fx-kit` oppure l'icona FX-Kit nel menu. Verifica
dipendenze: `fx-kit self-test`.

L'aggiornamento dalle versioni con runtime container (fino alla 1.0.70) ferma
e rimuove il vecchio servizio `fx-kit-engine` e le sue immagini in
`/var/lib/fx-kit`; registrazioni e impostazioni restano nella home.

Le registrazioni, i preset personali e le configurazioni rimangono dell'utente.
L'identificatore interno `tlzoom-kit` è conservato per riutilizzare i loop già
presenti in `~/.local/share/fx-kit/tlzoom-kit/kit`. La scelta dispositivo è in
`~/.config/fx-kit/device.json`.

NAM e la relativa GUI restano plugin locali dell'host, esclusi dal bundle.
Per ricostruire la versione 0.2.3 verificata con Carla, compresa la GUI X11,
usare `python3 packaging/build_nam.py`: le revisioni dei sorgenti e dei
sottomoduli sono fissate; dipendenze di compilazione e percorsi sono descritti
nello script. La compilazione non installa né sovrascrive i plugin dell'host.
Il binario upstream precompilato 0.2.3 ha riprodotto un crash di Carla al
ripristino del modello; la build locale con il toolchain di sistema ha superato
caricamento dei modelli, apertura/chiusura GUI e ripristino del progetto.
Verificare il risultato con JACK e dati isolati prima dell'installazione:

```bash
python3 packaging/validate_audio_runtime.py \
  --nam .cache-build/nam/neural_amp_modeler.lv2 --nam-model /percorso/modello.nam
```

## Branch e piattaforme

`common` contiene motore, protocolli e interfaccia condivisi. `debian` riceve
le modifiche comuni e contiene l’integrazione Linux. `main` conserva la versione
stabile verificata. Le correzioni condivise vanno sviluppate in `common` e
integrate in `debian`.

La matrice in `packaging/targets.json` contiene Debian / Linux AMD64, Windows 11 x64 e macOS 11 o successivo su Mac Intel.
Raspberry Pi 3 B+ (Raspberry Pi OS a 32 bit) e NanoPi NEO H3 usano un unico
bundle Linux ARMHF, descritto nella [guida Raspberry Pi](packaging/raspberry/README.md).
Il percorso ARM64 non è più prodotto; le release storiche restano invariate.
Windows 11 x64 usa il motore Rust condiviso e un unico MSI con JACK2,
SooperLooper e interfaccia Web. La [guida di build Windows](packaging/windows/README.md)
descrive le funzioni del profilo e il confezionamento. Nel menu Start,
**FX-Kit - Plug-in audio** spiega come installare i plug-in x64 e importare
i progetti Carla. I collegamenti di avvio aprono FX-Kit senza mostrare la
console PowerShell. Ogni architettura
Linux usa un unico pacchetto completo.

Su Mac Intel un unico pacchetto `.pkg` installa FX-Kit.app con JACK2, SooperLooper e Carla: la [guida macOS](packaging/macos/README.md) descrive installazione, limiti e build.

## Release Linux

Le [release Debian](https://github.com/somotechsrl/FX-Kit/releases?q=debian%2Fv)
usano i tag `debian/v<versione>`. Le release storiche rimangono invariate.
Ogni nuova distribuzione usa soltanto il pacchetto completo e i checksum;
i pacchetti locali non vengono caricati automaticamente su GitHub.

## Sviluppo

Un solo motore comune in `runtime/`; le differenze fra dispositivi sono profili
espliciti e adapter MIDI. La sorgente del bundle è `apps/tlzoom-kit`; le altre
sorgenti storiche non vengono incluse nel pacchetto. La build parte da Ubuntu
24.04 pulito: l'immagine `fx-kit-runtime` serve solo in fase di build e per i
test audio privati; `build_deb.py` ne estrae i binari nativi collaudati
(motore, SooperLooper, libreria Carla, ponti JACK) per il pacchetto.

```bash
python3 packaging/prepare.py
docker build --network host -t "$(python3 packaging/versioning.py image)" .cache-build/context
python3 packaging/build_deb.py
```

Per preparare una release stabile usa `python3 packaging/versioning.py next --write`.
Il livello si calcola da solo rispetto all’ultima release pubblicata (tag `v*`):
**major** se è stato rimosso o rinominato un comando API (`Command` in
`rust/core/src/api.rs`) o un’impostazione salvata (`Preferences`, `Channel`,
`Profile`), **minor** se ne è stato aggiunto uno, altrimenti una versione
**interna** (patch); raggiunto il livello richiesto, le build successive sono
interne. Il motivo della scelta appare sullo standard error. Il comando aggiorna
anche gli esempi di installazione; `next patch|minor|major --write` forza il
livello. Esegui `git fetch --tags` prima di
allocare una release se i tag locali potrebbero essere indietro.

Per una build di sviluppo, esegui `export FX_KIT_VERSION="$(python3 packaging/versioning.py snapshot)"`
prima della build, dei test e del confezionamento. Debian ordina la snapshot
dopo la precedente release stabile e prima di quella a cui la snapshot è
destinata. La versione del motore attivo appare nel titolo della finestra.

Il builder usa `FX_KIT_BUILD_ENGINE` per selezionare il daemon di build.
La documentazione PDF viene generata con `packaging/build_manual.py`.
Test unitari: `PYTHONPATH=runtime /usr/bin/python3 -m unittest discover -s tests`.
I test GTK e audio in `tests/` usano display e motori isolati.

## Prova JACK isolato

Con il JACK del desktop già attivo a 48 kHz, ferma prima la riproduzione,
poi esegui `fx-kit stop-server` e `fx-kit server-isolated`. Riapri FX-Kit.
In QjackCtl o Ardour vedrai un solo client `FX-Kit`, con due ingressi e
una coppia di uscite per ogni destinazione attivata. **Routings** mostra
gli ingressi e le uscite del JACK desktop insieme al percorso interno.
Puoi selezionare le porte e regolare il volume di ogni uscita da FX-Kit.
Il ponte sperimentale richiede un buffer JACK di massimo 1024 frame e aggiunge
buffering tra i due grafi.

Per tornare al grafo condiviso esegui `fx-kit stop-server` seguito da
`fx-kit server` e riapri FX-Kit. Le due modalità usano preferenze di routing
separate e condividono registrazioni, preset e scene.

La tendina nell’header cambia fra **Italiano** e
**English** nel client desktop e in quello Web. I cataloghi condivisi dal
pacchetto sono in `runtime/locales`.

## Icona

L'icona nuova è in `assets/icons/fx-kit.png`, con varianti per dock e menu.
Generata con imagegen integrato: pedaliera grafite, quattro footswitch con
accenti verde acqua, oro, corallo e grigio, onda luminosa a forma di infinito,
incisione FX, sfondo trasparente. Il prompt completo è in
`assets/icons/design.txt`.

La colonna Entrate di Routings si adatta automaticamente al numero di canali e allo spazio verticale disponibile: compatta righe e spazi senza nascondere ingressi, con scorrimento se necessario. La finestra cresce o si riduce quando cambia l’inventario delle porte. Routings mantiene fisse dimensioni, colonne e ordine dei nodi quando cambiano le connessioni: si aggiornano solo connettori e indicatori. Batteria è sotto Effetti nella stessa colonna. Le uscite mostrano il nome JACK, senza elenco dei canali; i dettagli delle porte rimangono consultabili.

Ogni uscita in Routings ha un VU stereo post-volume e un controllo da silenzio a 0 dB. Il livello è memorizzato per la destinazione e viene ripristinato quando la selezioni; resta attiva una sola uscita. Il volume agisce sul mix finale del kit, senza modificare le registrazioni. I controlli sono presenti anche sulle uscite inattive e non spostano i nodi. Anche Monitor, ogni loop e la Batteria hanno nel proprio box la manopola volume con indicatore di livello; per loop e batteria è la stessa del pannello principale. Il volume del Monitor, da silenzio a +6 dB, regola solo l’ascolto diretto degli ingressi e viene conservato. Tutte le manopole si regolano anche con la rotella del mouse, senza cliccarle; con Maiusc il passo è fine.

## Registrazione multitraccia sincronizzata

Con Sync attivo e batteria già in riproduzione, REC su un loop vuoto attende sempre il prossimo inizio del giro sincronizzato, senza ripetere l’intro né fermare o riavviare le altre tracce. Il riferimento è il loop più lungo in Play (altrimenti la frase della batteria). Una seconda pressione di REC o Stop annulla l’attesa senza interrompere la base. Solo a batteria ferma REC avvia la batteria con l’intro normale. Con Sync Off il REC rimane libero. Dalla 4.0.0 non esiste più l’opzione Loop Restart per traccia.

## Cambio dispositivo durante la riproduzione

Il cambio di Dispositivo chiude il motore effetti precedente e avvia quello scelto, per risparmiare memoria e CPU. Loop e batteria continuano a girare; JACK e i bridge zita non vengono riavviati. Restano attive soltanto le istanze degli effetti accesi: un ingresso spento o con PRE su Off non avvia alcun motore né stadio di volume.

## Continuità degli indicatori grafici

Circoli, VU meter e tempi continuano ad aggiornarsi anche se il gestore grafico X11 perde una conferma di visualizzazione. Il disegno usa il clock locale di GTK senza attendere quella conferma. Questa impostazione riguarda soltanto le finestre dell’app: audio, JACK, bridge e registrazioni restano indipendenti.

I popup di primo livello del client si aprono in finestre separate non modali: Routings può restare aperto mentre usi Main. I dettagli aperti dentro una finestra restano modali. La catena Effetti PRE mantiene un’altezza stabile durante i cambi di driver e mostra uno scorrimento interno quando necessario.

I parametri degli effetti si aprono in un modale con manopole, interruttori e selettori in tempo reale, anche in Carla. I plug-in con centinaia di parametri, come ToneLib GFX, aprono la propria finestra. Routings e gli editor desktop sono indipendenti; le altre sottofinestre sono modali. Durante l’uso di ToneLib Zoom, FX-Kit lascia libero il protocollo MIDI del pedale; chiudi l’editor desktop per riprendere i controlli diretti.

In Routings, **L↔R** calibra separatamente l’ordine dei canali di ciascuna uscita stereo. L’impostazione è conservata per quella destinazione e mantiene invariati i valori Pan dei loop.

I loop sono indicati come Loop 1, Loop 2, Loop 3… in pannelli, Chocolate, routings e avvisi. Quando REC aspetta il punto di Sync, il cerchio del loop lampeggia in rosso e la barra di stato indica «Loop N · attesa Sync». All’avvio effettivo di REC il lampeggio lascia il posto a un arco rosso in rotazione, che termina quando la registrazione si chiude. L’annullamento spegne il lampeggio. I controlli restano fermi. Con animazioni ridotte il rosso resta fisso.

## Licenza

Il pulsante **Crediti** nell’intestazione mostra lo sviluppatore (Guido Rizzi, studiorizzi.net), la licenza e i software usati. FX-Kit è software libero: puoi ridistribuirlo e modificarlo secondo i termini della **GNU General Public License**, versione 3 o (a tua scelta) qualsiasi versione successiva (`GPL-3.0-or-later`). Il testo completo è nel file [LICENSE](LICENSE) e viene installato con ogni pacchetto (`/usr/share/doc/fx-kit/copyright` su Linux, `licenses\FX-Kit-LICENSE.txt` su Windows). I programmi inclusi o usati da FX-Kit, come Carla, JACK e SooperLooper, mantengono le rispettive licenze: i testi e gli avvisi sono in `/usr/share/doc/fx-kit/licenses` (`/usr/share/doc/fx-kit-bundle/licenses` su ARMHF, `licenses` su Windows, con gli indirizzi dei sorgenti in `SOURCES.txt`).
