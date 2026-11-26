# FX-Kit

Un'unica applicazione GTK per una performance con quattro loop indipendenti,
master, batteria, mixer MIDImix e controller effetti. La tendina Dispositivo
sceglie **Zoom**, **Pocket Master**, **Guitarix**, **ToneLib GFX** oppure
**Carla**. La scelta viene conservata per l'avvio successivo.

Patch, selezione effetti e On/Off si gestiscono dal pannello comune o da
Chocolate. Il nome della patch è evidenziato in alto a destra. Cliccando una
scheda si aprono i parametri della patch corrente: popup condiviso per i modelli
supportati di Zoom, Pocket Master e Guitarix; editor originale per ToneLib GFX e Carla.
Le modifiche vengono validate e rilette dal dispositivo. Il controller non invia
comandi di salvataggio dei preset alle pedaliere.

Il pulsante **Apri editor** incorpora in una finestra dedicata **ToneLib Zoom**,
**SonicMaster**, **Guitarix**, **ToneLib GFX** o **Carla**. Gli editor Linux sono inclusi nel
bundle; Wine e Guitar Lab sono esclusi. L'interfaccia nativa di Guitarix si
collega allo stesso motore audio del controller. Preset e impostazioni dei
motori software del kit sono isolati da quelli delle applicazioni esterne.

L'audio rimane locale: JACK, SooperLooper e GStreamer; nessun Web Audio.
Pocket Master usa il proprio ingresso USB a 44,1 kHz, adattato ai 48 kHz del
kit. PLAY seleziona un solo ingresso alla volta, anche con Pocket Master;
disattivandolo nessun ingresso entra nel kit. Con Ardour, per Zoom si sceglie una sorgente PLAY nel pannello Ingressi.
Guitarix, ToneLib GFX e Carla elaborano la stessa sorgente prima dei loop. Non è
presente una seconda tendina audio. La batteria viene miscelata dopo i loop,
senza essere registrata. I ritorni del kit sono esclusi dagli ingressi.

Senza Ardour, **Ingressi** mostra i pulsanti delle sorgenti audio disponibili,
a selezione esclusiva e centrati su ogni riga. La scelta viene conservata;
se la sorgente scompare il kit attende il suo ritorno. Pocket Master usa il
proprio USB quando non è stato scelto un ingresso diretto. L'uscita segue il
dispositivo predefinito del PC. Si riusa JACK quando è attivo; altrimenti viene
avviato JACK interno e collegato a PipeWire (anche tramite il servizio Pulse
compatibile) oppure ad ALSA. Non si avvia Ardour automaticamente.

Carla usa un rack stereo isolato, prima dei loop. **Apri editor** permette di
aggiungere plugin e modificarne i parametri. B seleziona il plugin, C lo
attiva o disattiva; la scelta patch non è disponibile per la singola sessione
Carla. La sessione viene salvata e ripristinata automaticamente in
`state/native/carla/session.carxp` nella cartella dati del kit. Anche chiudendo
la finestra dell'editor, il motore continua a elaborare l'audio.

Carla legge i plugin del PC (LV2, LADSPA, VST2, VST3 e DSSI) da cartelle
condivise in sola lettura, insieme ai relativi dati. La raccolta non viene
ricopiata nel pacchetto. Le librerie necessarie sono incluse nel runtime;
in Carla usa **Add Plugin → Refresh** per aggiornare il catalogo.

## Chocolate

D breve avanti, lungo indietro; il titolo di ciascun pannello seleziona lo stesso contesto.
I comandi fuori dal contesto selezionato sono disabilitati.
Il titolo in alto a sinistra si illumina per indicare il pannello attivo.

| Contesto | A | B | C |
| --- | --- | --- | --- |
| Loop | REC/PLAY | DUB; lungo Undo | Stop/Restart; lungo Clear |
| Master | Play | Pause | Stop con Fade |
| Batteria | Start | Stop | Pause |
| Effetti | Patch successiva; lungo precedente | Effetto successivo in rotazione | On/Off |
| Ingressi | Sorgente successiva; lungo precedente | PLAY On/Off | — |
| Scalette | Play scaletta | Pause / ripresa | Stop |

