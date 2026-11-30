# SonicMaster

Kit per Ubuntu con **Pocket Master USB → SooperLooper → traccia Ardour `FX-Kit`**, derivato da [TSMega-kit](https://github.com/somotechsrl/TSMega-kit). L'editor è **SonicMaster**, dedicato al Pocket Master; l'elaborazione degli effetti avviene nel pedale.

Il Pocket Master lavora a **44,1 kHz stereo**. Il ponte Zita ricampiona verso JACK a **48 kHz / 256 frame**, riutilizzando i bridge già presenti. Ardour resta separato: il kit non lo avvia e non arresta il server JACK alla chiusura. I due kit condividono Chocolate e traccia: usare un kit alla volta.

## Uso

```bash
./install-sonicmaster --no-deps  # se le dipendenze sono già installate
./start-sonicmaster
./stop-sonicmaster
```

L'icona **SonicMaster** è distinta da SonicMaster e da TSMega-kit. La finestra contiene SonicMaster, SooperLooper e la legenda MIDImix. Tastiera e puntatore restano allineati anche ridimensionando la finestra.

Nel display Xephyr del kit l'editor usa Skia con superfici software: evita
l'emulazione CPU del renderer GPU Impeller, perché il display incorporato non
offre DRI3. Layout, scala e controlli restano gli stessi; la scelta vale solo
per l'editor incorporato. Il runner disabilita anche Impeller quando viene
richiesto `FLUTTER_LINUX_RENDERER=software`, per mantenere compatibile il testo
nelle build release.

- **Pocket Master:** selezione USB automatica, limitata al nome esatto `Pocket Master`. La versione dedicata legge il preset attivo senza cambiarlo e riprova la connessione USB dopo un distacco.
- **Chocolate USB (SINCO):** A/CC80 Record-Play, B/CC81 Overdub, C/CC82 Pausa-Riprendi, D/CC83 Cancella. Le pressioni inviano i comandi; i rilasci vengono ignorati. Il comando `./check-pedals` resta disponibile per verifica e programmazione manuale assistita con backup.
- **Drums:** batteria autonoma con **510 groove, 15 generi e 8 kit** da IntervalsMaster. La barra sotto l’header offre groove, kit, BPM (30–240), frase (1–32 battute), fill, intro di una o due battute, Avvia/Stop e volume in dB. Il conteggio iniziale suona una sola volta, poi la frase si ripete senza riavviare il player. Avanzamento, battuta e beat sono visibili; clic e trascinamento permettono di spostarsi nella frase. Pattern e campioni a tre livelli dinamici sono inclusi: non servono IntervalsMaster, Docker, Internet o server esterni. Il player JACK separato entra nel mix dopo il looper; la batteria non viene registrata nei loop. Tutte le impostazioni persistono, senza avvio automatico al ripristino. I groove usano la griglia esatta, senza humanize. I controlli sono disposti su due righe: selezione sopra, riproduzione sotto. **Quantizzazione On/Off** imposta automaticamente SooperLooper: On usa il clock MIDI privato della batteria, un ciclo per battuta, Sync e Round; Off ripristina i comandi liberi. Inizio e chiusura di Record si agganciano alla battuta, anche in 3/4, 5/4 e 7/4. Con On e Loop Off, **REC avvia il conteggio di intro e poi registra sul primo beat della base**: funziona dal pedale a loop vuoto, dal REC nella barra e dal Record di SooperLooper. Il clock viene preparato durante il conteggio. La seconda pressione chiude il loop a battuta; durante l’intro annulla la richiesta. Intro Off parte senza conteggio. Con quantizzazione Off, REC resta immediato e non avvia la batteria. Play Sync resta disattivato: la registrazione è quantizzata, ma la riproduzione non viene riposizionata automaticamente. Il loop può durare più frasi della batteria. Il trasporto JACK/Ardour non viene modificato. Stato On/Off persistente; la riapertura non avvia audio o registrazione.
- **MIDImix:** stessi banchi, nomi, mute, meter e punto di aggancio a 0 dB di TSMega-kit; Ardour rimane opzionale.
- **Ardour:** collegamento automatico a `FX-Kit` quando entrambi gli ingressi stereo esistono. Altrimenti ascolto dalle uscite Pocket Master.
- **OBS:** quando Ardour è chiuso, il mix viene inoltrato anche al ponte PipeWire JACK già presente. In OBS selezionare **JACK Source** nella cattura audio PulseAudio. Non vengono creati loopback né avviato OBS.

Loop e sessione del kit restano in `state/`; preferenze della finestra e della batteria (`drums.json`) in `~/.config/sonicmaster-kit/`. Le impostazioni di SonicMaster sono in `~/.local/share/dev.skyggedans.sonicmaster/`. I preset User sono nella memoria del pedale; usare Export per copie JSON.

## Preset adattati da ToneLib

`presets/source/tonelib-summaries.json` conserva le impostazioni esportate dal programma originale. `presets/pocket-master/` contiene **17 adattamenti**, **33 inizializzazioni bypass** e un manifest con tutte le differenze.

I 17 suoni sono etichettati consecutivamente **1A…5A**, senza spazi o zero iniziale. La numerazione usa gruppi di quattro: **1A=P01, 1D=P04, 2A=P05, …, 5A=P17**. Il nome sul pedale ha un limite di 10 caratteri; i file conservano la descrizione completa. I 50 Factory sono separati e non vengono scritti.

Gli adattamenti non sono copie acusticamente identiche: modelli, scale e numero di blocchi differiscono. Le casse per basso originali non sono disponibili nei modelli Pocket Master: l'IR resta bypassato per conservare la gamma bassa. Pickup Mod, IR esterni e catene parallele non trasferibili sono segnalati nel manifest. I livelli sono ricentrati e richiedono rifinitura all'ascolto.

```bash
python3 bin/adapt_presets.py  # genera file, non invia MIDI
python3 bin/write_user_bank.py --backup /percorso/backup  # mostra il piano
# Solo su richiesta esplicita: --apply scrive i 50 slot User con verifica da flash.
```

Il programma richiede un backup completo dei 50 slot prima di scrivere, verifica CRC, parametri, modelli e nomi dopo il caricamento da memoria e registra gli esiti. `bin/pocket_bank.py` accetta esclusivamente il Pocket Master USB. Le funzioni di scrittura del banco non vengono chiamate dal normale launcher.

## Editor dedicato e sviluppo

L'editor deriva da **SonicMaster v1.0.10**, commit `931a68f4ee06263e1eb622ee0fccf9f84d2b9751`. La patch riproducibile è in `editor/sonicmaster-pocket-only.patch`. Include selezione esclusiva USB Pocket Master, riconnessione, richiesta di lettura dello slot attivo e decodifica TLV di stato/modelli/parametri indipendente dalla frammentazione USB. La compilazione locale è stata verificata con Flutter 3.47.9. L'applicazione SonicMaster installata separatamente non viene sostituita.

Per ricompilare: `python3 editor/build.py --flutter /percorso/flutter/bin/flutter`. Serve Flutter/Dart compatibile con Dart 3.12.2+, clang, CMake, Ninja, GTK3 e ALSA development files. È possibile riusare la libreria DSP non modificata dell'installazione ufficiale 1.0.10 oppure compilare Rust con rustup. Il bundle locale va in `vendor/sonicmaster/`, escluso da Git.

Dipendenze runtime: Python3/GObject/NumPy, GTK3, GStreamer (plugin JACK e decoder), JACK2, zita-ajbridge, SooperLooper, Xephyr, Openbox e gli strumenti X11. L'installer può installarle su Ubuntu/Debian. Il bundle locale è stato compilato su Ubuntu 24.04 x86_64; non viene promesso un runtime portabile per altre distribuzioni.

```bash
python3 -m unittest discover -s tests -p 'test_*.py'
python3 -m py_compile bin/*.py
```

Codice applicativo, configurazione e preset adattati sono versionati; audio personale, registrazioni, licenze, backup del pedale e binari generati restano locali. Le licenze MIT di SonicMaster e del codec pocket-master-mcp sono in `LICENSES/`.

## Registrazione multitraccia sincronizzata

**A · Loop** è il pulsante in alto a destra di ogni SooperLooper, prima di **B · ↶** e **C · ×**, ed è **On per impostazione predefinita**. Con Sync attivo e batteria già in riproduzione, premi REC: la registrazione attende il prossimo inizio del giro sincronizzato senza ripetere l’intro né fermare o riavviare le altre tracce. Il riferimento è il loop più lungo in Play (altrimenti la frase della batteria). Una seconda pressione di REC o Stop annulla l’attesa senza interrompere la base. A batteria ferma viene eseguita l’intro normale; con Loop Off ogni nuovo REC Sync ripete l’intro. Con Sync Off il REC rimane libero. La scelta Loop viene conservata separatamente per ogni traccia.

## Cambio dispositivo durante la riproduzione

Il cambio di Dispositivo modifica i collegamenti audio mantenendo aperti i motori già avviati. Loop e batteria continuano a girare; JACK e i bridge zita non vengono riavviati. Tornando a un dispositivo già usato viene riutilizzato il suo motore, con le impostazioni correnti. Solo il dispositivo selezionato riceve l’ingresso e raggiunge il mix: quelli inattivi restano scollegati. I motori vengono liberati alla chiusura di FX-Kit; mantenerli pronti richiede memoria e risorse audio per i dispositivi usati nella sessione.

## Continuità degli indicatori grafici

Circoli, VU meter e tempi continuano ad aggiornarsi anche se il gestore grafico X11 perde una conferma di visualizzazione. Il disegno usa il clock locale di GTK senza attendere quella conferma. Questa impostazione riguarda soltanto le finestre dell’app: audio, JACK, bridge e registrazioni restano indipendenti.