Le pressioni lunghe durano 0,8 secondi. Il circolo del master segue il loop
registrato più lungo; senza loop usa l'avanzamento della batteria.
In Ingressi, A evidenzia la sorgente candidata senza cambiare l’audio;
B attiva o disattiva il suo PLAY. La navigazione include gli altri banchi
e salta la traccia FX-Kit. D conserva il cambio di contesto.

## Interfaccia

Batteria e Ingressi condividono la riga superiore. Con Ardour il pannello mostra otto canali in
due righe da quattro: descrizione evidenziata, MUTE e PLAY, volume e VU orizzontali.
MUTE silenzia la traccia in Ardour; PLAY ascolta il suo ingresso prima del mute e sceglie
la sorgente del kit. Il mute automatico del segnale diretto resta separato
dal comando MUTE e viene ripristinato quando si cambia sorgente o si chiude il kit.
Il controller effetti ha una catena centrata, linea di segnale e selettori
compatti: Scalette è sopra il Master nella colonna destra; FX occupa la larghezza rimanente sotto Batteria e Ingressi. Seguono quattro loop con i comandi in una
sola riga. A larghezze ridotte i componenti condivisi si dispongono su più righe.
La batteria raggruppa suono, ritmo e Sync, trasporto/Fade/volume, avanzamento.
Sync e PLAY condividono dimensioni e stile. L'icona è nell'intestazione.
La barra inferiore ospita Tuner con diapason, icona di attività della batteria, contatore battuta/beat a tutta altezza,
un puntino luminoso per ogni battuta della frase (che pulsa sui beat) e collegamenti allineati.
Routings apre una mappa JACK aggiornata in tempo reale con porte e frecce direzionali: ingressi a sinistra, applicazioni al centro, uscite a destra. Audio e MIDI hanno colori e simboli distinti; il grafico si scorre anche su schermi piccoli. I filtri separano audio e MIDI, le porte libere sono opzionali e il selettore di blocco isola i collegamenti diretti di un modulo. Il popup Tuner legge il segnale
pulito dell’unico ingresso PLAY, prima degli effetti e del MUTE di Ardour, con
riferimento A4 a 440 Hz, frequenza e scarto in cent. L’acquisizione termina alla
chiusura del popup; senza PLAY non entra alcun segnale.
La finestra segue l'altezza del contenuto e scorre su schermi più piccoli.
Le informazioni complete si aprono con i pulsanti «i». Gli esiti operativi
usano la barra di stato generale in fondo alla finestra, sempre visibile e con dimensioni stabili.
Nella stessa barra trovi gli indicatori FX e Chocolate: premili per i dettagli della connessione.

## Scene e scalette

Nel **Master Loop Control**, la tendina delle scene ha i comandi **Modifica…**,
**Richiama**, **Salva** ed **Elimina**. **Salva** aggiorna direttamente la scena caricata;
se manca il nome apre il popup. **Modifica…** apre il popup con tendina, nome,
**Nuova**, **Duplica** e **Salva scena**. Richiama la scena, modifica la Batteria
e salva con lo stesso nome per aggiornare soltanto quella scena, mantenendo i
riferimenti delle scalette. Un nome diverso crea una nuova scena. Il salvataggio permette di
conservare tutte le sessioni SooperLooper con i WAV, la configurazione batteria
(BPM, kit, groove, battute, intro, fill, Sync, Fade e volume), la selezione audio,
e gli effetti controllabili. Il mixer Ardour resta indipendente dalle scene:
volumi e MUTE non vengono salvati o ripristinati, anche caricando scene precedenti.
REC, DUB e sfumature
devono essere conclusi. Per caricare una scena ferma prima il Master.

Nel pannello **Scalette**, **Modifica…** apre la sequenza: trascina le righe per riordinarle oppure usa
le frecce, scegli **Intro** e **Ripetizioni** per ogni voce, assegna un nome e
premi **Salva scaletta**. **Richiama** riapre una scaletta salvata. Nel Master
puoi richiamare le scene dalla libreria anche senza inserirle in una scaletta.
**Elimina** richiede conferma: per le scene rimuove anche le voci dalle scalette
che le usano; eliminare una scaletta conserva scene e tracce. La stessa
scena può comparire più volte con opzioni diverse. **Duplica scena** crea una
copia indipendente della configurazione e dei WAV, con un nuovo nome.

**Avvia scaletta** carica la voce selezionata e prosegue automaticamente.
Una ripetizione corrisponde al ciclo completo della scena: comprende il loop
registrato più lungo e chiude su una frase intera della batteria; l'intro non entra nel conteggio e la pausa non consuma ripetizioni.
Ogni scena può avere BPM diversi. Prima di Play, imposta **Loop On/Off**:
On ripete la sequenza dalla prima scena dopo l’ultima senza riavviare l’audio;
Off termina la riproduzione. Le intro abilitate suonano soltanto al primo giro;
dal secondo tutte le scene partono direttamente dal groove. L’opzione viene conservata nella scaletta salvata.
Le registrazioni mantengono la propria velocità originale. Prima della partenza
si preparano tutte le tracce nei motori e i suoni della batteria. L’intro parte
soltanto dopo il collegamento di entrambi i canali audio, così il primo click
arriva intero e al livello previsto. I cambi
avvengono sul clock audio, senza riavviare la batteria o leggere WAV al cambio.
Gli effetti vengono richiamati in parallelo al passaggio; eventuali
tempi propri della pedaliera o del plugin riguardano il segnale suonato dal vivo.
Il pannello mostra nome della scaletta, scena e ripetizione correnti.
**C · Stop** sfuma e ferma batteria e tutte le tracce con il Fade della scena corrente,
senza avanzare o riavviare la sequenza.

Carla conserva l'intero progetto. Zoom, Pocket Master e Guitarix conservano
preset, On/Off e parametri supportati: i modelli della catena originale devono
rimanere disponibili nel preset. Per ToneLib GFX si conservano selezione preset
e On/Off; salva prima le modifiche dei parametri nell'editor nativo. Le scene
non sovrascrivono i preset delle pedaliere né le impostazioni JACK del kit.
Tutti i dati sono nella cartella `state/performances` del kit. Il caricamento
verifica i WAV prima di sostituire i loop e conserva una copia di recupero
dello stato precedente.

## Installazione e aggiornamenti

Il `.deb` include il motore container privato e il runtime Linux offline.
Non serve un'installazione Docker separata. I normali servizi desktop,
systemd e JACK sono integrati con la sessione locale. Avvio: `fx-kit` oppure
l'icona FX-Kit nel menu. Verifica dipendenze: `fx-kit self-test`.

Le registrazioni, i preset personali e le configurazioni rimangono dell'utente.
L'identificatore interno `tlzoom-kit` è conservato per riutilizzare i loop già
presenti in `~/.local/share/fx-kit/tlzoom-kit/kit`. La scelta dispositivo è in
`~/.config/fx-kit/device.json`.

## Sviluppo

Un solo motore comune in `runtime/`; le differenze fra dispositivi sono profili
espliciti e adapter MIDI. La sorgente del bundle è `apps/tlzoom-kit`; le altre
sorgenti storiche non vengono incluse nel pacchetto. La build parte da Ubuntu
24.04 pulito. Gli editor Linux locali si preparano da `.cache-build/vendor`
(ToneLib-GFX, SonicMaster e librerie del vecchio ToneLib Zoom); non servono Wine
o Guitar Lab. I binari dei produttori non entrano nel repository.

```bash
python3 packaging/prepare.py
docker build --network host -t fx-kit-runtime:$(cat VERSION) .cache-build/context
python3 packaging/build_deb.py
```

Il builder usa `FX_KIT_BUILD_ENGINE` per selezionare il daemon di build.
La documentazione PDF viene generata con `packaging/build_manual.py`.
Test unitari: `PYTHONPATH=runtime /usr/bin/python3 -m unittest discover -s tests`.
I test GTK e audio in `tests/` usano display e motori isolati.

## Icona

L'icona nuova è in `assets/icons/fx-kit.png`, con varianti per dock e menu.
Generata con imagegen integrato: pedaliera grafite, quattro footswitch con
accenti verde acqua, oro, corallo e grigio, onda luminosa a forma di infinito,
incisione FX, sfondo trasparente. Il prompt completo è in
`assets/icons/design.txt`.
