# Registro delle attività — FX-Kit

Registro delle attività svolte dagli agenti (Claude Code, Codex) in questo
progetto. Regole in `PlatformIO/AGENTS.md`, sezione «Registro delle attività
per progetto». Voci più recenti in alto, in forma estesa; nessun segreto.

## Voci

### 2026-12-26 — Video demo nel README

Su richiesta dell'utente, una registrazione OBS di FX-Kit 4.4.8 (2:59) è in `docs/demo/fx-kit-demo.mp4`: 9,6 MB, 1920×1080, 30 fps, audio AAC 128 kbps, riquadro della webcam ristretto. Nella sezione «Demo» del README il lettore usa lo stesso file, caricato dall'utente come allegato GitHub (SHA256 identico), con accanto il link per scaricarlo; `docs/images/demo.jpg` non è più usata. Decodifica verificata senza errori, audio non ascoltato. Il video è nei sorgenti e non nelle release. Con l'autorizzazione dell'utente i quattro commit della demo sono stati riuniti in uno solo, con push forzato su `main`; release, tag e altri rami invariati. Copia in `~/OBS-Studio/fx-kit-demo-leggera.mp4`.

### 2026-12-26 — Prova dell'MSI 4.4.9 pubblicato: JACK a volte non parte (aperto)

Run 51992249419 con l'MSI della release: 7 esecuzioni superate su 8, nessun blocco nei cambi d'ingresso (1.400); 1 cambio con Carla da 5,4 s e 3 poco sopra il secondo. L'ottava è fallita all'avvio di JACK, prima del motore: «Cannot connect to named pipe after wait … err = 121», «Failed to open server». Spiegazione dal sorgente di JACK, non ancora provata: il server apre una sola pipe e vi si collega da sé; se un controllo esterno (`jack-probe`) arriva prima, il server attende 2 s e rinuncia. FX-Kit su Windows fa lo stesso controllo ogni 100 ms (`start_windows_jack` in `runtime.rs`), quindi può capitare anche nell'uso reale: il tentativo con l'ingresso fallisce e JACK riparte con la sola uscita. Il codice coinvolto non è cambiato nella 4.4.9. NON CORRETTO, segnalato all'utente.

### 2026-12-26 — Release v4.4.9, PC e Cornalba aggiornati

Su richiesta dell'utente («pubblica la 4.4.9 su GitHub e aggiorna Cornalba»). Release `v4.4.9` con amd64, ARMHF, MSI, checksum e manuali; allegati riscaricati e verificati. SHA256: amd64 `b2a197a7…`, ARMHF `6221741c…`, MSI `af68d5c3…`. Cornalba: SHA256 verificato, 4.4.9 installata, self-test OK, configurazione invariata, VPN invariata (MainPID 3260, 10.200.0.6), ponti PC attivi, FX-Kit non in esecuzione. Sul PC la 4.4.9 è installata ma FX-Kit non è stato riavviato (era in uso, con loop in pausa e OBS aperto): resta in esecuzione la versione precedente. Windows 11, Raspberry e NanoPi non aggiornati.

### 2026-12-26 — 4.4.9: corretto il blocco di JACK su Windows allo spegnimento dell'ingresso

Su richiesta dell'utente («correggi il blocco e ripeti la prova su GitHub», «se la prova passa, prepara la 4.4.9»). Il difetto della voce «Prova del pacchetto Windows 4.4.8» aveva più cause, trovate una alla volta con le pile e il sorgente di JACK 1.9.22:

- Carla e SooperLooper venivano uccisi ancora iscritti a JACK: ora il motore chiede prima la chiusura (`processes.rs`, `asked_to_stop`).
- Libreria client di JACK per Windows, tre difetti: lasciava aperta la pipe delle notifiche mentre il server ne attendeva la risposta con il lucchetto preso; fermava il thread audio quando il client era ancora nel grafo, perché l'attesa del server su Windows non attende mai (evento sempre segnalato), con uno stallo di 5 s; uccideva il thread delle notifiche a metà lavoro e così, è la spiegazione più probabile, Carla non riusciva a chiudersi.
- Il motore contava come silenzio del looper anche il tempo in cui era occupato a chiudere Carla. Il limite di 6 s dato a Carla nella prima correzione superava i 5 s del controllo sul looper: errore mio.

`libjack64.dll` è ora compilata da `packaging/windows/build-jack-client.sh` con `jack-client-close.patch`; server, driver e strumenti JACK restano quelli ufficiali. La libreria è senza Berkeley DB, quindi senza metadati JACK (per esempio i nomi alternativi mostrati da QjackCtl). Patch, sorgenti di JACK e TRE e licenze sono nel pacchetto; `SOURCES.txt` aggiornato. Le correzioni non sono state proposte al progetto JACK.

Esiti su GitHub Actions, 8 esecuzioni per volta con 200 cambi d'ingresso ciascuna: run 51988558189 5 fallite, 51989400538 4 fallite, 51990443113 e 51991121227 tutte superate (3.200 cambi senza blocchi). Resta un limite: 3 cambi con Carla sono durati circa 5 s, allo spegnimento per i due con dettaglio, per la chiusura lenta di Carla; nei log della seconda serie nessuna interruzione segnalata da JACK. Driver `dummy`, senza tempo reale, macchine virtuali: nessuna scheda audio vera e nessun Windows 11 reale.

Verifiche locali: 79 test Rust, 4 test Python, clippy Linux e Windows, test audio privato, GTK e Chrome. Pacchetti amd64, ARMHF e MSI costruiti (payload della 4.4.8 aggiornato), manuali rigenerati. MSI non copiato sul Desktop di Windows e ARMHF non provato su dispositivi.

### 2026-12-26 — Prova del pacchetto Windows 4.4.8 su GitHub Actions: blocco allo spegnimento dell'ingresso

Su richiesta dell'utente («Puoi testare la versione mac e windows su github?»). La versione Mac non esiste (tolta, vedi `AGENTS.md`). Nuovo workflow `.github/workflows/windows-test.yml` su Windows Server 2022 e 2025: scarica l'MSI dalla release, controlla SHA256, installa, prova l'audio con JACK `dummy`, disinstalla; più i test Rust nativi. Parte a mano o quando cambia un file della prova (il token locale non può avviarlo).

Superati (run 51981917772, 8 prove su 8): installazione, avvisi di licenza, motore con 6 loop, registrazione, riproduzione, pausa, scena, batteria, rack PRE Carla con progetto, disinstallazione; test Rust superati. Prima di arrivarci sono stati corretti due errori del test, non di FX-Kit: percorso temporaneo oltre il limite dei socket di Carla e BOM di PowerShell che azzerava il segnale di prova (loop registrati muti).

DIFETTO REALE, NON CORRETTO: su Windows lo spegnimento di un ingresso può bloccare JACK e fermare il motore. Con le opzioni usate da FX-Kit (`-S`, timeout predefinito) succede al primo spegnimento, 4 prove su 4 («Il motore audio non è attivo»), con Carla attivo sull'ingresso; con `-S -t 5000` 12 su 12; senza `-S` il blocco arriva tra il 4° e il 33° cambio e il motore non è tornato a rispondere durante la prova (run 51984030364 e 51984425785). Le pile mostrano il motore fermo in `jack_deactivate` da `GainStage::drop` (`jack_audio.rs`), il server in `ClientDeactivate` e il driver in attesa della fine del ciclo. Perché il ciclo non finisca non è accertato. Prima di questa prova mirata, 4 esecuzioni su 28 si erano bloccate poco dopo l'avvio; causa probabilmente uguale, non dimostrata.

Limiti: driver `dummy` senza tempo reale (`-r`) su macchine virtuali, nessuna scheda audio vera, nessun Windows 11 reale. Il workflow resta con 100 cambi d'ingresso e quindi fallisce finché il difetto non è corretto. MSI pubblicato e codice del motore non modificati.

### 2026-12-26 — 4.4.8 in esecuzione sul PC e installata su Cornalba

Su richiesta dell'utente: FX-Kit riavviato sul PC con la 4.4.8 (loop, configurazione e collegamenti JACK invariati) e 4.4.8 installata su Cornalba (SHA256 verificato, self-test OK, configurazione e VPN invariate, MainPID 3260, 10.200.0.6; FX-Kit non in esecuzione, ponti PC attivi). Pacchetti amd64, ARMHF e MSI già alla 4.4.8 in `dist/` e nella release. Windows 11, Raspberry e NanoPi non aggiornati.

### 2026-12-26 — Release v4.4.8

Su richiesta dell'utente, che ha confermato l'offerta scritta dei sorgenti in `packaging/windows/SOURCES.txt` (tre anni da ogni release, a nome Studio Rizzi): push di `main` e release `v4.4.8`, la più recente, con pacchetti amd64, ARMHF e MSI, checksum e manuali. Allegati riscaricati e verificati. Le versioni 4.4.6 e 4.4.7 non hanno una release. Vecchie release non toccate, per decisione dell'utente. Cornalba resta alla 4.4.5. Sul PC la 4.4.8 è installata, FX-Kit da riavviare quando l'utente non suona.

### 2026-12-26 — 4.4.8: avvisi delle licenze di terzi in tutti i pacchetti

Dopo la domanda dell'utente («Violo qualche licenza?») e un controllo tecnico, non legale. Nuovo `packaging/notices.py`, usato dai tre pacchetti: testi per i suoni della batteria, SonicMaster e pocket-master-mcp (MIT, da cui derivano i dati del Pocket Master; avvisi persi in passato e recuperati dalla cronologia), elenco e licenze delle librerie Rust generati dai sorgenti bloccati. Per Windows `SOURCES.txt` con versioni e indirizzi dei sorgenti e un'offerta scritta di fornirli per tre anni dalla release, a nome Studio Rizzi: è un impegno dell'utente, da confermare prima di pubblicare. Il preset ToneLib GFX 010 («Santana Style - Drive») conteneva l'audio di una cassa di terzi («Cenzo Celestion V30 Mix») ed è sostituito da un preset vuoto; i profili già copiati nelle installazioni esistenti non cambiano. Crediti completati.

Decisione dell'utente: le vecchie release restano. La copia locale della 1.0.33 contiene i programmi proprietari ToneLib GFX e ToneLib Zoom; per dimensioni e script è probabile lo stesso nelle altre 23 release amd64 dalla 0.1.67 alla 1.0.67. Nessun permesso di ridistribuzione trovato. Il vecchio preset resta nella cronologia Git e nelle release fino alla 4.4.5.

Verifiche: 79 test Rust, 4 test Python, clippy Linux e Windows, test audio privato, GTK da 1500 a 320 px, Chrome; avvisi controllati dentro i tre pacchetti. SHA256: amd64 `f6b71a19…`, ARMHF `66831b1a…`, MSI `ee472269…` (payload della 4.4.5 aggiornato). ARMHF e MSI non provati su dispositivi. Installata sul PC senza riavviare FX-Kit, perché l'utente stava suonando. MSI non copiato sul Desktop di Windows, secondo la preferenza dell'utente. Cornalba e release restano alla 4.4.5; nessun push.

### 2026-12-26 — 4.4.7: logo Studio Rizzi spostato nei Crediti

Richiesta dell'utente: il logo non sta più sotto la pedaliera ma in testa al popup Crediti, centrato sopra il nome dello sviluppatore. La pedaliera resta subito sotto i pannelli; l'eventuale spazio in più rimane in fondo alla finestra.

Verifiche: 79 test Rust, clippy Linux, test audio privato, controllo GTK da 1500 a 320 px, prova in Chrome da 1234 a 390 px. Pacchetto amd64 SHA256 `cf7a77a0…` installato sul PC, FX-Kit riavviato più tardi, su richiesta dell'utente, dopo lo Stop del Master (loop e batteria erano ancora in riproduzione): loop, configurazione e collegamenti JACK invariati. Manuali rigenerati. Clippy Windows, ARMHF e MSI non eseguiti; Cornalba e release restano alla 4.4.5; nessun push.

### 2026-12-26 — 4.4.6: tasti premuti illuminati, Crediti, logo Studio Rizzi sotto la pedaliera

Richieste dell'utente. (1) Il riquadro A–D si illumina quando si preme il tasto sulla pedaliera: prima Breve, poi Lungo quando scatta la pressione lunga (0,8 s), fino al rilascio. Lo decide il riconoscitore condiviso (`PedalGestures::lit` in `context.rs`), quindi vale per ogni pedaliera, anche con Learn; `/api/state` lo riporta in `connections.pedal_pressed`. Minimo 0,3 s, perché l'interfaccia legge lo stato ogni 150 ms circa; massimo 5 s per i tasti che non segnalano il rilascio. (2) Pulsante «Crediti» nella riga dell'intestazione, dopo la lingua: sviluppatore Guido Rizzi (studiorizzi.net), FX-Kit open source GPL-3.0+, software, librerie e suoni usati con autori e licenze; ToneLib indicato a parte come proprietario. (3) Tolta la riga sopra la pedaliera; logo Studio Rizzi (copia di `StudioRizzi/site/assets/studiorizzi-logo.png`) centrato sotto. La pedaliera segue i pannelli e lo spazio in più va attorno al logo. Corretto il difetto a 390 px segnalato nella 4.4.5 (selettore schiacciato e «i» fuori dal pannello): sotto i 600 px sparisce il titolo «Pedaliera», sotto i 480 px il nome del contesto.

Verifiche: 79 test Rust, clippy Linux, test audio privato con pressione breve e lunga via MIDI, controllo GTK da 1500 a 320 px, prova in Chrome a 1234, 1000, 768 e 390 px (dimensioni dei pulsanti invariate da accesi). Non provato con il Chocolate fisico. Pacchetto amd64 SHA256 `b472b98f…` installato sul PC con riavvio di FX-Kit: loop e configurazione invariati, collegamenti JACK uguali salvo quelli della batteria, che era in pausa e dopo il riavvio è ferma. Manuali it/en aggiornati. Clippy Windows, ARMHF e MSI non eseguiti; Cornalba e release restano alla 4.4.5; nessun push.

Errore dell'agente: `build_deb.py --help` ignora l'opzione e ha rigenerato il pacchetto 4.4.5 in `dist/`; ripristinato quello della release (`5fc543bc…`, verificato).

### 2026-12-26 — 4.4.5 su Cornalba e release v4.4.5

Su richiesta dell'utente: 4.4.5 installata su Cornalba (configurazione e VPN invariate, MainPID 3260, 10.200.0.6; self-test OK, FX-Kit non in esecuzione, ponti PC attivi), push e release `v4.4.5` con pacchetti amd64, ARMHF e MSI, checksum e manuali. SHA256: amd64 `5fc543bc…`, ARMHF `49cd2cbd…`, MSI `29c55e4e…`. Interfaccia e manuali verificati dentro i pacchetti, clippy Windows superato; ARMHF e MSI non provati su dispositivi. MSI non copiato sul Desktop di Windows, secondo la preferenza dell'utente.

### 2026-12-26 — 4.4.5: icone delle funzioni nella legenda della pedaliera

Richiesta dell'utente: icone accanto alle descrizioni, che restano invariate. Ogni riquadro A–D mostra ora l'icona dell'azione realmente associata (play, REC/PLAY, metronomo per Sync, pausa, stop con sfumatura, sovraincisione, cestino, bacchette per Fill…); D mostra la sezione di destinazione, con il numero per i loop. Disegni SVG in `app.js` con un solo costruttore condiviso (`lineIcon`), usato anche dall'icona dei parametri. Fra 601 e 1100 px l'icona è piccola accanto a «Breve/Lungo», per lasciare al testo tutta la larghezza. Manuale it/en aggiornato.

Verifiche: 78 test Rust, clippy Linux, test audio privato, controllo desktop GTK a 390 e 320 px; schermate Chrome a 1234, 1000, 768 e 390 px con altezze dei pulsanti invariate. Pacchetto amd64 SHA256 `5fc543bc…` installato sul PC con riavvio di FX-Kit: loop, configurazione e collegamenti JACK invariati (nuovi solo gli identificativi interni). Clippy Windows, ARMHF e MSI non eseguiti. Cornalba e release restano alla 4.4.4; nessun push.

Difetti visti e non toccati: a 768 px alcune descrizioni lunghe (per esempio «Ingresso successivo») scorrono nel riquadro; a 390 px, con Programma e Ripristina visibili, il selettore della pedaliera si schiaccia e la «i» esce dal pannello.

### 2026-12-26 — 4.4.4 su Cornalba e release v4.4.4

Su richiesta dell'utente: 4.4.4 installata su Cornalba (configurazione e VPN invariate, MainPID 3260, 10.200.0.6; FX-Kit non in esecuzione; collegamenti alla scheda interna lasciati), push e release `v4.4.4` con pacchetti amd64, ARMHF e MSI, checksum e manuali. SHA256: amd64 `ce879d7c…`, ARMHF `9ce9a416…`, MSI `acfb540a…`. Clippy Windows superato; ARMHF e MSI non provati su dispositivi. MSI non copiato sul Desktop di Windows, secondo la preferenza dell'utente.

Primi dati della sorveglianza sul PC: `Ponte PC` fuori passo di 633 campioni alle 12:48:26 e di 632 alle 12:59:06, rientrato da solo in 13 s entrambe le volte; nessun riavvio automatico. Causa da cercare.

### 2026-12-26 — 4.4.4: le sessioni Carla non rifanno più i collegamenti JACK; scheda di JACK nascosta se scollegata

L'utente non usa cuffie, casse o microfono della scheda interna (HDA Intel PCH, `system:`) e la trovava incoerente con la Matrice, che non la elenca. Sul PC tolti PC → system e system → PC_rec, con `ExecStartPost` commentato in `pc-bridge-{in,out}.service`; su Cornalba restano. Nel Grafo JACK la scheda di JACK compare solo se ha un collegamento. Senza quel collegamento la sorgente «Ingresso da JACK» del PC è muta finché non si collega qualcosa a `PC_rec`.

Difetto trovato durante il lavoro: i collegamenti tornavano al riavvio perché Carla salva nella sessione (`ExternalPatchbay`) quelli di tutto il desktop e li rifà al caricamento. Poteva far tornare qualunque collegamento tolto da QjackCtl. Ora FX-Kit li toglie sia al salvataggio sia al caricamento (`without_connections` in `carla.rs`), quindi anche dalle sessioni esistenti e dai progetti importati; i file vecchi si ripuliscono al primo salvataggio.

Verifiche: 78 test Rust, clippy Linux, test audio privato superato. Pacchetto amd64 SHA256 `ce879d7c…` installato sul PC: dopo il riavvio mancano solo i quattro collegamenti tolti, gli altri 72 identici, stesso numero di plug-in in ogni sessione, configurazione invariata. Manuale it/en aggiornato. Clippy Windows non rieseguito. Cornalba e release restano alla 4.4.3; nessun push.

### 2026-12-26 — 4.4.3 su Cornalba e release v4.4.3

Su richiesta dell'utente: 4.4.3 installata su Cornalba (configurazione e VPN invariate, MainPID 3260, 10.200.0.6; FX-Kit non in esecuzione, ponti PC attivi), push e release `v4.4.3` con pacchetti amd64, ARMHF e MSI, checksum e manuali. SHA256: amd64 `5664ce92…`, ARMHF `a317c2cb…`, MSI `8208cf0d…`. Clippy Windows superato; ARMHF e MSI non provati su dispositivi. Le versioni 4.4.1 e 4.4.2 non hanno una release. MSI non copiato sul Desktop di Windows, secondo la preferenza dell'utente.

### 2026-12-26 — 4.4.3: volumi d'uscita come fili nel Grafo JACK

Osservazione dell'utente: un blocco apposta per il volume di ogni uscita non serve. Il Grafo JACK lo disegna ora come il filo dal Mix alla destinazione, con i dB al passaggio, come già per i volumi della Matrice; sostituisce i nomi e il filtro di 4.4.1 e 4.4.2 (codice relativo tolto). Lo stadio JACK, le scelte e i livelli non cambiano. Manuale it/en aggiornato.

Verifiche: 76 test Rust, clippy Linux, test audio privato superato, immagine con il grafo reale (19 blocchi, 60 fili). Pacchetto amd64 SHA256 `5664ce92…` installato sul PC con riavvio di FX-Kit: 76 collegamenti e configurazione invariati; OBS era aperto ma senza registrazione né diretta. Cornalba resta alla 4.4.1. Clippy Windows non rieseguito. Nessun push o release.

### 2026-12-26 — 4.4.2: nel Grafo JACK solo i volumi delle uscite presenti

L'utente trovava fuorvianti i volumi delle uscite scelte ma chiuse (Jamulus, OBS, Ardour). Ora il Grafo JACK non li disegna finché nessuna porta della destinazione esiste; scelta, livello e stadio JACK restano, e il blocco ricompare alla riapertura. Tolto il «(chiuso)» introdotto nella 4.4.1; manuale it/en aggiornato. Verificato che le uscite non sono fisse nel programma ma nel `device.json` di ciascun PC.

Verifiche: 76 test Rust, clippy Linux, test audio privato superato. Pacchetto amd64 SHA256 `d2d17d5f…` installato sul PC con riavvio di FX-Kit: configurazione e collegamenti invariati (nuovi solo gli identificativi interni). Con OBS aperto il suo volume compare collegato; Jamulus e Ardour, chiusi, non compaiono. Il riavvio è avvenuto con OBS aperto: l'eventuale registrazione in corso ha un'interruzione di alcuni secondi. Cornalba resta alla 4.4.1. Clippy Windows non rieseguito. Nessun push o release.

### 2026-12-26 — 4.4.1: ponti PC sorvegliati, volumi con il nome dell'uscita, risoluzione dei problemi nel manuale

Richieste dell'utente dopo il guasto del ponte `pc-bridge-out` (voce sotto). Nuovo comando `fx-kit-engine bridge-watch -- zita-a2j -v …`: applica a un ponte avviato da systemd lo stesso rilevatore dei ponti di FX-Kit (`bridge_watch.rs`, lettura della traccia ora in comune) ed esce quando il ponte va riavviato; lo riavvia systemd. Non interviene nei primi 30 s e aspetta circa 10 s di difetto. Diversamente dai ponti di FX-Kit, qui non c'è il limite di 3 riavvii in 10 minuti: con un guasto continuo ne farebbe uno ogni 45 s circa. Attivato su `pc-bridge-out` e `pc-bridge-in` di PC e Cornalba (file in `~/.config/systemd/user`, fuori dal repository), che ora dipendono dal pacchetto FX-Kit installato.

Nel Grafo JACK i volumi d'uscita si chiamano «Volume · destinazione», con «(chiuso)» se la destinazione manca; blocchi larghi 204 invece di 188. Manuale it/en: capitolo finale «Risoluzione dei problemi» con tabella dei sintomi e guida completa alla scheda virtuale per PipeWire.

Verifiche: 76 test Rust, clippy Linux e Windows, test audio privato superato, immagini con il grafo reale. Riavvio automatico provato con systemd e un finto ponte che imita il guasto: riconosciuto e riavviato. Il guasto vero non è stato riprodotto: la traccia di zita durante un episodio reale non è mai stata osservata. Un riavvio di FX-Kit con 6 cicli JACK persi non ha disturbato il ponte, quindi quella non sembra la causa, tuttora ignota. Dopo l'attivazione, 8 s di VLC con ritardo costante attraverso il ponte. Pacchetto amd64 SHA256 `7139e7d2…` installato su PC (70 collegamenti identici) e Cornalba (configurazione e VPN invariate, MainPID 3260, 10.200.0.6). Nessun ARMHF, MSI, push o release. La procedura del manuale riporta i file in uso, ma non è stata rifatta da zero su un PC pulito.

### 2026-12-26 — 4.4.0: vista «Grafo JACK» in Routings, installata su PC e Cornalba

Richiesta dell'utente: un terzo pulsante in Routings che mostri in modo ordinato il grafo di QjackCtl. Nuovo modulo `rust/engine/src/routing_graph.rs` (campo `graph` di `/api/routing`): tutti i collegamenti JACK, anche interni a FX-Kit, `system:` e MIDI collegati, in colonne dagli ingressi alle uscite, fili attorno ai blocchi, stadi di volume della Matrice mostrati come un solo filo. Vista in sola lettura con percorso evidenziato al passaggio, clic o Invio; su schermi stretti scala minima 0,65 con scorrimento. Le porte `system:` vi compaiono soltanto, restano escluse da Matrice e scelte. Corretto un difetto latente in `routing_labels.rs`: l'espressione che legge la scheda di JACK da `conf.xml` andava in panico (finora mai raggiunta perché `system:` era nascosto).

Dopo la prima installazione l'utente ha segnalato nomi poco chiari («Ingresso · …») e coppie di blocchi per lo stesso effetto: ora i blocchi usano i nomi dell'interfaccia («Effetto 2 · ToneLib GFX», «Volume N») e lo stadio di volume è unito al suo effetto quando i due sono collegati soltanto tra loro.

Verifiche sulla versione definitiva: 75 test Rust, clippy Linux e Windows, immagini in Chrome con il grafo reale (23 blocchi, 68 fili). `validate_audio_runtime.py --rust-engine --packaged` è fallito una volta («Runtime condition not reached», attesa del motore pronto) mentre giravano in parallelo le build amd64, ARMHF e Windows; ripetuto tre volte senza build, sempre superato. Il carico è la causa probabile, non dimostrata. Pacchetti SHA256: amd64 `878c0050…`, ARMHF `76f1b0da…`, MSI `93564b73…`. Installata sul PC con riavvio di FX-Kit (70 collegamenti, identici a prima) e su Cornalba (configurazione e VPN invariate, MainPID 3260, 10.200.0.6; FX-Kit non in esecuzione). ARMHF e MSI non provati su dispositivi. Manuali it/en rigenerati alla 4.4.0. Release `v4.4.0` pubblicata su richiesta dell'utente con tre pacchetti, checksum e manuali.

Cicli JACK persi ancora presenti ma rari dopo l'uscita di PipeWire dal grafo: tra le 11:39 e le 11:51 era in ritardo `FXKit_Carla_GFX` (effetto della chitarra), in parte durante le compilazioni. La riserva dei core audio (`audio-cpu`) non vale per i container, che possono usare anche quei core, comprese le build in Docker. Da seguire.

### 2026-12-26 — Audio del PC distorto: ponte `pc-bridge-out` fuori sincronia

Con VLC l'utente sentiva un difetto molto marcato, con la chitarra pulita. Registrato lo stesso suono prima del ponte (monitor di `pc_audio`) e dopo (`PC:capture_1/2`): pulito prima, alterato dopo, con scatti e velocità variabile fino a circa il 5%. Il ponte risultava attivo e senza errori nei log. Riavviato il solo `pc-bridge-out`: nessuno scatto in 8 s e ritardo costante. Causa della perdita di sincronia non accertata; sospetti i cicli JACK persi, per esempio al riavvio di FX-Kit delle 12:09. Le prove precedenti con toni non coprivano questo caso. Aperto: riconoscimento e riavvio automatico del ponte, che FX-Kit fa solo per i propri; rimedio manuale `systemctl --user restart pc-bridge-out`.

### 2026-12-26 — PipeWire fuori da JACK: scheda virtuale e ponte zita, su PC e Cornalba

Richiesta dell'utente dopo un episodio di «friggitoria» (che ha poi riferito alla chitarra; causa di quel suono non accertata). Rilevati ritardi di `PipeWire` che facevano perdere cicli a tutto il grafo JACK (695 in 15 s con 12 flussi «Google Chrome», probabilmente dei test headless di IntervalsMaster di un'altra sessione). Scartati dall'utente lo spegnimento completo di PipeWire (Firefox e Discord muti) e, su mia indicazione, `alsa_in`/`alsa_out`.

Nuovo percorso: programmi → PipeWire → `snd-aloop` (scheda `PC`, indice 20) → `zita-a2j` → client JACK `PC` (`capture_1/2`); in senso inverso `PC_rec` (`playback_1/2`). Fuori dal repository, FX-Kit non modificato. File: `/etc/modules-load.d/pc-audio.conf`, `/etc/modprobe.d/pc-audio.conf`, `/etc/alsa/conf.d/90-pc-audio.conf`, `~/.config/pipewire/pipewire.conf.d/40-pc-loopback.conf`, servizi utente `pc-bridge-out` e `pc-bridge-in` (abilitati), `~/.local/bin/pc-audio-collega`. Rilevamento automatico di JACK in PipeWire spento; `pipewire-jack-watchdog` disabilitato sul PC. Annullare: `~/.local/bin/pc-audio-ripristina`.

Due errori miei corretti durante il lavoro, con l'audio del PC assente per alcuni minuti: senza formato fisso il ponte apriva la scheda a 32 canali float e PipeWire non partiva (ora 2 canali S32 48 kHz imposti in ALSA); con campioni alternati da PipeWire e separati da zita il kernel fermava il ponte, che restava attivo ma muto (ora `S32P` in PipeWire). Buffer: periodo 512, headroom 2048; con il primo valore c'era un buco di 9 ms.

Verifiche sul PC con tono a −80 dB registrato in JACK: ripresa dopo pausa, riavvio e uccisione di PipeWire, avvio prima dei ponti, riavvio dei ponti, tutti corretti; 34 s con 8 flussi, nessun buco e nessun ciclo perso (carico 2–5, inferiore a quello del guasto). Cornalba: stessi file, tunnel proprio rinominato `60-jack-bridge.conf.disabled`, `PC` collegato anche ad `A80_out`; stesse prove essenziali e 20 s con 8 flussi senza buchi né xrun; VPN `openvpn@yais-cornalba.service` invariata (MainPID 3260, 10.200.0.6).

Aperto: sul PC l'utente deve collegare nella Matrice `PC` a NVidia 3 (era 0 dB) e NVidia 7 (era −15 dB); restano salvate le vecchie rotte PipeWire. FX-Kit cerca ancora il client `PipeWire` per proporre la coppia predefinita. Non provati: riavvio dei computer, riavvio di JACK, contenuto del segnale in ingresso (`PC_rec`), ascolto reale.

### 2026-12-24 — Release v4.3.3 pubblicata

Su richiesta dell'utente («fai la release 4.3.3 su GitHub»). Manuali it/en rigenerati alla 4.3.3. Pacchetti: amd64 ricostruito con i manuali nuovi (`9ff3d9f0…`, stesso codice del deb installato prima su PC e Cornalba) e reinstallato sul PC senza riavviare il motore, self-test OK; ARMHF (`435b0bed…`) con `build_raspberry_deb.py`; MSI Windows (`1bd28db3…`) dal payload della 4.3.1 copiato in `release-4.3.3`. Un primo MSI conteneva ancora il motore 4.3.1 perché la compilazione era fallita senza `--features windows-launcher`: eliminato prima della pubblicazione e rifatto, motore estratto dall'MSI identico a quello compilato. Versioni e SHA256 verificati nei tre pacchetti, clippy Windows pulito. ARMHF e MSI non provati su dispositivi reali. Tag annotato `v4.3.3`, release Latest con checksum e manuali, nessun ZIP. MSI non copiato su Windows 11; Cornalba conserva la prima build 4.3.3.

### 2026-12-24 — Cornalba alla 4.3.3 e JACK senza modalità sincrona; commit inviati

Su richiesta dell'utente. Inviati a origin/main 13 commit (fino a `1a87c73`), nessuna release, tag o pacchetto. `fx-kit-bundle_4.3.3_amd64.deb` (SHA256 controllato in `dist/` e dopo il trasferimento) installato su Cornalba sopra la 4.3.2, self-test OK, configurazione di FX-Kit invariata; FX-Kit non era in esecuzione. Configurazione di QjackCtl: applicato soltanto `Sync=false` (QjackCtl chiuso, file modificato, riaperto con `--start`). Non copiati driver `alsa`, `hw:PCH` e 3 periodi di questo PC: Cornalba usa il driver `dummy` (256 frame), che non ha periodi, e la scheda PCH è aperta dal ponte `PCH_out`. PC inattivo da 16 giorni al momento del riavvio di JACK. Ponti riaperti dagli script dell'utente; collegamento manuale PipeWire→A80 perso con il riavvio e rimesso. Copia delle configurazioni in `~/.local/state/jack-sync-20261224` su Cornalba. VPN `openvpn@yais-cornalba.service` invariata (MainPID 3260, 10.200.0.6). Core riservati e profilo prestazioni non applicati a Cornalba. Suono non verificato all'ascolto.

### 2026-12-24 — JACK senza modalità sincrona: niente più blocchi di 213 ms

L'utente ha tolto «Sincrono» in QjackCtl e riavviato JACK (`sync=false`, 256×3); FX-Kit 4.3.3 riavviato su sua richiesta, collegamenti presenti. Stessa prova: VLC aperto sei volte tra 19:10:28 e 19:11:01. Un solo inceppamento (19:10:44): JACK indica `PipeWire` ancora in esecuzione a fine ciclo e, in attesa dietro di lui, i due stadi della Matrice e `NVidia_7_out`. Nessuna escursione oltre 64 campioni e nessun riavvio dei ponti (prima circa 10.000 campioni e 53 s di recupero); letture successive entro 7 campioni. Al controllo Brave non aveva flussi attivi: non accertato che suonasse durante la prova. Prova ripetuta con Brave in riproduzione: VLC aperto due volte (19:13:15 e 19:13:23), nessun inceppamento, errore JACK o riavvio, ponti entro 6 campioni alla lettura delle 19:13:32. Costo atteso: circa un periodo (5,3 ms) di latenza, non misurato; l'utente non lo nota con la chitarra. Resta aperto perché PipeWire ritardi quando un flusso si apre o si chiude.

### 2026-12-24 — 4.3.3 alla prova: blocchi JACK di 213 ms, modalità sincrona

FX-Kit riavviato alle 19:06 con la 4.3.3 su richiesta dell'utente, collegamenti invariati. Prova dell'utente aprendo e chiudendo VLC con Brave attivo: inceppamenti alle 19:07:22 e 19:07:49, nessun riavvio dei ponti e nessuna rotta persa. Il nuovo registro: `U192k_in` fuori passo di 10118 campioni e `NVidia_7_out` di 10248, rientrati in 53 s (due inceppamenti ravvicinati). 10240 campioni = 213 ms = 40 periodi: l'intero grafo JACK si ferma in attesa di un client in ritardo (errori `ProcessGraphSync`, solo in modalità sincrona; `sync` è attivo in `conf.xml`). Con uno scarto simile zita corregge al limite del 5%: è lo spostamento di tonalità sentito dall'utente, e la 4.3.3, non riavviando più, lo lascia durare più a lungo. Da valutare: disattivare la modalità sincrona da QjackCtl (circa un periodo di latenza in più) e, in FX-Kit, riallineare subito il ponte quando lo scarto è grande. NVidia 3 non è più collegata a PipeWire: rotta persa con il vecchio difetto e non rimessa.

### 2026-12-24 — 4.3.3: ponti lasciati recuperare e collegamenti della Matrice non più persi

Con autorizzazione dell'utente («correggi i due difetti e installa la nuova versione»). Osservato alle 18:57:35 (probabile chiusura di VLC): errori JACK in un ciclo, dopo 10 s riapertura di tutti i ponti zita e, alle 18:57:47, rotte PipeWire→NVidia 3 e 7 cancellate dalle preferenze. (1) `bridge_watch.rs`: dai sorgenti di zita-ajbridge 0.8.4, dopo un inceppamento l'anello a 0,05 Hz rientra da solo in 10–20 s; il rilevatore scattava a 10 s con errore ancora oltre 64 campioni. Ora non riavvia se l'errore è sceso almeno a metà del massimo degli ultimi 10 s; errore fermo, rapporto oscillante, dati non validi e sincronizzazioni ripetute riavviano come prima. Riavvii con motivo ed escursioni rientrate vanno nel journal di `fx-kit-server`. (2) `matrix.rs`: un ponte riaperto tra due controlli (500 ms) appariva come scollegato da un altro programma e la rotta veniva cancellata; ora viene rifatta, e solo la Matrice toglie una scelta. Se un altro programma la stacca di nuovo entro 10 s resta staccata ma salvata. L'attesa di 20 s resta per i programmi (scelta dell'utente), non per le schede ancora presenti, il cui ponte può richiedere 25 s.

Che il riavvio delle 18:57 venisse da questa soglia è dedotto da tempi e sorgenti, non letto da un registro. Resta possibile l'oscillazione di tonalità durante il recupero di zita, segnalata dall'utente. Test del workspace (72) e clippy puliti; il test del recupero fallisce con la vecchia logica. `fx-kit-bundle_4.3.3_amd64.deb` (SHA256 `0f08281d…`): `validate_audio_runtime.py --rust-isolated --packaged` superato, installato sul PC, self-test OK; motore non riavviato, momento lasciato all'utente. Non pubblicata, commit non inviati, Cornalba e Windows non aggiornati.

### 2026-12-24 — VLC riportato su PipeWire

Su richiesta dell'utente, che dopo buffer a 3 e core riservati non sente più disturbi cambiando video: ripristinato `~/.config/vlc/vlcrc` dalla copia `vlcrc.bak-20261224` (`aout=any`, uscita scelta da VLC: PulseAudio/PipeWire). Provato con un file silenzioso. Il pacchetto `vlc-plugin-jack` resta installato e la copia conservata.

### 2026-12-24 — Scatti audio: guasto JACK, buffer a 3 e 4 core riservati

L'utente ascolta dalla NVidia 7 (HDMI) e sente scatti, non fruscio. Misure: Brave pulito fino all'ingresso di NVidia 7, salvo un blocco perso di 5 ms; xrun segnalati tutto il giorno (4–25 ogni dieci minuti), quasi tutti di JACK, e 36 riaperture del ponte NVidia 7 (in parte per i lavori della giornata). Provato con il consenso dell'utente il profilo energetico `performance` (prima `balanced`): lasciato attivo; confronto non valido per il guasto seguente.

Guasto: verso le 18:39 `jack_sink` è sparito e PipeWire non rispondeva; il watchdog creato oggi lo ha riavviato, ma l'arresto è scaduto dopo 90 s e nel frattempo JACK è entrato in errore (ponte `U192k_in` compreso), con circa 9 xrun al secondo anche dopo. Causa del blocco di PipeWire non nota. Aggiunto `TimeoutStopSec=5` nei drop-in `30-always-restart.conf`. L'utente ha riavviato JACK da QjackCtl con 3 periodi (256×3): 0 xrun e 0 errori in 20 s. Il motore di FX-Kit si era fermato: riavviato con il lanciatore (4.3.2).

Su richiesta dell'utente riservati 4 core all'audio: `~/.local/bin/audio-cpu` con servizio utente `audio-cpu.service` (abilitato) assegna JACK, FX-Kit, ponti e PipeWire ai core 4–7 del processore 0 (CPU 4-7,16,20,22,23) e gli altri programmi dell'utente ai restanti. Non riguarda servizi di sistema, container e VM di altri utenti, che possono ancora usare quei core. Verificate le assegnazioni. Annullare: `systemctl --user disable --now audio-cpu` (ripristina tutte le CPU). Fuori dal repository, FX-Kit non modificato. Aperto: conteggio degli xrun a lungo termine.

### 2026-12-24 — Canale JACK «Browser» annullato, audio di PipeWire ripristinato

Su richiesta dell'utente («la friggitoria persiste, rimetti tutto come prima»): annullato quanto descritto nella voce qui sotto. Rimossi canale «Browser», servizio, `~/.asoundrc`, `10-solo-video.conf` e lanciatori sostitutivi; ripristinato il lanciatore Grok; `pipewire-pulse` smascherato e abilitato, watchdog riabilitato. Verificato: `jack_sink` predefinito, un solo client PipeWire collegato a `system:playback_1/2`, servizi attivi. Il Brave dell'utente era stato riavviato sul canale JACK e va riavviato di nuovo. Le rotte della Matrice PipeWire→NVidia (−20 e −17 dB) sono salvate ma scadute dopo 20 s: tornano rimettendole a mano o al riavvio di FX-Kit. Restano salvate rotte «Browser» inutilizzate.

Dato utile: il rumore c'era anche con Brave direttamente in JACK, mentre 30 s registrati all'uscita di «Browser» non avevano buchi, salti né saturazione. PipeWire quindi non basta a spiegarlo; il guasto è probabilmente a valle (uscita JACK, bridge zita verso NVidia, schede). Causa non dimostrata. Contesto osservato: JACK con 256×2 frame, bridge 256×4, carico 15–21 su 32 thread, governor `powersave`.

### 2026-12-24 — Canale JACK «Browser» e audio di PipeWire spento

Richieste dell'utente: rumore («grattarola») all'apertura del browser, un canale solo JACK, poi «spegnere definitivamente pipewire». Tutto fuori dal repository, nessuna modifica a FX-Kit. Creato il client C `~/.local/src/browser-jack/browser-jack.c` → `~/.local/bin/browser-jack-channel`, servizio utente `browser-jack-channel.service` (abilitato): client JACK fisso «Browser», `in_1/2` → `out_1/2`, collegato a `system:playback_1/2`; non avvia mai JACK. Brave e Chrome vi scrivono con il plugin ALSA→JACK (`pcm.browserjack` in `~/.asoundrc`) tramite `~/.local/bin/browser-jack`, che imposta un `PULSE_SERVER` inesistente (ereditato anche dai programmi aperti dal browser) e `--alsa-output-device`; senza canale avvia il browser normalmente. Lanciatori sostitutivi in `~/.local/share/applications` per Brave e Chrome, e modificato quello dell'app Grok di Brave. Canale fisso perché i browser chiudono le porte in pausa e la Matrice dimentica le rotte dopo 20 s. Prove con profili temporanei: Chrome diretto in JACK, 24 s di tono senza discontinuità; Brave nel canale, 20 s senza buchi (una variazione minima rilevata con soglia molto bassa); due schede insieme collegate correttamente. Origine esatta del rumore non dimostrata: il tunnel PipeWire registrava xrun ripetuti.

Spento l'audio di PipeWire: `pipewire-pulse` (socket e servizio) mascherato, `pipewire-jack-watchdog` disabilitato, `module.jackdbus-detect = false` in `~/.config/pipewire/pipewire.conf.d/10-solo-video.conf`. PipeWire e WirePlumber restano attivi solo per il video, perché OBS usa `pipewire-screen-capture-source` e la sessione è Wayland. Verificato: nessun nodo audio, client PipeWire uscito da JACK, JACK e FX-Kit attivi, altri collegamenti invariati. Conseguenze: senza audio i programmi che usano solo PulseAudio (Discord, Firefox, suoni di sistema). Ripristino: `systemctl --user unmask --now pipewire-pulse.socket pipewire-pulse.service`, rimuovere `10-solo-video.conf`, riavviare pipewire e riabilitare il watchdog. Aperto: il Brave dell'utente va riavviato; rotte «Browser» → NVidia da impostare nella Matrice (restano salvate quelle di PipeWire); microfono nel browser, cattura OBS e riavvio del PC non provati.

### 2026-12-24 — Cornalba aggiornato alla 4.3.2

Su richiesta dell'utente («aggiorna Cornalba»): `fx-kit-bundle_4.3.2_amd64.deb` (SHA256 `7506ea40…`, controllato in `dist/` e dopo il trasferimento) copiato in `/var/tmp` su `cornalba.yais.vpn` e installato con `sudo -n dpkg -i` sopra la 4.3.1. Versione installata 4.3.2, `fx-kit self-test` OK, file in `~/.config/fx-kit` invariati. VPN `openvpn@yais-cornalba.service` attiva con MainPID 3260 e `tun0` 10.200.0.6 invariati prima e dopo. FX-Kit non era in esecuzione su Cornalba e non è stato avviato.

### 2026-12-24 — 4.3.2: VLC riconosciuto come coppia stereo

Segnalazione dell'utente: nella Matrice JACK VLC compariva come due canali singoli invece che stereo. Causa: VLC ripete il proprio nome nelle porte (`VLC:VLC_out_1`) e l'espressione comune di `routing_labels.rs` non le riconosceva come canali. Ora `own_port` toglie dal nome della porta quello del suo client (anche se JACK lo ha numerato, «VLC-01») prima del riconoscimento, per Matrice ed etichette e per qualsiasi programma. Nuovo test; test del workspace e `validate_audio_runtime.py --rust-isolated` riusciti. `fx-kit-bundle_4.3.2_amd64.deb` (SHA256 `7506ea40…`) installato sul PC, self-test eseguito; FX-Kit riavviato alle 15:42 tramite lanciatore su richiesta dell'utente (FX_KIT_RUNTIME_VERSION=4.3.2, JACK attivo prima e dopo, collegamenti audio invariati; non ricreati i due collegamenti MIDI automatici PipeWire↔SINCO). L'utente ha confermato che VLC ora è stereo. Decisioni dell'utente: VLC non va aggiunto agli ingressi delle Routings e resta l'attesa di 20 s della Matrice per le porte scomparse. Correzione alla voce su VLC qui sotto: nella Matrice VLC è selezionabile. Non pubblicata, commit non inviati, Windows non aggiornato; Cornalba aggiornato in seguito (voce sopra).

### 2026-12-24 — VLC impostato per usare solo JACK

Su richiesta dell'utente. Installato `vlc-plugin-jack` 3.0.20-3ubuntu0.1~esm2 (nessun altro pacchetto modificato); in `~/.config/vlc/vlcrc` `aout=jack,none` (nessun ripiego su PipeWire), client JACK «VLC» collegato automaticamente a `system:playback_1/2`, la stessa scheda su cui suona PipeWire. Copia precedente in `~/.config/vlc/vlcrc.bak-20261224`. Verificato con un file silenzioso da riga di comando: porte `VLC:VLC_out_1/2` collegate, nessuno stream in PipeWire, nessun nuovo errore jackdbus, uscita regolare. Non verificati: ascolto reale e uso dall'interfaccia grafica. Limite: FX-Kit propone come ingressi solo porte fisiche, schede rilevate e PipeWire, quindi dal codice VLC non risulta selezionabile nel routing e non entra nel mix (né in OBS) senza un collegamento manuale; FX-Kit non modificato.

### 2026-12-24 — Audio di OBS spostato da PipeWire a JACK

Dopo il guasto del tunnel (voce seguente) l'utente ha scelto di mettere OBS in JACK e ha sostituito in OBS le due sorgenti PulseAudio con una sola «JACK Input Client», presente nelle scene «Webcam 1», «CAM + WinCap» e «WinCap Only». Verificato in sola lettura alle 15:26: nessun client o stream di OBS in PipeWire; `OBS Studio: JACK Input Client:in_1/2` collegati a una destinazione FX-Kit alimentata da `FXKit_Rust_Output`, ricollegata da sola a ogni riapertura di OBS. Nessun errore jackdbus dopo le 15:24:19. Non verificati: passaggio effettivo del suono e tenuta nel tempo. La sorgente video «Screen Capture (PipeWire)» resta nella scena «CAM + WinCap» e può usare PipeWire per il solo video.

### 2026-12-24 — PipeWire sparito da JACK: ripristino automatico del tunnel

L'utente segnalava PipeWire di nuovo sparito e ha chiesto un riavvio automatico in caso di crash. Il processo non era morto: alle 15:17:28 un errore su uno stream di OBS (`port_use_buffers … Input/output error`) ha mandato in errore `mod.jack-tunnel` («Broken pipe»), il client JACK «PipeWire» è uscito e `module-jackdbus-detect` (PipeWire 1.0.5) non lo ha ricreato; restava solo `auto_null`. `Restart=on-failure` non poteva quindi intervenire. Installati sul PC locale, fuori dal pacchetto FX-Kit: `~/.local/bin/pipewire-jack-watchdog` con il servizio utente `pipewire-jack-watchdog.service` (abilitato), che ogni 3 s cerca il sink `jack_sink` e dopo 3 controlli falliti, solo se JACK è avviato e `pipewire.service` attivo, riavvia pipewire, wireplumber e pipewire-pulse, con attese crescenti fino a 300 s se non basta; drop-in `30-always-restart.conf` per i tre servizi (`Restart=always`, 2 s, nessun limite di tentativi). Il sorvegliante non carica mai un secondo tunnel. Verificato sul guasto reale: intervento alle 15:21:16, tunnel ripristinato alle 15:21:29, un solo client «PipeWire», predefiniti `jack_sink`/`jack_source`, stream di Chrome ricollegati; JACK e FX-Kit non riavviati. Dopo il riavvio 30 righe di errore `SuspendRefNum`/`ProcessWriteSlaves` in jackdbus tra 15:21 e 15:22 (21 nel resto della giornata), poi 3 nei 45 s successivi; carico della macchina alto (OBS, compilazioni e test di altri progetti), causa non dimostrata. Non verificati: uccisione forzata dei processi (non provata per non interrompere l'audio in uso), avvio dopo un riavvio del PC, monitoraggio audio di OBS dopo il ripristino. La causa dell'errore di OBS non è corretta. Per disattivare: `systemctl --user disable --now pipewire-jack-watchdog`.

### 2026-12-23 — Audio bloccato all'avvio di YouTube: tunnel PipeWire↔JACK doppio

L'utente segnalava che avviando YouTube si bloccava tutto l'audio. Dopo il riavvio di PipeWire e JACK delle 17:52 in JACK c'erano due client identici, «PipeWire» e «PipeWire-01»: il tunnel che il demone `pipewire` carica da sé (`module.jackdbus-detect = true` in `/usr/share/pipewire/pipewire.conf`, sink `jack_sink`) e quello aggiunto da me nella voce precedente con `~/.config/pipewire/pipewire-pulse.conf.d/30-jack-tunnel.conf` (sink `jack_out`, predefinito). Entrambi collegati automaticamente a `system:playback_1/2` e `system:capture_1/2`. Con uno stream attivo il grafo JACK andava in stallo: centinaia di `mod.jack-tunnel: Xrun` in pipewire e pipewire-pulse e `SuspendRefNum error` / `ProcessWriteSlaves error` continui in jackdbus. In mattinata il modulo di sistema non aveva creato il tunnel, perciò l'aggiunta sembrava necessaria: era un errore mio non aver previsto che dopo un riavvio sarebbero partiti entrambi. Correzione: file rinominato in `30-jack-tunnel.conf.disabled`, modulo pulse scaricato a runtime (`pactl unload-module`), predefiniti `jack_sink`/`jack_source`. Verificato: un solo client «PipeWire» in JACK, ultimo errore jackdbus alle 17:58:57 e nessun xrun dopo; pipewire-pulse e FX-Kit attivi, nessun servizio riavviato. Non verificato: riproduzione YouTube dopo la correzione e comportamento al prossimo avvio (se il modulo di sistema non si agganciasse più, non riaggiungere un secondo caricamento senza prima controllare). Collegamenti automatici del tunnel alle porte `system:` lasciati invariati.

### 2026-12-23 — Tunnel PipeWire↔JACK ripristinato e reso permanente

Dopo il riavvio della workstation (14:09) PipeWire era sparito dalla pagina di routing di FX-Kit: il client JACK «PipeWire» (`playback_FL/FR`, `capture_FL/FR`) creato da `mod.jack-tunnel` non esisteva più e PipeWire mostrava solo «Dummy Output». Il tunnel era stato caricato a runtime e non era presente in nessuna configurazione: nessun file in `~/.config/pipewire` lo conteneva, nemmeno negli snapshot di inizio dicembre, quindi viveva solo finché restava attivo il processo. Chi lo avesse caricato in origine non è stato individuato: l'utente ha chiesto di interrompere la ricerca. Su richiesta è stato ricaricato con `pactl load-module module-jackdbus-detect channels=2` dentro `pipewire-pulse` (PID 17515). Verificato in JACK un solo tunnel, con porte audio e MIDI (`playback_0`/`capture_0`), più `jack_out`/`jack_in` a 2 canali e 48 kHz in PipeWire. Il modulo id 28 già presente non aveva creato alcun tunnel. Con `jack.connect` predefinito il tunnel si collega da solo a `system:playback_1/2`, `system:capture_1/2` e `a2j:SINCO`: lasciato invariato e segnalato all'utente. Poi, su richiesta, il tunnel è stato reso permanente con `~/.config/pipewire/pipewire-pulse.conf.d/30-jack-tunnel.conf` (`pulse.cmd` load-module, flag `nofail`). Sintassi verificata con `spa-json-dump`. Il caricamento al riavvio non è ancora verificato: `pipewire-pulse` non è stato riavviato, per non interrompere l'audio in uso. Da controllare al prossimo avvio che ci sia un solo client «PipeWire» in JACK.

### 2026-12-23 — Cornalba aggiornato al deb definitivo della 4.3.1

Su richiesta dell'utente («aggiorna Cornalba»): `fx-kit-bundle_4.3.1_amd64.deb` della release (SHA256 `8830b42c…`, controllato in `dist/` e dopo il trasferimento) copiato in `/var/tmp` su `cornalba.yais.vpn` e reinstallato con `sudo -n dpkg -i` sopra la prima build 4.3.1. Versione 4.3.1, manuale italiano installato identico a quello della release, `fx-kit self-test` OK. VPN `openvpn@yais-cornalba.service` attiva con MainPID 3260 e `tun0` 10.200.0.6 invariati prima e dopo. FX-Kit su Cornalba non riavviato.

### 2026-12-23 — Release v4.3.1 pubblicata

Su richiesta dell'utente («manda tutto su github con la release»). Manuali 4.3.1 rigenerati (reportlab in venv nello scratchpad) e controllati con estrazione del testo: presenti i testi dalla 4.2.0 alla 4.3.1. Deb amd64 ricostruito con i manuali nuovi (SHA256 `8830b42c…`, diverso dal `fc00645b…` installato prima, cambiano solo i manuali) e reinstallato sul PC, self-test OK; motore non riavviato. ARMHF con `build_raspberry_deb.py`. MSI Windows costruito, come per le release precedenti, dal payload della 4.1.8 copiato in `release-4.3.1`: motore e launcher ricompilati per `x86_64-pc-windows-gnu` con la feature `windows-launcher` (clippy Windows pulito), interfaccia web, traduzioni, VERSION e manuali nuovi. Versioni nei pacchetti (ProductVersion MSI 4.3.1, ARMHF 4.3.1) e SHA256 verificati. PDF committati, tag annotato `v4.3.1` e commit inviati a origin. Release `v4.3.1` in somotechsrl/FX-Kit come più recente (Latest), con note dalla 4.1.8: tre pacchetti, checksum e manuali it/en, nessun ZIP. Cornalba resta con il deb 4.3.1 della prima build (`fc00645b…`, stesso codice ma senza i manuali aggiornati): non reinstallato, perché non richiesto. Windows 11 non aggiornato, MSI non copiato sulla Scrivania.

### 2026-12-23 — Cornalba aggiornato alla 4.3.1 e commit inviati su GitHub

Su richiesta dell'utente («aggiorna Cornalba, e aggiorna la repository»): `fx-kit-bundle_4.3.1_amd64.deb` (SHA256 `fc00645b…`, controllato in `dist/` e dopo il trasferimento) copiato in `/var/tmp` su `cornalba.yais.vpn` e installato con `sudo -n dpkg -i` sopra la 4.1.8. Versione installata 4.3.1, `fx-kit self-test` OK. VPN `openvpn@yais-cornalba.service` attiva con MainPID 3260 e `tun0` 10.200.0.6 invariati prima e dopo. FX-Kit su Cornalba non riavviato. Inviati a origin (somotechsrl/FX-Kit, ramo main) i commit dalla 4.2.0 alla 4.3.1 e questa voce. Nessuna release o tag nuovi, nessun pacchetto caricato su GitHub. I PDF dei manuali in `docs/`, modificati e non aggiornati ai testi delle ultime versioni, non sono stati committati.

### 2026-12-23 — 4.3.1: etichette sopra i campi del Master e «Partono con Play»

Su richiesta dell'utente (screenshot della 4.3.0), nella riga dei controlli del Master Loop Control le etichette Sync e Fade (s) stanno ora sopra i campi, come negli altri campi. I pulsanti B, L1…L6 hanno l'etichetta «Partono con Play» (in inglese «Start with Play»), in un gruppo `master-field` e non in una `label`, così un clic sul testo non attiva il primo pulsante. Riga allineata in basso. Container query invariata: con pannello stretto il gruppo va su una riga propria. Verificato con Chrome headless (proxy in sola lettura, nessun POST) a 1200, 1040 e 390 px. Cambiano solo `index.html`, `app.css` e le traduzioni. `fx-kit-bundle_4.3.1_amd64.deb` (SHA256 `fc00645b…`) installato, self-test OK. Su richiesta dell'utente FX-Kit riavviato tramite lanciatore: FX_KIT_RUNTIME_VERSION=4.3.1, fase `running` senza errori, JACK attivo prima e dopo, UMC agganciata come prima. Scelta B/L1…L6 conservata dopo il riavvio: B e L1 accesi, L2–L6 esclusi. Non pubblicata, Cornalba non aggiornato.

### 2026-12-23 — 4.3.0: pulsanti B, L1…L6 nel Master Loop Control e riga di attività nella Pedaliera

Richiesta dell'utente: scegliere quali loop (oltre alla batteria) il Master fa partire, con pulsanti B, L1…L6 abilitabili. Scelte dell'utente: i loop esclusi restano fermi; accendendo un pulsante mentre il Master suona la parte riparte alla battuta successiva, spegnendolo si ferma subito; la scelta è salvata con il loop salvato (scena). Una prima estensione richiesta («se abilito il loop con Play il bottone si accende») è stata poi annullata dall'utente: lo stato dei loop non modifica i pulsanti, che solo avviano o fermano la parte scelta. Implementazione: `DrumSettings.master_drums` e `master_loops_off` (valori predefiniti: tutto acceso, quindi le scene e le preferenze già salvate restano compatibili) e nuovo comando `master-part`. Nel motore `master_part` usa i pending `restart` esistenti alla battuta calcolata da `next_bar` (con la funzione comune `next_round`) e lo stop immediato. Per la batteria usa un volume nullo, il tempo continua e il suono riprende alla battuta (`drums_unmute_at`, `drum_gain`). `start_drums` riallinea solo i loop abilitati e ferma gli esclusi; Nuovo riaccende tutti i pulsanti. Interfaccia: i pulsanti stanno nella riga dei controlli del Master; se il pannello è stretto (container query 31rem, quindi anche su mobile) vanno su una riga propria. Verificati con Chrome headless (proxy in sola lettura, nessun POST) a 1040, 1200 e 1600 px e a 390 px. Richiesta successiva dell'utente: nella barra di stato della Pedaliera una riga breve, solo informativa, su cosa sta succedendo. Ora `activitySummary` mostra, quando non c'è un messaggio, ad esempio «Batteria ▶ 98 BPM · L1 Play · L2 REC», oppure «Fermo» o «Motore spento». Testi di manuale it/en, guida e aiuto «i» del Master aggiornati, traduzioni aggiunte; PDF non rigenerati. Nuovo test `saved_drum_settings_without_master_parts_start_everything`; test e clippy del workspace puliti. `fx-kit-bundle_4.3.0_amd64.deb` (SHA256 `c94d2f4a…`) installato sul PC, self-test OK. Su richiesta dell'utente FX-Kit riavviato tramite lanciatore: FX_KIT_RUNTIME_VERSION=4.3.0, fase `running` senza errori, JACK attivo prima e dopo, UMC agganciata come prima, `master_drums` vero e nessun loop escluso. Il comportamento durante l'esecuzione non è stato provato dal vivo. Non pubblicata, Cornalba non aggiornato.

### 2026-12-23 — 4.2.3: lo Stop con fade abbassa anche il Monitor

Richiesta dell'utente: «il fade deve agire anche sul monitor». Scelte dell'utente: finito il fade il Monitor torna subito al suo volume; lo stop immediato (senza fade) non lo modifica. In `engine.rs` il nuovo `monitor_fade` parte con lo Stop con fade del Master o della batteria. Usa la stessa curva lineare della batteria (nuova funzione condivisa `fade_gain`, ora usata anche dal fade della batteria). `monitor_gain` applica il fade sia nel `tick` sia nel `route` periodico, che prima reimpostava il volume pieno ogni 100 ms. Play annulla il fade del Monitor; lo spegnimento del motore lo azzera. Lo Stop con fade di un singolo loop non tocca il Monitor, perché gli altri loop possono continuare a suonare. Testo aggiunto a manuale it/en e guida HTML; PDF non rigenerati. Nuovo test `fade_gain_falls_linearly_to_silence`; test del workspace e clippy del motore puliti. `fx-kit-bundle_4.2.3_amd64.deb` (SHA256 `b8b9c641…`) installato sul PC, self-test OK. Su richiesta dell'utente FX-Kit riavviato tramite lanciatore: FX_KIT_RUNTIME_VERSION=4.2.3, fase `running` senza errori, JACK attivo prima e dopo, UMC agganciata come prima. Comportamento non ascoltato dal vivo. Non pubblicata, Cornalba non aggiornato.

### 2026-12-23 — 4.2.2: motore spento e segnalato quando JACK si ferma; finestra Routings nera

L'utente ha segnalato l'apertura di Routings con una finestra nera (screenshot). Diagnosi: il server JACK condiviso era stato fermato alle 11:00:51 tramite D-Bus («Stopping jack server...» nel log di jackdbus, probabilmente da QjackCtl). Il motore 4.2.1 restava in fase `running` senza errori, con i client JACK morti, e nel periodo osservato (circa 11:33–11:37) rispondeva in 26–36 s anche alla pagina `/`. La finestra Routings mostrava quindi solo lo sfondo, senza nemmeno il titolo statico. Pochi minuti dopo il motore rispondeva di nuovo in 1–20 ms, con JACK ancora fermo: la causa precisa del rallentamento di quel periodo non è stata individuata (nello stesso intervallo l'utente aveva eseguito `smt-on`). Ho escluso la modifica `setText` della 4.2.0 sospettata dall'utente: la stessa `app.js`, provata in Chrome headless (proxy in sola lettura, nessun POST), disegna la vista Routings completa e senza errori JavaScript. Correzione 4.2.2 in `engine.rs`: la nuova `jack_lost`, chiamata da `tick`, rileva che JACK ha spento i nostri client (stadio di uscita o dei canali non più `alive`). Conferma con `jack_probe` al massimo ogni 2 s, spegne il motore e mostra «JACK fermo: motore spento. Avvia JACK da QjackCtl, poi accendi il motore», tradotto in inglese. Un client espulso mentre il server risponde viene lasciato ai controlli esistenti. Frase corrispondente aggiunta a manuale (`build_manual.py`, `manual_en.json`) e guida HTML; PDF dei manuali non rigenerati. Test Rust del workspace e clippy del motore puliti. Immagine runtime 4.2.2 creata, `fx-kit-bundle_4.2.2_amd64.deb` (SHA256 `7d6f292d…`) installato sul PC, self-test OK. Il comportamento con JACK fermo non è stato provato dal vivo. Il motore in esecuzione (4.2.1) non è stato riavviato, JACK resta fermo e non è stato avviato da me. Nella diagnosi ho stampato per errore nel mio output il token Web locale, che cambia al prossimo riavvio del motore. Poi l'utente ha avviato JACK da QjackCtl e, su sua richiesta, ho riavviato FX-Kit tramite lanciatore: FX_KIT_RUNTIME_VERSION=4.2.2, fase `running` senza errori, risposte del motore in 1–20 ms, UMC agganciata come `U192k_in` (capture 2 → Carla GFX, capture 3 → PRE 3). Non pubblicata, Cornalba non aggiornato.

### 2026-12-23 — 4.2.1: nessuna porta `system:` sul JACK del desktop; UMC di nuovo agganciata per nome

Correzione di quanto fatto nella voce precedente. L'utente ha stabilito come regola permanente: FX-Kit non usa porte `system:` (né `capture` né `playback`), le schede si agganciano per nome con i loro bridge; la configurazione del driver/master di JACK si fa da QjackCtl e mai da FX-Kit (né da me con `jack_control`). Avere portato JACK sulla UMC con `jack_control` e scritto `system:capture_N` nelle preferenze è stato quindi un mio errore. Rilevate prima le discrepanze: preset QjackCtl `hw:PCH`, 512 frame, Periods 1 (ALSA lo porta a 2), «Stop JACK all'uscita» attivo; jackdbus e server su `hw:U192k` 256×3 impostati da me. Con il consenso dell'utente: FX-Kit fermato, JACK riportato dall'utente su `hw:PCH` (512×2) da QjackCtl, `device.json` riportato a `U192k_in:capture_N` (solo le 5 righe cambiate rispetto alla copia), FX-Kit 4.2.0 riavviato: UMC di nuovo agganciata da `zita-a2j` come `U192k_in`, capture 2 → Carla GFX, capture 3 → PRE 3, nessun collegamento di FX-Kit verso `system:`. Codice 4.2.1: nuovo campo `PortInfo.hidden` (porte del driver dummy e, sul JACK condiviso del desktop Linux, tutte le `system:`), usato da sorgenti, uscite e matrice al posto di `dummy`; Windows e le schede headless, che gestiscono il proprio JACK sulla scheda scelta, mantengono le `system:`. Test nuovo `hidden_system_ports_are_never_offered`, test Rust e clippy puliti. Installata sul PC, motore non riavviato con la 4.2.1. Non pubblicata, Cornalba non aggiornato. Memoria del progetto aggiornata con la regola.

### 2026-12-23 — JACK sulla UMC404HD, matrice salvata e pulsanti che perdevano i clic (4.2.0)

JACK desktop portato sulla UMC404HD su richiesta dell'utente («fai tu con jack_control e riavvia FX-Kit»). L'utente aveva prima tentato da QjackCtl: il preset puntava a `hw:NVidia` con Periods 1 e il server è stato avviato da QjackCtl su `hw:PCH` (512×2) poco prima del mio comando, che è stato quindi ignorato. Con FX-Kit fermo ho impostato via `jack_control` driver `alsa`, `hw:U192k` (per nome), 48 kHz, 256 frame, 3 periodi, duplex, e riavviato JACK: 4 ingressi e 4 uscite `system:`, nessun bridge sulla UMC, bridge `zita-j2a` solo verso NVidia HDMI. Attenzione: QjackCtl in modalità D-Bus reimpone il proprio preset (ancora NVidia/Periods 1) se si avvia JACK da lì. Le preferenze (`~/.config/fx-kit/device.json`) indicavano gli ingressi come `U192k_in:capture_N`: con il consenso dell'utente, FX-Kit fermo, copia `device.json.before-umc-master-20261223` e sostituzione con `system:capture_N` (5 occorrenze, impostazioni dei canali intatte); dopo il riavvio capture 2 → canale 1 (Carla GFX) e capture 3 → PRE 3 collegati. La funzione nel programma per scegliere la scheda di riferimento JACK era stata richiesta e poi annullata dall'utente («anzi no», «lascia stare»): non realizzata. Segnalazione «le impostazioni della matrice non vengono salvate»: la Matrice JACK teneva collegamenti e volumi solo in memoria. Ora `Preferences.matrix_routes` (sorgente, destinazione, dB) è aggiornata solo dalle scelte esplicite (e da una disconnessione fatta fuori da FX-Kit), ripristinata all'apertura del grafo con attesa delle porte; una scheda assente non cancella la scelta salvata. Verificato nel codice che volumi di canale, monitor, uscite, POST FX e batteria erano già salvati, e che volume (`wet`) e pan dei loop sono nello stato e nelle sessioni SooperLooper delle scene. Pulsante motore «da cliccare tre volte»: misura via API con il consenso dell'utente: arresto 2,42 s (stato bloccato nel frattempo), avvio 1,3 s. Causa dei clic persi: ogni 150 ms l'interfaccia riscriveva `textContent` dei pulsanti anche se invariato, sostituendo il nodo di testo; WebKitGTK scarta il clic se il nodo premuto in mousedown viene sostituito prima del rilascio. Nuova funzione condivisa `setText` (scrive solo se cambia) applicata a 32 aggiornamenti; in Chrome headless (proxy in sola lettura, 0 POST) il pulsante non subisce più sostituzioni. Non verificato a schermo nella finestra WebKit. Versione 4.2.0 (minor per la nuova impostazione), test Rust e clippy puliti, installata sul PC; motore non ancora riavviato con la 4.2.0. Non pubblicata, Cornalba non aggiornato.

### 2026-12-23 — 4.1.8: audio ondeggiante, bridge zita sganciati e supervisione cieca; release

L'utente segnalava audio oscillante («andamento oscillante di zita»). Diagnosi in sola lettura: JACK desktop su driver `dummy` (periodo 1024), schede reali tramite bridge zita. `zita-j2a` verso NVidia HDMI (`NVidia_3_out`) completamente sganciato (errore di fase circa −8,46 milioni di campioni, rapporto `nan`), `zita-a2j` dalla UMC404HD con 15 errori `pollfd` e «excessive timing errors» ripetuti nel log. La supervisione del motore (`bridge_watch.rs`) non interveniva: zita stampa la traccia `-v` con stdio, che su un pipe è bufferizzata a 4 KiB (circa due minuti di righe); il rilevatore riceveva raffiche di righe nello stesso istante e, azzerando i campioni a ogni pausa, non raggiungeva mai i 10 s necessari. Errore di progetto mio, sfuggito ai test perché le righe vi arrivano una alla volta. Prima, su richiesta, chiuso VLC (riproduzione di una registrazione OBS, ~106% CPU); lo stack APITrader era stato riavviato alle 10:11 da altri (container con RestartCount 0), non toccato. Con il consenso dell'utente riavviati i due bridge con SIGINT: il motore li ha riaperti dopo ~30 s (RETRY_DELAY + FREE_DELAY) con gli stessi collegamenti; l'utente ha confermato la fine dell'oscillazione. Correzione 4.1.8 in `bridges.rs`: i bridge partono tramite `stdbuf -oL` (stesso pid per l'exec, SIGINT invariato; fallback diretto se stdbuf manca), comando costruito da `bridge_command` con test unitario. Test Rust di tutto il workspace e clippy puliti. Installata sul PC e FX-Kit riavviato tramite launcher (JACK attivo prima e dopo, FX_KIT_RUNTIME_VERSION 4.1.8); verificato con strace che entrambe le tracce zita arrivano ora una riga al secondo, agganciate (errore pochi campioni, rapporto ≈1,0000). Cornalba aggiornato alla 4.1.8 su richiesta (prima installazione e poi reinstallazione del deb definitivo con i manuali 4.1.8), self-test OK, VPN MainPID 3260 e tun0 10.200.0.6 invariati. Release su richiesta («manda tutto su github»): manuali 4.1.8 rigenerati, deb amd64 ricostruito con i manuali, ARMHF (primo tentativo fallito nel docker build, riuscito al secondo senza modifiche), MSI con payload 4.1.7, exe Windows invariati (bridges non compilato su Windows), interfaccia web, VERSION e manuali nuovi; ProductVersion 4.1.8, SHA256 verificati. Release `v4.1.8` pubblicata in somotechsrl/FX-Kit come più recente (Latest): tre pacchetti, checksum e manuali it/en, nessun ZIP; allegati riscaricati, SHA256 OK e manuali identici. Commit b11a9b3 e tag inviati insieme a 26fe5bc (schermata README). Rimane aperto: master JACK su timer software (`dummy`), che rende necessari i bridge per tutte le schede; non modificato. Windows 11 non aggiornato, MSI non copiato sulla Scrivania.

### 2026-12-23 — Cornalba aggiornato alla 4.1.7 e schermata della matrice nel README

Su richiesta dell'utente («aggiorna Cornalba»): `fx-kit-bundle_4.1.7_amd64.deb` (SHA256 1c5eae35…e271) trasferito in `/var/tmp` su `cornalba.yais.vpn`, checksum verificato, installato con `sudo -n dpkg -i` sopra la 4.1.2; versione installata 4.1.7 e `fx-kit self-test` OK. VPN `openvpn@yais-cornalba.service` attiva con MainPID 3260 e `tun0` 10.200.0.6 invariati prima e dopo. FX-Kit su Cornalba non riavviato. Poi, su richiesta («aggiorna anche la matrice in README»), rifatta `docs/images/grid.jpg` con Chrome headless separato (profilo nello scratchpad, proxy in sola lettura sull'istanza locale, nessun POST): matrice 7×9 con le coppie stereo unite di default, finestra adattata dalla richiesta di misura (1237×593, nessuna barra), scala 1,5. Testo alternativo del README aggiornato (pulsanti Separa). Le immagini dei manuali non sono state rifatte; nessuna nuova release pubblicata per questa schermata.

### 2026-12-22 — Release v4.1.7 pubblicata

Su richiesta dell'utente («aggiorna tutto»), con la 4.1.7 installata: i testi di manuale, traduzione e guida erano già aggiornati nella 4.1.6 (coppie stereo unite, finestra Routings su misura); manuali 4.1.7 rigenerati (reportlab in venv nello scratchpad) e controllati con estrazione del testo. Ricostruiti: deb amd64 con i manuali nuovi (reinstallato sul PC, self-test OK; motore non riavviato), ARMHF (`build_raspberry_deb.py`) e MSI Windows. Per l'MSI ho copiato il payload della 4.1.2 in `release-4.1.7`, con motore e launcher ricompilati per `x86_64-pc-windows-gnu` (clippy Windows pulito), interfaccia web, VERSION e manuali nuovi; le traduzioni non erano cambiate. Versioni nei pacchetti (ProductVersion MSI 4.1.7) e SHA256 verificati. Commit 9f1e753 e tag annotato `v4.1.7` inviati a origin, insieme ai commit locali dalla 4.1.3 alla 4.1.7. Release in somotechsrl/FX-Kit come più recente (Latest), con note dalla 4.1.2 (le 4.1.3–4.1.6 non sono state pubblicate): tre pacchetti, checksum e manuali it/en, nessun ZIP. Allegati riscaricati: SHA256 OK, manuali identici. Le schermate del README (`docs/images/grid.jpg`) mostrano ancora la matrice con i canali separati e non sono state rifatte. Windows 11 non aggiornato e MSI non copiato sulla Scrivania Windows; Cornalba non aggiornato. Il ridimensionamento della finestra Routings 4.1.7 non è ancora stato confermato a schermo dall'utente.

### 2026-12-22 — 4.1.7: Matrice JACK senza barre di scorrimento

Con la 4.1.6 (screenshot dell'utente) la finestra Routings si allargava ma l'ultima colonna restava tagliata. Le cause erano tre. La colonna delle sorgenti era larga in proporzione alla finestra (`clamp(10.5rem, 18vw, 14rem)`): crescendo la finestra si allargava anche lei e la misura calcolata non bastava più. In `fitMatrix` la manopola si dimensionava sul massimo tra cornice e tabella: una tabella più alta della finestra teneva le manopole grandi e le righe a 62 px invece di 53, e non rientrava mai. Infine l'altezza richiesta era stimata a 53 px per riga invece di essere misurata. Correzioni: colonna sorgenti fissa a 13rem; manopole calcolate solo sullo spazio della cornice; `fitMatrixWindow` misura in modo sincrono, prima del disegno, l'altezza naturale della tabella con manopole da 40 px e caselle da 16 px. Il nuovo `correctMatrixWindow` chiede l'eventuale differenza residua solo dopo un reale cambio di dimensione della finestra, al massimo 3 volte. Simulazione con Chrome headless (proxy in sola lettura, nessun POST) che applica le richieste come la finestra nativa: da 1040×760 la matrice 7×9 arriva a 1239×593 in un solo passo e senza scorrimento residuo (0/0); separando una coppia, 7×10 a 1351×593, sempre in un passo. Cambiano solo `app.js` e `app.css`. Versione 4.1.7, pacchetto `fx-kit-bundle_4.1.7_amd64.deb` (SHA256 `22547b0b…65b242`) installato, self-test OK. Il motore in esecuzione (4.1.6) serve già i file nuovi dal disco, quindi basta riaprire la finestra Routings; motore non riavviato, l'etichetta di versione resta 4.1.6 fino al prossimo riavvio. Non verificato a schermo da me. Nessuna release, nessun push.

### 2026-12-22 — 4.1.6: Routings dentro il proprio monitor, coppie stereo unite nella matrice

Con la 4.1.5 la finestra Routings, aperta a x=662 sul primo dei due monitor da 1920 px, si è allargata a 1880 px finendo per 622 px sul secondo monitor (screenshot dell'utente; posizione letta con `wmctrl`). Il limite considerava la larghezza del monitor ma non la posizione della finestra. In `rust/native/src/main.rs` la nuova `keep_on_monitor`, prima di applicare la nuova dimensione, sposta la finestra quanto basta per tenerla nel suo monitor con 20 px di margine. Usa Xlib (`XTranslateCoordinates`, `XMoveWindow`) sulla superficie X11 di GTK, perché GTK 4 non posiziona le finestre; la finestra nativa gira come X11 sotto XWayland. Su altri backend non fa nulla. Su richiesta dell'utente («raggruppa pure i canali stereo come default») nella Matrice JACK le coppie stereo partono unite: il browser ricorda ora le coppie separate (`fx-kit-matrix-split`) invece di quelle unite; la vecchia chiave `fx-kit-matrix-joined` non è più letta. Con i dispositivi attuali la matrice passa da 12×16 a 7×9 e la finestra chiede +184/−123 px a 1031×714, cioè circa 1215×591 px (Chrome headless su proxy in sola lettura, nessun POST). Ho aggiornato i testi di manuale (`build_manual.py`), traduzione (`manual_en.json`) e guida HTML (coppie unite, finestra su misura), ma non ho rigenerato i PDF dei manuali. Versione 4.1.6, clippy nativo pulito, pacchetto `fx-kit-bundle_4.1.6_amd64.deb` (SHA256 `fedec8eb…36aa98`) installato, self-test OK; Su consenso dell'utente FX-Kit riavviato tramite launcher: FX_KIT_RUNTIME_VERSION=4.1.6, JACK attivo prima e dopo, finestra aperta. Lo spostamento della finestra non è stato provato a schermo da me. Nessuna release, nessun push.

### 2026-12-22 — 4.1.5: finestra Routings su misura, intestazione principale stabile

Dopo la 4.1.4 l'utente ha segnalato che la Matrice JACK restava tagliata. La finestra in uso serviva già i file nuovi; il taglio dipendeva dalla dimensione minima delle celle. Una prima variante con zoom della tabella (non installata) è stata scartata su indicazione dell'utente: «mantieni le dimensioni delle box standard e rimpicciolisci/ingrandisci la finestra», senza sfarfallamenti, riadattandola, «anche quella del routing», solo quando cambia qualcosa. In `app.js` la funzione comune `requestWindowFit` pubblica `window.fxKitFitRequest` («id,larghezza,altezza») in un solo passo e chiama `resizeBy` per i browser. Lo Schema chiede l'altezza delle box alla larghezza attuale (e, tornando dalla matrice, la larghezza che aveva prima); la Matrice chiede la larghezza minima della tabella (celle standard) e righe da 53 px. La richiesta riparte solo se cambiano le dimensioni del layout dello Schema o il numero di righe e colonne della matrice; l'aggiornamento periodico e i ridimensionamenti dell'utente non la ripetono. In `rust/native/src/main.rs` la nuova `fit_requests` sostituisce, per la finestra Routings, il vecchio adattamento una tantum dell'altezza (`fxKitFitDelta`). Ogni 100 ms legge la richiesta e la applica una sola volta per id, in larghezza e altezza, entro il monitor; ignora le finestre massimizzate. Con 16 destinazioni la matrice standard è larga circa 2000 px: la finestra si ferma al bordo del monitor e il resto scorre.
Segnalazione successiva: «sfarfallio», poi «un refresh ogni tanto», nella finestra principale. Il processo web della finestra non era stato riavviato dall'apertura delle 23:08, quindi non si trattava di ricaricamenti completi. Ho osservato lo stato del motore in sola lettura per 2 e poi 3 minuti: nessuna risposta anomala, nessun errore né lentezza su 1165 richieste; cambiavano lo stato della batteria, il master e i messaggi. La scritta «Batteria · Avvio/Errore» nell'intestazione compariva e spariva con `hidden`, spostando gli elementi vicini e potendo mandare a capo l'intestazione (e quindi spostare tutti i pannelli). Ora resta sempre al suo posto con spazio riservato (`min-width` 9.5rem, invisibile quando vuota); lo stesso per il tempo JACK accanto al titolo. Non è dimostrato che fosse questa la causa del refresh osservato dall'utente. Ho verificato con Chrome headless su proxy in sola lettura (nessun POST): a 1031 e 390 px stessa altezza dell'intestazione e stessa posizione delle battute con e senza avviso. La richiesta della matrice (+983/+142 px a 1031×714) non si ripete dopo 4 s di aggiornamenti, e tornando allo Schema la finestra si riadatta. Il ridimensionamento della finestra nativa non è stato provato a schermo da me. Versione 4.1.5 (patch automatica), clippy della parte nativa pulito, pacchetto `fx-kit-bundle_4.1.5_amd64.deb` (SHA256 `6822181f…16e3f8`) installato, self-test OK; Su consenso dell'utente FX-Kit riavviato tramite launcher: FX_KIT_RUNTIME_VERSION=4.1.5, JACK attivo prima e dopo, finestra aperta. Nessuna release, nessun push.

### 2026-12-22 — 4.1.4: righe della Matrice JACK di altezza uniforme

Segnalazione dell'utente con uno screenshot della Matrice JACK: nella colonna delle sorgenti il pulsante «Stereo», messo accanto al nome (scelta della 3.0.8), toglieva larghezza al nome: «UMC404HD 192k» e «USB Composite Device» andavano a capo solo nelle righe con il pulsante, che risultavano più alte delle altre. In `matrixPortHeading` (`runtime/web/app.js`) ora le intestazioni di riga hanno il nome a tutta larghezza sulla prima riga, e sotto una fascia `matrix-port-detail` di altezza fissa (22 px) con il canale a sinistra e «Stereo»/«Separa» a destra, riservata anche quando il pulsante manca; colonna sorgenti `clamp(10.5rem, 18vw, 14rem)` (prima 8.5–13 rem). Verifica con Chrome headless separato (profilo nello scratchpad) sull'interfaccia sorgente, servita da un proxy locale che inoltrava al motore in esecuzione solo richieste GET e rifiutava i POST (nessun comando inviato): 12 righe tutte di 53 px a 1031×714 e 390×844, di 57 px a 1400×900, nomi su una sola riga, nessuna sovrapposizione; lo scorrimento orizzontale delle 16 destinazioni resta quello voluto della matrice. Versione 4.1.4 (patch automatica). Pacchetto `fx-kit-bundle_4.1.4_amd64.deb` (SHA256 `85fdeb2b…0a751`) installato sul PC, `app.js`/`app.css` installati identici al sorgente, self-test OK. Su richiesta dell'utente («reinstalla e riavvia») pacchetto reinstallato (dpkg e self-test OK) e FX-Kit riavviato tramite launcher: FX_KIT_RUNTIME_VERSION=4.1.4, JACK attivo prima e dopo, finestra aperta. Nessuna release, nessun push; ARMHF/Windows e manuali non aggiornati.

### 2026-12-22 — 4.1.3: ToneLib GFX del secondo ingresso mostrato «On» ma in bypass

Segnalazione dell'utente: con due ingressi (UMC404HD · 2 e · 3) entrambi su ToneLib GFX, il secondo sembrava spento o in bypass pur mostrando «On». Diagnosi sul grafo JACK: esisteva solo `FXKit_Carla_GFX` (ingresso 1); `U192k_in:capture_3` andava direttamente in `FXKit_Rust_Channel_3`, e in `device.json` quel canale aveva `pre_off: true` (salvato alle 22:38). Causa nel codice: `controller_slot` in `engine.rs`, quando un ingresso non aveva un proprio controller, prendeva quello di un altro ingresso con lo stesso dispositivo. Questo serve solo per le pedaliere hardware condivise, ma valeva anche per i processori a istanza multipla come ToneLib GFX: l'ingresso spento mostrava lo stato e i controlli dell'istanza del canale 1, quindi «On»; il pulsante inviava l'opposto di ciò che si vedeva (un clic su «On» lo spegneva senza cambiare la scritta) e i comandi del pannello agivano sul ToneLib del canale 1. Correzione: il prestito avviene solo per i dispositivi `effects::shared` (la stessa funzione usata in `sync_channels`). Versione 4.1.3 (patch automatica). Test Rust (63) e clippy puliti; pacchetto `fx-kit-bundle_4.1.3_amd64.deb` installato (SHA256 `ef436f14…3443`, self-test OK). Stato `pre_off` dell'utente non modificato da me; alle 22:44, prima del riavvio, l'ingresso 3 risultava già riacceso (`pre_off: false`, probabilmente da un clic dell'utente). Su consenso dell'utente FX-Kit riavviato tramite launcher (FX_KIT_RUNTIME_VERSION=4.1.3, JACK attivo prima e dopo, finestra aperta): partita la seconda istanza `FXKit_Rust_Pre_3_gfx`, collegata tra `U192k_in:capture_3` e `FXKit_Rust_Channel_3`, accanto a `FXKit_Carla_GFX` dell'ingresso 1. Suono dell'ingresso 3 non verificato dal vivo. Nessuna release, nessun push; ARMHF/Windows non ricostruiti.

### 2026-12-22 — ToneLib GFX non ripartiva: effetti PRE su Off; crash del motore dopo kill di JACK

Segnalazione dell'utente: dopo i riavvii ToneLib GFX non ripartiva. Diagnosi in sola lettura: alle 21:50:22 lo script utente `~/Scripts/pipewire-panic` ha terminato jackdbus con `kill -9` e riavviato PipeWire; alle 21:50:44 `fx-kit-engine` è andato in SEGV (salto a un indirizzo dello heap nel thread principale, probabile callback JACK su un client già liberato). Lo stato salvato era coerente (`session.carxp` di Carla con il plugin ToneLib-GFX, nessun processo Carla/Xvfb/sooperlooper orfano). Il motore riavviato alle 21:51:22 funzionava, ma in `~/.config/fx-kit/device.json` il canale 1 aveva `pre_off: true` (salvato alle 21:58:21, cambiabile solo dal pulsante On/Off o dalle Routings, non dai pedali): con gli effetti PRE spenti il motore non avvia Carla/ToneLib e l'interfaccia mostra «Bypass». Inviato via API il comando `channel-pre` (canale 0, enabled) equivalente al pulsante On: Carla `FXKit_Carla_GFX` con ToneLib GFX avviato e collegato in circa 2 s. L'utente ha confermato la causa. Nessuna modifica al codice, nessun pacchetto. Rimane aperto il crash del motore quando JACK viene ucciso: da indagare e correggere (il motore dovrebbe sopravvivere alla perdita del server e chiudere i client senza crash).

### 2026-12-22 — Cornalba aggiornato alla 4.1.2

Su richiesta esplicita dell'utente («aggiorna Cornalba») installato su `cornalba.yais.vpn` il pacchetto `fx-kit-bundle_4.1.2_amd64.deb` già pubblicato in v4.1.2 (SHA256 `ce46d004…9d2e`), sopra la versione 3.0.6. Pacchetto copiato in `/var/tmp`, checksum confermato sul remoto, `sudo -n dpkg -i` concluso senza errori; `dpkg-query` riporta 4.1.2 e `fx-kit self-test` è riuscito. VPN `openvpn@yais-cornalba.service` attiva con MainPID 3260 e `tun0` 10.200.0.6 invariati prima e dopo. Configurazioni utente in `~/.config/fx-kit` conservate. `fx-kit-server` era inattivo prima e dopo e non è stato avviato; il funzionamento audio reale su Cornalba non è stato verificato. Le opzioni per loop `looper-options-N.json` eventualmente presenti non sono più lette dalla 4.0.0.

### 2026-12-22 — Release v4.1.2 pubblicata

Su richiesta dell'utente («aggiorna tutto»), subito dopo il riavvio sulla 4.1.2: testi aggiornati in manuale (`build_manual.py`), traduzione inglese (`manual_en.json`), README e guida HTML (manopole volume di Monitor, loop e Batteria nelle Routings, volume del Monitor, rotella del mouse su tutte le manopole, Clear istantaneo); manuali 4.1.2 rigenerati e controllati con estrazione del testo. Ricostruiti: deb amd64 con i manuali nuovi (reinstallato sul PC, self-test OK; cambiano solo i documenti, motore non riavviato), ARMHF (`build_raspberry_deb.py`) e MSI Windows (payload della 4.0.0 copiato in `release-4.1.2` con motore e launcher Windows ricompilati per `x86_64-pc-windows-gnu`, interfaccia web, traduzioni, VERSION e manuali nuovi; clippy Windows pulito); versioni nei pacchetti e SHA256 verificati. Commit, tag annotato `v4.1.2` e release in somotechsrl/FX-Kit come più recente (note dalla 4.0.0: le 4.0.1–4.1.1 non sono state pubblicate): tre pacchetti, checksum e manuali it/en, nessun ZIP. La correzione del REC/PLAY Sync (4.1.2) non era ancora stata provata dall'utente al momento della pubblicazione. Windows 11 non aggiornato e MSI non copiato sulla Scrivania Windows; Cornalba non aggiornato.

### 2026-12-22 — 4.1.2: REC/PLAY Sync attende il vero giro del loop di riferimento

Segnalazione dell'utente: «ogni tanto il sync sui loop nuovi sbaglia». Causa individuata leggendo il codice (non riprodotta dal vivo): in `loop_action` il punto d'attesa di REC/PLAY Sync era `intro + multipli della lunghezza del loop più lungo in Play`, cioè presupponeva che quel loop fosse partito insieme alla batteria. Se il loop più lungo era stato registrato più tardi (per esempio 8 battute partite alla battuta 4), il nuovo REC cadeva a metà del suo giro; con la 4.0.0 REC attende sempre il giro, quindi il caso è diventato più frequente. Nuova funzione `next_round`: con un loop di riferimento usa la sua posizione reale (`loop_pos`, aggiornata ogni 20 ms da SooperLooper) per stimare il prossimo giro, arrotondata alla griglia di battute della batteria (assorbe ritardi della posizione); se il punto è già passato aggiunge un giro; senza loop in Play resta la frase della batteria. Test unitario con i casi del loop partito tardi, della posizione in ritardo e della sola batteria. Versione 4.1.2. Test Rust e clippy puliti; pacchetto amd64 installato (SHA256 e self-test OK). Su consenso dell'utente FX-Kit riavviato tramite launcher (FX_KIT_RUNTIME_VERSION=4.1.2, JACK attivo prima e dopo, finestra aperta). Non verificato dal vivo. Nessuna release, nessun push.

### 2026-12-22 — 4.1.1: Clear istantaneo

Segnalazione dell'utente: «il Clear non funziona istantaneamente». Causa: in `Looper::action` Clear passava da `begin_fade` con il tempo «Fade» del Master (`stop_fade_seconds`, 2 s predefiniti) prima di cancellare il loop. Ora Clear usa sempre una sfumatura nulla (silenzio, pausa e cancellazione al primo ciclo del motore) e, se è in corso una sfumatura di Stop, la completa subito trasformandola in Clear invece di accodarsi; lo Stop con fade resta invariato. Manuali e guida non parlavano di sfumatura per Clear: nessuna modifica ai testi. Versione 4.1.1 (patch). Test Rust e clippy puliti; pacchetto amd64 installato (SHA256 e self-test OK). Su consenso dell'utente FX-Kit riavviato tramite launcher (FX_KIT_RUNTIME_VERSION=4.1.1, JACK attivo prima e dopo, finestra aperta). Non verificato dal vivo. Nessuna release, nessun push.

### 2026-12-22 — 4.1.0: volume di Batteria e Monitor nelle Routings, rotella del mouse sulle manopole

Su richiesta dell'utente («aggiungi batteria e monitor, così è tutto uguale»; «agire sulle manopole anche con la rotella mouse»): nelle Routings anche il box Batteria ha la manopola volume (funzione condivisa `drumVolumeKnob`, la stessa del pannello batteria, da −40 a +6 dB, indicatore con `drums.output_db`) e il box Monitor ne ha una nuova. Il Monitor diretto non aveva un volume: nel motore nuovo stadio `GainStage` `FXKit_Rust_Monitor` tra le uscite degli ingressi e il mix (trasparente per lo schema e nascosto dalla matrice come gli altri client `FXKit_Rust_`), preferenza `monitor_db` (da −60, silenzio, a +6 dB; predefinita 0), comando API `monitor-volume`, campo `monitor_db` nelle Routings e picco `monitor` in `output_levels`; nuova funzione `level_gain`. Rotella del mouse nel componente condiviso `rotaryKnob`: agisce sulla manopola sotto il puntatore senza bisogno del focus (prima serviva), passo circa 1/120 della scala (0,5 dB per i volumi), Shift per il passo fine (gestito anche come scorrimento orizzontale), invio finale dopo 250 ms. Segnalazione «i loop nel main ancora non rispondono»: la finestra aperta dalle 20:18 non aveva ricaricato l'interfaccia 4.0.1; controllo con Chrome headless (sola lettura) sulla 4.1.0 installata: manopole volume dei sei loop abilitate. Versione 4.1.0 (minor automatica per il nuovo comando). Test Rust e clippy puliti; pacchetto amd64 installato (SHA256 e self-test OK). Su consenso dell'utente FX-Kit riavviato tramite launcher (FX_KIT_RUNTIME_VERSION=4.1.0, JACK attivo prima e dopo): stadio `FXKit_Rust_Monitor` collegato tra `FXKit_Rust_Channel_1` e `FXKit_Rust_Output`; con Chrome headless (sola lettura, nessun comando inviato) le Routings mostrano le manopole di Monitor, Loop 1–6 e Batteria abilitate allo stesso modo delle altre. Nessuna release, nessun push.

### 2026-12-22 — 4.0.1: volume dei loop sbloccato e presente nelle Routings

Segnalazione dell'utente: la manopola volume dei loop nella finestra principale era bloccata e il controllo doveva esserci anche nelle Routings. Causa del blocco: `app.js` disabilitava la manopola se lo stato del loop non conteneva il campo `wet`, che lo stato del motore Rust (`LoopState`) non ha mai inviato; quindi era sempre disabilitata. Ora è abilitata quando il loop è pronto e `volume_db` è noto. Nuova funzione condivisa `loopVolumeKnob`, usata dal pannello del loop e dai box `source-N` dei loop nella finestra Routings (manopola a destra del box come uscite, PRE e POST FX, indicatore di livello con `output_db` del loop); stesso comando `loop-volume`, intervallo da −∞ a 0 dB. La Batteria nelle Routings resta senza manopola. Versione 4.0.1 (patch automatica). Test Rust puliti, sintassi JS verificata; pacchetto `fx-kit-bundle_4.0.1_amd64.deb` installato sul PC (SHA256 e self-test OK, `app.js` installato identico al sorgente). Motore non riavviato: l'interfaccia è servita dal disco, basta riaprire la finestra; non verificato a schermo da me. Nessuna release, nessun push; ARMHF/Windows e manuali non aggiornati.

### 2026-12-22 — Release v4.0.0 pubblicata

Su richiesta dell'utente («funziona, aggiorna tutto»), dopo la sua prova positiva di REC su loop vuoto con gli altri loop in riproduzione: paragrafo sulla registrazione multitraccia sincronizzata riscritto in manuale (`build_manual.py`), traduzione inglese (`manual_en.json`) e README (rimossa l'opzione Loop Restart, REC attende sempre il giro con batteria in riproduzione), frase aggiunta nella guida HTML; manuali 4.0.0 rigenerati (reportlab in venv nello scratchpad) e controllati con estrazione del testo. Ricostruiti: deb amd64 con i manuali nuovi (reinstallato sul PC, self-test OK; cambiano solo i documenti, motore non riavviato), ARMHF (`build_raspberry_deb.py`) e MSI Windows (payload della 3.0.10 copiato in `release-4.0.0` con motore e launcher Windows ricompilati per `x86_64-pc-windows-gnu` con `windows-launcher`, `app.js`, traduzioni, VERSION e manuali nuovi; clippy Windows pulito); versioni nei pacchetti e SHA256 verificati. Commit, tag annotato `v4.0.0` e release in somotechsrl/FX-Kit come più recente: tre pacchetti, checksum e manuali it/en, nessun ZIP. Windows 11 non aggiornato (serve richiesta esplicita) e MSI non copiato sulla Scrivania Windows; Cornalba non aggiornato (serve «aggiorna Cornalba»).

### 2026-12-22 — 4.0.0: REC su loop vuoto attende sempre il giro, rimossa «Attesa prossimo giro»

Segnalazione dell'utente: REC su un loop vuoto mentre altri loop suonano non deve «resettare» ma attendere la ripartenza degli altri. Causa: l'impostazione per loop «Attesa prossimo giro» (`wait_loop`, file `state/looper-options-N.json`) era disattivata sui loop 1 e 2; in quel caso REC Sync riavviava la batteria e, con `start_drums`, metteva in pausa e riallineava tutti i loop. L'impostazione non era più modificabile dall'interfaccia: il suo comando Chocolate «Loop Restart On/Off» (A lungo) era stato sostituito da Clear nel commit f25cd0c. Su scelta dell'utente («togli l'impostazione, REC aspetta sempre il giro, a meno che non sia ovviamente fermo») l'impostazione è stata eliminata: stato `wait_loop`, comando API `loop-record-mode` (`LoopRecordMode`), azione Chocolate `loop-record-toggle`, notifiche e traduzioni, riferimenti in `app.js` e nello smoke test. In `loop_action` REC Sync su loop vuoto avvia la batteria (con intro) solo se è ferma; con la batteria in riproduzione attende sempre il prossimo giro del loop più lungo in riproduzione o, senza loop, della frase di batteria. Con la batteria in pausa resta l'avviso «Avvia la batteria prima del REC Sync». Caso non coperto: batteria ferma con altri loop in riproduzione, dove REC riavvia ancora la batteria e riallinea i loop (manca un riferimento di tempo comune senza batteria). I file `looper-options-N.json` dell'utente restano sul disco, non più letti. Il versionamento automatico ha assegnato 4.0.0 (major) per la rimozione del comando API. Test Rust e clippy puliti; smoke test audio non eseguito. Una build intermedia 3.0.11 (solo prima correzione) è stata costruita e poi eliminata da `dist/` senza essere installata. Pacchetto `fx-kit-bundle_4.0.0_amd64.deb` installato sul PC, SHA256 e self-test OK; FX-Kit riavviato poi tramite launcher su consenso dell'utente (FX_KIT_RUNTIME_VERSION=4.0.0, JACK attivo prima e dopo, finestra aperta). Non verificato dal vivo. Nessuna release, nessun push; ARMHF/Windows non ricostruiti; manuali non aggiornati; Cornalba non aggiornato.

### 2026-12-22 — Release v3.0.10 pubblicata

Su richiesta dell'utente («funziona, aggiorna tutto»), dopo la sua prova positiva della riaccensione del motore con JACK fermo (che conferma il percorso non verificato da me nella voce precedente): testo di manuali it/en e guida HTML aggiornato (riavvio automatico di JACK con la configurazione standard di QjackCtl e avanzamento nella barra di stato), manuali 3.0.10 rigenerati (reportlab in un venv temporaneo nello scratchpad). Ricostruiti: deb amd64 con i manuali nuovi (reinstallato sul PC, SHA256 e self-test OK; cambiano solo i documenti, motore non riavviato), ARMHF (`build_raspberry_deb.py`) e MSI Windows (payload della 3.0.9 con motore e launcher Windows ricompilati per `x86_64-pc-windows-gnu`, `app.js`, traduzioni, VERSION e manuali nuovi; clippy Windows pulito), SHA256 verificati. Commit, tag annotato `v3.0.10` e release in somotechsrl/FX-Kit come più recente: tre pacchetti, checksum e manuali it/en, nessun ZIP. Windows 11 non aggiornato (serve richiesta esplicita, VM non avviata) e MSI non copiato sulla Scrivania Windows; Cornalba non aggiornato (serve «aggiorna Cornalba»).

### 2026-12-22 — 3.0.10: riaccensione del motore con JACK fermo

L'utente non riusciva a riaccendere il motore dopo averlo spento: la finestra mostrava `client error, status is ClientStatus(FAILURE | SERVER_FAILED)`. Causa: dopo lo spegnimento del motore (16:13:50) il server JACK era stato fermato da QjackCtl (16:13:59, e di nuovo alle 16:14:40 dopo un riavvio); jackdbus restava attivo ma con il server fermo e il motore si collega con `NO_START_SERVER`, quindi falliva. Su richiesta dell'utente («riavvialo tu in automatico», «usa le config standard, ad es. da QjackCtl») il motore ora, se JACK è fermo all'accensione, lo avvia tramite jackdbus `StartServer` con la configurazione salvata (quella che QjackCtl in modalità D-Bus sincronizza: driver dummy, 48 kHz, 256 frame, come da preset QjackCtl); se QjackCtl è aperto esegue anche i suoi script post-avvio. Funzione unica `runtime::start_shared_jack`, usata anche dal launcher (`bin/fx-kit`, nuovo sottocomando `fx-kit-engine jack-start`) al posto della chiamata gdbus duplicata. Su segnalazione «il pulsante non risponde, poi succede qualcosa»: l'avvio di JACK avviene in un thread (la richiesta non blocca più motore e interfaccia), il pulsante passa subito a «Motore · Avvio…» e la barra di stato condivisa mostra «Avvio del motore…», «JACK è fermo: avvio di JACK in corso…», «JACK avviato: avvio del motore…» o l'errore (nessun popup, per la regola dei messaggi solo nella barra di stato); traduzioni it/en aggiunte. Scartata una prima variante che lanciava QjackCtl `--start` in un'unità propria. Test Rust e clippy puliti; deb amd64 3.0.10 installato sul PC (SHA256 verificato, self-test OK), FX-Kit riavviato tramite launcher, motore attivo su JACK. NON verificato dal vivo il percorso con JACK fermo, per non fermare il JACK in uso dall'utente: da confermare alla prossima prova. Nota: alle 16:21:07 JACK è stato di nuovo fermato da QjackCtl (aperto dal desktop alle 16:18), non da FX-Kit. Non pubblicata, nessun push; ARMHF/Windows non ricostruiti; Cornalba non aggiornato.

### 2026-12-21 — Release v3.0.9 pubblicata

Su richiesta dell'utente («pare funzionare, aggiorna tutto»), dopo la sua prova positiva della matrice: testo di manuali e guida aggiornato (collegamento anche delle schede non ancora aperte), manuali 3.0.9 rigenerati; ricostruiti deb amd64 (reinstallato sul PC, self-test OK; cambiano solo i manuali, motore non riavviato), ARMHF e MSI Windows (payload della 3.0.6 con motore, launcher, interfaccia web, VERSION e manuali nuovi), SHA256 verificati. Schermate del README rifatte con le intestazioni allineate. Release `v3.0.9` in somotechsrl/FX-Kit come più recente: tre pacchetti, checksum e manuali it/en. Windows 11 non aggiornato (serve richiesta esplicita, VM non avviata) e MSI non copiato sulla Scrivania Windows; Cornalba non aggiornato (serve «aggiorna Cornalba»).

### 2026-12-21 — 3.0.9: Matrice JACK, caselle che non si spuntavano e intestazioni allineate

L'utente non riusciva a spuntare alcune caselle della Matrice JACK (prime colonne, LG FULL HD 1). Causa: dalla 3.0.5 la matrice elenca anche le schede con il ponte zita chiuso (segnaposto di `listed_ports`), ma `Matrix::change` cercava le porte solo nel grafo JACK reale e rifiutava il collegamento («Destinazione JACK non disponibile»); valeva per tutte le schede non usate da un ingresso o dall'uscita scelta (Pocket, Zoom, TSMEGA, USB Composite, UMC out, LG FULL HD 1). Correzione in `matrix.rs`/`engine.rs`: un collegamento scelto nella matrice resta «in attesa» (mostrato già spuntato), il motore apre il ponte delle schede coinvolte (`Matrix::clients` aggiunto agli ingressi e uscite richiesti ai ponti) e `Matrix::tick` (ogni 0,5 s) lo completa appena le porte esistono; vale come fatto solo quando JACK lo mostra (il primo tentativo su un ponte appena aperto falliva in silenzio), al massimo 20 s poi errore nella barra di stato; il ponte resta aperto finché il collegamento esiste; se un ponte si riavvia il collegamento viene rifatto; se l'utente lo toglie con un altro programma viene dimenticato. Rimuovendo la spunta il collegamento si toglie. Le scelte non sono salvate tra un avvio e l'altro del motore (come prima). Verificato via API con prove brevi: Zoom (ponte chiuso) → ingresso PipeWire e coppia Zoom → LG FULL HD 1 collegate in circa 2 s, stabili, poi rimosse. Una mia prima prova aveva dato esito falso per un errore nello script di verifica. Su segnalazione «intestazioni scritte a mano libera»: intestazioni delle colonne con fasce fisse allineate in alto (nome su tre righe allineato in basso, canale, spazio del pulsante Stereo/Separa anche se assente), colonne minime 7 rem. Test Rust e clippy puliti; 3.0.9 installata, FX-Kit riavviato due volte tramite launcher (JACK attivo). Non pubblicata, nessun push; Windows/ARMHF non ricostruiti.

### 2026-12-21 — README: tre schermate affiancate

Su richiesta dell'utente le tre schermate della pagina principale GitHub (finestra principale, Routings, Matrice JACK) sono ora affiancate in una tabella HTML a tre colonne, ciascuna collegata all'immagine a grandezza piena. Verificato con l'API markdown di GitHub che tabella e larghezze non vengono rimosse. Nessun pacchetto o release modificati.

### 2026-12-21 — 3.0.8: schermate nel README, release v3.0.8 pubblicata

Su richiesta dell'utente («manda a github la nuova versione e metti le tre schermate main, routings, grid nella pagina principale»). Rifacendo le schermate sono emersi due difetti della 3.0.7, corretti nella 3.0.8: lo schema Routings riservava circa 70 px vuoti in fondo (l'altezza del layout in `routing.rs` era fissa a contenuto+101; ora finisce sotto la box o la corsia di bypass più bassa, +14 px), quindi la finestra non si compattava davvero alle box; nella Matrice JACK con tutti i canali separati le intestazioni andavano a capo a metà parola («PipeWir/e») e i pulsanti Stereo allungavano solo alcune righe (colonne minime 5,8 rem, `overflow-wrap: break-word`, pulsante accanto al nome nelle righe). Schermate catturate dall'istanza in esecuzione con Chrome headless separato (profilo nello scratchpad, solo lettura, nessun comando inviato al motore) e salvate in `docs/images/main.jpg`, `routings.jpg`, `grid.jpg`; il README le mostra al posto della vecchia panoramica 1.0.87. Testo di manuali e guida aggiornato sulla matrice (Stereo/Separa); manuali 3.0.8 rigenerati (reportlab in venv nello scratchpad). Le immagini dei manuali (`docs/guida/immagini`, `images-en`) NON sono state rifatte. Pacchetti 3.0.8: amd64 (installato sul PC, self-test OK, FX-Kit riavviato tramite launcher con JACK attivo prima e dopo), ARMHF e MSI Windows (payload della 3.0.6 con motore, launcher, interfaccia web, VERSION e manuali nuovi); SHA256 verificati. Test Rust e clippy puliti. La 3.0.7 non è mai stata pubblicata. Release `v3.0.8` pubblicata in somotechsrl/FX-Kit come più recente: tre pacchetti, checksum e manuali it/en; allegati riscaricati, SHA256 e manuali verificati. Commit 1c6a0e5 e tag inviati a origin. Windows 11 e Cornalba non aggiornati; MSI non copiato sulla Scrivania Windows (VM non accesa).

### 2026-12-21 — 3.0.7: Routings adattata in altezza, matrice JACK a canali separati

Su richiesta dell'utente: (1) all'apertura la finestra Routings si compatta in verticale all'altezza dello schema (tutte le box, alla larghezza della finestra, senza spazio vuoto sotto): `fitWindowHeight` in `app.js` calcola la differenza; nel browser ridimensiona il popup da sé, nella finestra desktop la legge il launcher nativo (`fit_height` generalizzato in `rust/native/src/main.rs`, ora anche in riduzione, minimo 200 px, massimo l'altezza del monitor), una sola volta all'apertura. (2) Nella Matrice JACK tutti i canali sono separati per impostazione predefinita, stereo compresi; ogni coppia stereo ha nell'intestazione il pulsante «Stereo» per unirla e «Separa» per dividerla di nuovo, come le coppie d'ingresso delle Routings. La scelta è conservata nel browser (localStorage `fx-kit-matrix-joined`), non nelle impostazioni del motore. Versione assegnata come patch dal versionamento automatico. Pacchetto `fx-kit-bundle_3.0.7_amd64.deb` costruito e installato sul PC, self-test OK, FX-Kit riavviato tramite launcher (FX_KIT_RUNTIME_VERSION=3.0.7). JACK risultava fermo prima e dopo. Non verificato a schermo da me: adattamento dell'altezza e pulsanti Stereo/Separa da provare dall'utente. Cornalba e Windows non aggiornati, nessuna release.

### 2026-12-20 — Cornalba aggiornato alla 3.0.6

Su richiesta esplicita dell'utente («aggiorna Cornalba») installato su `cornalba.yais.vpn` il pacchetto `fx-kit-bundle_3.0.6_amd64.deb` già verificato in `dist/` (SHA256 `bbf74ee3…2e1`), sopra la versione 1.0.87. Pacchetto copiato in `/var/tmp`, checksum confermato sul remoto, `sudo -n dpkg -i` concluso senza errori; `dpkg-query` riporta 3.0.6 e `fx-kit self-test` è riuscito. VPN `openvpn@yais-cornalba.service` attiva con MainPID 3260 e `tun0` 10.200.0.6 invariati prima e dopo. Configurazioni utente in `~/.config/fx-kit` conservate. Il servizio `fx-kit-server` risultava inattivo dopo l'installazione e non è stato avviato; il funzionamento audio reale su Cornalba non è stato verificato. Windows 11 resta alla 3.0.5 (VM spenta).

### 2026-12-20 — Release v3.0.6 pubblicata su GitHub

Su richiesta dell'utente («aggiorna packages su github», poi «aggiorna tutto») pubblicata la release `v3.0.6` in `somotechsrl/FX-Kit`, contrassegnata come più recente. Allegati: `fx-kit-bundle_3.0.6_amd64.deb`, `fx-kit-bundle_3.0.6_armhf.deb`, `fx-kit-bundle_3.0.6_windows11-x64.msi`, i rispettivi `.sha256`, `manuale-fx-kit-3.0.6.pdf` e `fx-kit-manual-3.0.6-en.pdf`; nessun archivio ZIP aggiunto. Note di rilascio in italiano con le novità dalla 2.0.1. Manuali rigenerati (righe Zoom/Pocket con «Salva patch»; reportlab in un venv temporaneo nello scratchpad, perché non è installato nel sistema) e pacchetti 3.0.6 ricostruiti con i manuali nuovi (stesso numero di versione, codice invariato); deb amd64 reinstallato sul PC, self-test OK. Commit `8eddc99` e tag annotato `v3.0.6` inviati a origin. Verifica: tutti gli allegati riscaricati, SHA256 corretti, manuali identici a `docs/`. Windows 11 NON aggiornato alla 3.0.6: la VM risultava spenta e non è stata accesa (resta alla 3.0.5). Cornalba non aggiornato (serve richiesta esplicita).

### 2026-12-19 — 3.0.6: JACK Windows alla frequenza della scheda predefinita

Dopo l'aggiornamento a 3.0.5, FX-Kit su Windows 11 si fermava con «Avvio JACK non riuscito … exit code 127». Il log JACK della VM mostrava `Pa_OpenStream error = Invalid device`: l'utente aveva passato la Zoom G5n alla VM, che era diventata scheda predefinita di Windows (ingresso e uscita), e la Zoom funziona solo a 44,1 kHz mentre il motore avviava JACK sempre a 48 kHz. Correzione in `runtime.rs`: `portaudio_defaults` legge anche la «Default sample rate» dell'uscita predefinita e JACK parte a quella frequenza (48 kHz se manca); test aggiornato, clippy Windows pulito. Costruiti MSI 3.0.6 (SHA256 verificato) e deb amd64 3.0.6 (installato sul PC, self-test OK, motore Linux non riavviato). MSI 3.0.6 NON installato su Windows: nel frattempo l'utente aveva spostato la UMC alla VM e FX-Kit Windows funzionava; l'utente riferisce che su Windows l'audio è comunque scadente («come previsto»). Sul PC Linux l'audio di FX-Kit era stato fermato dall'utente alle 20:33 per spostare le schede: non riavviato da me.

### 2026-12-19 — Windows 11 aggiornato alla 3.0.5

Su richiesta esplicita dell'utente («aggiorna windows 11») costruito l'MSI 3.0.5 (motore incrociato `x86_64-pc-windows-gnu`, stage con gli stessi asset audio/Carla della 2.0.4, `dist/fx-kit-bundle_3.0.5_windows11-x64.msi`, SHA256 9af814ef…c263 verificato). Trasferito sulla VM `windows11` tramite server HTTP temporaneo legato solo a 172.29.240.1 (chiuso subito dopo), SHA256 verificato nella VM, processi FX-Kit chiusi prima di installare, `msiexec /qn` riuscito (stato di errore 0, VERSION 3.0.5). MSI sulla Scrivania di localuser sostituito (hash identico, ora c'è solo il 3.0.5) e FX-Kit riavviato nella sessione dell'utente: launcher, motore e jackd attivi. Le funzioni nuove della 3.0.x non sono state provate su Windows (Salva patch, pedale A); le correzioni dei ponti zita della 3.0.3–3.0.5 riguardano solo Linux. Nessuna release pubblicata, nessun push, Cornalba non aggiornato.

### 2026-12-19 — 3.0.5: Routings stabile, schede ALSA sempre elencate

Richiesta dell'utente: la schermata Routings deve restare stabile e cambiare solo per collegamenti/scollegamenti fisici; disattivando un ingresso la scheda spariva e poi riappariva. Causa: in `bridges.rs` una scheda veniva saltata del tutto (non elencata) finché non era «libera» da 5 secondi (FREE_DELAY) e i segnaposto escludevano le schede con un ponte registrato ma porte JACK non ancora presenti. Ora ogni scheda presente in /proc/asound viene sempre elencata in entrambe le direzioni; il ritardo FREE_DELAY e le richieste decidono solo se aprire il ponte. I segnaposto coprono tutte le schede rilevate e le porte JACK reali, quando ci sono, prendono il loro posto (`listed_ports` usa or_insert). Installata 3.0.5 in locale, self-test OK, motore riavviato. Verifica visiva della schermata Routings (disattivando/riattivando un ingresso) lasciata all'utente: l'API di stato richiede il token e non l'ho usato.

### 2026-12-19 — 3.0.3–3.0.4: ponti d'ingresso che si accendevano e spegnevano (flip flop)

L'utente ha segnalato un «flip flop» continuo dopo l'installazione della 3.0.2. Verificato: i ponti zita-a2j di Series (Zoom G5n) e U192k (UMC) si chiudevano e riaprivano circa ogni 7 secondi, con i collegamenti JACK dei canali che apparivano e sparivano. Causa (introdotta con la 2.0.5 e i filtri sugli ingressi presenti della 2.0.7/2.0.13): i ponti d'ingresso da aprire venivano calcolati dagli ingressi dei canali filtrati per porte presenti, ma un ponte chiuso non ha porte, quindi non veniva più richiesto: circolo vizioso. Correzione in `routing::input_clients`: l'elenco dei ponti d'ingresso viene dalle impostazioni (ingressi dei soli canali attivi), indipendentemente dalle porte presenti. La 3.0.3 apriva anche i ponti degli ingressi spenti (Master, Device); la 3.0.4 limita ai canali attivi. Installata 3.0.4 in locale, self-test OK; aperti solo Series_in e U192k_in, PID e collegamenti JACK invariati per 20 secondi, a2jmidid attivo. Prima del rilevamento avevo erroneamente attribuito il flip flop alla sola prova Zoom precedente.

### 2026-12-19 — 3.0.2: pulsante «Salva patch» per Zoom e Pocket Master

Su richiesta dell'utente aggiunto nel pannello Ingresso il pulsante «Salva patch», visibile solo per le pedaliere che sanno memorizzare la patch (profili `zoom-g-series` e `pocket-master`, parametro `patch_save` nel catalogo dispositivi). Comando motore `patch-save` in `effects/hardware.rs`. Zoom G5n: il comando 0x32 provato in precedenza NON salva; il salvataggio funziona scrivendo in memoria con 0x45 (stessa intestazione banco/indice della lettura 0x46) il contenuto dell'edit buffer letto con 0x64 0x13, poi rilettura 0x46 di conferma. Collaudo reversibile sulla patch banco 0 n. 1 «FDR TWNR»: modifica salvata in memoria e poi ripristinata identica byte per byte (copie in `~/.local/share/fx-kit/backups/zoom-store-probe-*`). Durante la prova FX-Kit è stato fermato alcuni minuti e l'effetto della patch è stato acceso/spento: l'utente non era stato avvisato prima, errore mio. Pocket Master: comando 0x4a, consentito solo sulle patch user P01–P50; le patch di fabbrica sono rifiutate con messaggio nella barra di stato. Pacchetto 3.0.2 installato in locale, self-test OK, motore riavviato con a2jmidid attivo. Verificato poi dall'utente sulla Zoom (3.0.5): il salvataggio funziona; verificato dall'utente anche sul Pocket Master; manuali PDF da rigenerare alla prossima pubblicazione. Cornalba e Windows non aggiornati.

### 2026-12-19 — 3.0.1: pedale A del contesto Ingresso invertito

Su richiesta dell'utente nel contesto Ingresso A breve = ingresso successivo e A lungo = patch successiva (prima il contrario), entrambi a rotazione. Aggiornati kit.json, elenco dei tasti ammessi (`patch_next`), README, testo del manuale it/en e traduzioni. Test e clippy puliti; 3.0.1 installata e riavviata, legami verificati nella configurazione in uso. Da provare al pedale.
### 2026-12-19 — 2.0.17 e 3.0.0: pedale A nel contesto Ingresso, un solo ingresso attivo, tolto il Mute

2.0.17, su richiesta dell'utente: nel contesto Ingresso del Chocolate A breve = patch successiva, A lungo = ingresso successivo, entrambi a rotazione. Il calcolo della patch successiva/precedente è ora una sola funzione condivisa (`effects::step_patch`, a rotazione) usata da Zoom/Pocket, Guitarix e ToneLib GFX, al posto di quattro copie che si fermavano agli estremi; «ingresso successivo» considera solo gli ingressi in funzione (scheda presente). 3.0.0 (versione principale assegnata dal versionamento automatico perché il comando Mute è stato tolto), su richiesta («gli ingressi non selezionati sono muti, leva il comando mute, solo uno è attivo per volta»): suona solo l'ingresso selezionato (`channel_gain` con selezione), tolti il pulsante M nel pannello Ingresso e nelle Routings, il comando `ChannelMute`, l'azione `editor:channel-mute`, il campo salvato `muted` e i relativi stili. Aggiornati README, testo del manuale it/en (PDF da rigenerare alla prossima pubblicazione) e traduzioni. Test del workspace e clippy puliti; 3.0.0 installata e riavviata. Non verificato all'ascolto dall'utente.
### 2026-12-19 — Pocket Master: patch user riportate a quelle di fabbrica

Su richiesta esplicita dell'utente le 50 patch user del Pocket Master (P01–P50) sono state sostituite con le corrispondenti di fabbrica (F01–F50). Prima: copia completa dei 100 preset (dump 0x41 per patch ed elenco nomi) in `~/.local/share/fx-kit/backups/pocket-master-20261219T191116`. Strumento temporaneo in Rust con le funzioni Pocket di FX-Kit (selezione 0x43, dump 0x41, salvataggio 0x4a), poi rimosso; prova su P01 verificata identica a F01 prima di procedere. Durante l'operazione FX-Kit è stato fermato e a2jmidid avviato a mano (senza a2jmidid il Pocket non risponde: «No such device»), poi chiuso; due timeout passeggeri del Pocket ripresi senza conseguenze. Verifica finale: 50/50 patch user identiche alle fabbrica per nome e contenuto. FX-Kit riavviato (2.0.16, a2jmidid figlio del motore). La copia non ha ancora uno strumento di ripristino: i dump sono leggibili e riscrivibili con i comandi Pocket esistenti. FX-Kit non espone salvataggi delle patch per Zoom e Pocket (solo modifiche dal vivo): domanda dell'utente in corso.
### 2026-12-19 — 2.0.16: nomi delle schede solo dinamici

Su richiesta dell'utente («i nomi devono essere generati dinamicamente, non voglio cose statiche») eliminata la tabella fissa `runtime/audio_device_labels.json` (dava tra l'altro «UMC202HD» alla UMC404HD). I nomi vengono da ALSA (`routing_labels::card_names`, condivisa con i ponti); il client `system` prende il nome della scheda ALSA su cui gira JACK, letto da `~/.config/jack/conf.xml` e /proc/asound, altrimenti «JACK» (driver dummy). Restano i nomi personalizzati scelti dall'utente. Corretto un mio errore della 2.0.6: `bridge_watch` era stato inserito tra `#[cfg(unix)]` e `bridges`, lasciando `bridges` senza la limitazione a Linux (la build Windows ora passa `cargo check`). Test, clippy puliti; 2.0.16 installata e riavviata. Pocket Master muto: misurato rumore a −72 dB su `Master_in`, poi segnale a −26 dB con l'uscita USB del Pocket aperta, ma l'utente ha indicato che la causa era la catena di effetti del Pocket: la modifica che apriva anche l'uscita delle schede in ingresso è stata scritta e annullata prima della build, perché non dimostrata.
### 2026-12-19 — Pulizia delle impostazioni: tolti i nomi di schede non più esistenti

Su richiesta dell'utente («Pulisci tutto!»), a motore fermo e con copia del file nello scratchpad della sessione, tolti da `~/.config/fx-kit/device.json` i riferimenti a client JACK che non corrispondono più a nessuna scheda (vecchi nomi dello script QjackCtl e del vecchio `FXKit_Device_in`): ingressi 5 (`A100_in`) e 7 (`FXKit_Device_in_TSMEGA`) svuotati; coppie `PocketMaster_in` e `A100_in`; uscita selezionata `hdmi_spkr`; inversione L↔R `hdmi_head`; volumi `A80_out`, `hdmi_head`, `hdmi_spkr`. Conservati i nomi canonici, compresi TSMEGA e Webcam (schede ora scollegate). Verificato dopo il riavvio della 2.0.15: nessun nome vecchio rimasto nel file, a2jmidid attivo.
### 2026-12-19 — 2.0.13–2.0.15: Zoom e Pocket su qualsiasi ingresso, MIDI di nuovo tramite a2jmidid, Ingresso 13 rimosso

Dopo la 2.0.12 l'utente non poteva controllare il Pocket Master né lo Zoom dal pannello Ingresso: ammissione mia, le regressioni venivano dalle modifiche del giorno (ingressi nascosti che tenevano il dispositivo, cambio di nome del ponte del Pocket, pannello rimasto sull'Ingresso 13 col vecchio `FXKit_Device_in`). 2.0.13: se l'ingresso selezionato non è più in funzione, la selezione passa al primo ingresso in funzione. 2.0.14: su richiesta («devo poter usare i MIDI di Zoom e Pocket Master indipendentemente dalla fonte audio scelta, nel pannello ingresso») le pedaliere esterne controllate via MIDI (`effects::shared`: dispositivo esterno, non multi-istanza) si possono scegliere su qualsiasi ingresso e più ingressi le condividono: un solo controllo per pedaliera, tenuto dal primo ingresso in funzione che la sceglie, gli altri lo usano tramite `controller_slot`; niente più «in uso su…» (campo `shared` nel catalogo, app.js). 2.0.15: su indicazione ripetuta dell'utente il MIDI torna come prima, appoggiato ad a2jmidid (avviato da FX-Kit dalla 2.0.9): tolta la connessione in scrittura aggiunta nella 2.0.8. Test del workspace e clippy puliti; 2.0.15 installata (self-test OK, a2jmidid figlio del motore). Su richiesta dell'utente svuotato l'Ingresso 13 (vecchio `FXKit_Device_in`, Zoom) e tolta la sua coppia da `input_groups` in `~/.config/fx-kit/device.json`, a motore fermo; copia del file prima della modifica nello scratchpad della sessione. Resta un ingresso spento col vecchio `FXKit_Device_in_TSMEGA`. Al momento l'ingresso del Pocket Master (`Master_in`) risultava spento: l'utente deve riaccenderlo nelle Routings; controllo MIDI di Zoom e Pocket dal pannello non ancora confermato dall'utente.
### 2026-12-19 — 2.0.11–2.0.12: nomi canonici dei ponti, ingressi senza scheda senza dispositivo, vecchio Python eliminato

L'utente non vedeva l'ingresso audio del Pocket Master: scelto come dispositivo, la sua scheda veniva aperta col nome speciale `FXKit_Device_in` (mostrato come «FXKit Device») invece di `Master_in`. La 2.0.11 aveva provato a rietichettarlo; su indicazione dell'utente («solo i nomi canonici già definiti») la 2.0.12 apre ogni scheda sempre come `<scheda>_in`/`<scheda>_out` (`canonical_client`), eliminando `FXKit_Device_in` anche dalle sorgenti di routing. Dopo la 2.0.7 gli ingressi senza scheda, pur nascosti, continuavano a tenersi il dispositivo (lo Zoom sull'Ingresso 6 del TSMEGA scollegato, il Pocket su un ingresso `Master_in` allora assente), e la scelta di Zoom/Pocket ricadeva in Bypass: ora un ingresso è in funzione solo se acceso e con la scheda presente (`channels::running`, `present_inputs`), il motore avvia/ferma gli ingressi quando una scheda compare o scompare e i controlli di unicità del dispositivo considerano solo gli ingressi in funzione. Su richiesta dell'utente («elimina il vecchio Python, non lo usiamo più») eliminati i 15 moduli `runtime/*.py` (nessun pacchetto li conteneva) e i test che li usavano (test_rust_conformance, test_zoom_control, test_native_libraries, test etichette architettura); `jack_graph`, `alsa_midi`, `native_libraries` spostati in `tests/` come strumenti del test audio privato (PYTHONPATH del validatore aggiornato, test audio non rieseguito). Verificato: test Rust 27 e unittest restanti OK, clippy pulito, 2.0.12 installata, ponte `Master_in`, a2jmidid avviato da FX-Kit, un solo controllo MIDI (Pocket), Zoom libero. Durante la diagnosi ToneLib Zoom è stato aperto per verificare il nome del client ALSA («ToneLib Zoom»): FX-Kit si è fatto da parte correttamente. Nulla pubblicato.
### 2026-12-19 — 2.0.10: elenco patch Zoom di nuovo completo

L'utente ha segnalato che con lo Zoom l'elenco patch mostrava solo il nome della patch scelta. Nel passaggio da Python a Rust si era persa la lettura dei nomi (comando Zoom 0x46, patch dalla memoria). Ripristinata in `Hardware::zoom_names`: mentre il controllo è inattivo legge 12 patch non ancora note per giro (`page_size`, come la vecchia versione), così i comandi dell'utente non attendono più di un secondo. Provata sullo Zoom G5n: nomi corretti (NoFx, FDR TWNR, Acoustic, Blues…), circa 70 ms per patch. Pacchetto 2.0.10 installato, self-test OK, FX-Kit riavviato (FX_KIT_RUNTIME_VERSION=2.0.10), a2jmidid avviato da FX-Kit. In attesa della scelta dell'utente se leggere tutti i nomi subito al collegamento (circa 7 s di attesa iniziale).
### 2026-12-19 — 2.0.7–2.0.9: ingressi senza scheda nascosti, MIDI Zoom/Pocket senza a2jmidid, a2jmidid avviato da FX-Kit

2.0.7: un ingresso la cui scheda manca (Ingresso 6 col TSMEGA scollegato, segnalato dall'utente come «cadavere» nelle Routings) resta salvato ma non compare in Ingresso né nelle Routings, e torna da solo con la scheda; rimosso il «risveglio» del TSMEGA della 2.0.5, rivelatosi inutile. 2.0.8: scegliendo Zoom o Pocket Master come dispositivo compariva per un attimo un errore ALSA: `snd_seq_event_output_direct` → «No such device (19)», perché la porta MIDI del kernel apre l'uscita verso la scheda USB solo se qualcuno è collegato in scrittura. Prima lo era a2jmidid, chiusosi quando JACK è stato riavviato da fuori QjackCtl per rimettere il dummy (lo script `Drivers` dell'utente lo avvia solo all'avvio di JACK da QjackCtl). `Midi::subscribe` ora collega anche in scrittura; con un programma di prova (poi rimosso) Zoom e Pocket Master passano da «No such device» a connessione riuscita. a2jmidid rilanciato a mano: ToneLib Zoom ha visto subito lo Zoom. 2.0.9: su richiesta dell'utente (QjackCtl non avrà più gli script di avvio/arresto) FX-Kit avvia `a2jmidid -e -u` se nessuno lo esegue, lo controlla ogni 10 s e lo chiude col motore; `a2jmidid` aggiunto alle dipendenze del pacchetto. Verificato dopo l'installazione: a2jmidid figlio di fx-kit-engine, 28 porte a2j in JACK, FX_KIT_RUNTIME_VERSION=2.0.9, self-test OK. Test e clippy puliti. Gli script Jamulus/JackTrip/Carla dello script `Drivers` risultavano ancora attivi. Nulla pubblicato.
### 2026-12-19 — 2.0.6: sorveglianza dei ponti zita, JACK di nuovo sul dummy

Su richiesta dell'utente FX-Kit sorveglia i propri ponti zita (porting del rilevatore del suo Monitor QjackCtl, `rust/engine/src/bridge_watch.rs`): i ponti partono con `-v`, la traccia di sincronizzazione viene letta da un rilevatore e resta fuori dal log; con rapporto ondeggiante, dati non validi, errori di temporizzazione o perdite di sincronizzazione ripetute il ponte viene riavviato subito, al massimo 3 volte in 10 minuti, poi i riavvii automatici sono sospesi e segnalati nella barra di stato. Periodi come gli script dell'utente: `-n 2` per le schede USB (DEV=0), `-n 4` per le uscite HDMI. Nuova `OwnedProcess::spawn_reading` in processes.rs. Test (27) e clippy puliti; pacchetto amd64 2.0.6 installato, self-test OK, FX-Kit riavviato con FX_KIT_RUNTIME_VERSION=2.0.6. Durante la sessione: le istanze duplicate del Monitor QjackCtl dell'utente sono state fermate; il riavvio dei ponti HDMI ha tolto l'ondeggiamento con lo Zoom; JACK è stato portato su ALSA hw:PCH con buffer 512 (niente più xrun secondo l'utente) e poi, su richiesta esplicita, rimesso sul driver dummy a 48 kHz con buffer 512. Il Pocket Master che sembrava scomparso era solo spento. Restano aperti: TSMEGA muto (scollegato), un breve errore ALSA visto dall'utente scegliendo il MIDI di Zoom o Pocket Master (non trovato nei log di FX-Kit), il «risveglio» della 2.0.5 rivelatosi inutile e da rimuovere. VM macOS ferma su richiesta. Nulla pubblicato né inviato a GitHub.
### 2026-12-19 — 2.0.5 locale: ponti solo per le schede in uso, risveglio del TSMEGA, JACK sulla scheda del PC

Segnalazione dell’utente: crepitii, suono che «ondeggia» e TSMEGA muto, anche con tutto spento. Cause trovate: (1) JACK girava col driver dummy (conf.xml di jackdbus salvato alle 11:14, periodo attivo 1024), quindi ogni scheda passava da un ponte zita che inseguiva un timer irregolare; (2) il TSMEGA (playback in «Implicit Feedback Mode», sincronizzato sull’endpoint di cattura) dopo un ricollegamento USB cattura solo zeri finché la sua uscita non ha funzionato almeno una volta: misurato picco 0,0 esatto, poi segnale aprendo per 8 s la sua uscita con `aplay` e segnale che resta anche dopo; (3) il ponte della webcam a 8000 Hz con risincronizzazioni e chiusure «buffer overflow» di zita (anche alla disconnessione della scheda). Su scelta dell’utente («usa la scheda nativa del PC») JACK è passato a ALSA su `hw:PCH`, 48 kHz, 256×3 (copia della configurazione precedente nel registro della sessione); interfacce audio della webcam disattivate (`authorized=0`, video invariato). 2.0.5: su richiesta dell’utente gli ingressi USB rilevati si aprono solo se un ingresso li usa (come già le uscite), restando elencati in Routings e nella scelta degli ingressi come segnaposto; all’apertura della cattura di una scheda con implicit feedback e uscita libera il motore fa girare l’uscita 1 s in silenzio (`aplay` su plughw). Test bridges esteso, 22 test e clippy OK; deb amd64 2.0.5 installato, self-test OK, FX-Kit riavviato: ponti attivi solo TSMEGA, UMC404HD e le due uscite HDMI, TSMEGA con segnale. Prima, su richiesta, spenta la VM windows11 (FX-Kit chiuso nella VM). Aperto: l’utente segnala ancora qualche «tick» occasionale, da verificare; release e push non eseguiti.

### 2026-12-19 — 2.0.4: manuali aggiornati, licenza GPL-3.0-or-later, pacchetti pronti (non pubblicati)

Su richiesta dell’utente («pubblica la 2.0.4 con .msi, .deb e manuali») rigenerati i manuali italiano e inglese 2.0.4: su Windows, se una scheda appena collegata non è pronta, JACK parte in sola uscita e il duplex viene ritentato fino a tre volte; il JACK per Windows apre una sola scheda per lato (stessa frase nel README). Durante il lavoro l’utente ha chiesto di nuovo sorgenti privati e repository pubblico per pacchetti e manuali; segnalato il nodo GPL (il motore carica in processo `libcarla_standalone2`, l’MSI include Carla, JACK e SooperLooper), poi l’utente ha detto di lasciare tutto com’è: FX-Kit resta pubblico, nessun repository creato o modificato. Su sua richiesta associata la licenza GPL: scelta GPL-3.0-or-later (compatibile con i componenti GPL-2.0-or-later inclusi), file `LICENSE`, `license` nei metadati Cargo, sezione Licenza nel README, testo installato in `/usr/share/doc/fx-kit/copyright` (amd64), `/usr/share/doc/fx-kit-bundle/copyright` (ARMHF) e `licenses\FX-Kit-LICENSE.txt` nell’MSI. Ricostruiti i tre pacchetti 2.0.4 (amd64, ARMHF, MSI): SHA256 OK, manuali 2.0.4 presenti nel deb amd64 e nell’MSI (l’ARMHF headless non li include, come la 2.0.1), licenza presente in tutti. Deb amd64 reinstallato, self-test OK; motore Linux non riavviato. Commit 979498d (manuali) e 0e8045d (licenza). Rimasti: pubblicazione della release 2.0.4 e push in attesa di conferma; MSI 2.0.4 sulla Scrivania di Windows 11 è la build precedente senza licenza. Poi, su richiesta «aggiorna e riavvia tutti»: PC riavviato sulla 2.0.4 (unità con FX_KIT_RUNTIME_VERSION=2.0.4, JACK attivo); la webcam risultava senza driver di interfaccia dopo un reset USB delle 16:01 ed è stata ri-enumerata (`authorized` 0/1), tornando `Webcam_in`. Windows 11: stessa versione già installata (msiexec 1638), quindi disinstallata la build precedente e installata la nuova (codice 0, VERSION 2.0.4, `licenses\FX-Kit-LICENSE.txt` presente), MSI sulla Scrivania sostituito (SHA256 verificato), FX-Kit riavviato nella sessione dell’utente (JACK avviato 16:26). Cornalba non aggiornato (serve richiesta esplicita).

### 2026-12-19 — 2.0.3–2.0.4: prova su Windows 11, il duplex segue davvero l'audio predefinito

Su richiesta dell'utente («facciamo una prova anche lì») FX-Kit è stato provato sulla VM Incus `windows11`. MSI trasferiti scaricandoli dalla VM da un server HTTP temporaneo legato solo a 172.29.240.1 (un primo invio a blocchi via QGA si è bloccato e ha lasciato un file parziale aperto da qemu-ga, rimosso dopo il riavvio del servizio QEMU-GA con un'attività pianificata una tantum). SHA256 verificato nella VM prima di ogni installazione `msiexec /qn` (codice 0 per 2.0.2, 2.0.3 e 2.0.4); l'MSI sulla Scrivania di localuser sostituito ogni volta, ora c'è solo il 2.0.4. Lezione: con la 2.0.2 il vecchio lanciatore ancora aperto ha riavviato il motore durante l'installazione (mostrava 1.0.87) e un secondo avvio ha creato due motori; dalla 2.0.3 i processi FX-Kit vengono chiusi prima di installare.

Difetto trovato: il controllo ogni 5 s dei dispositivi predefiniti eseguiva `jackd -d portaudio -l` con il nome di server predefinito; con il JACK di FX-Kit acceso, nella sessione dell'utente si fermava a «`default' server already active» senza elencare nulla, quindi un cambio di scheda non veniva mai rilevato (come SYSTEM, in un'altra sessione, l'elenco funzionava e nascondeva il problema). Correzione 2.0.3: elenco con `-n fxkit-devices`. Correzione 2.0.4: se la scheda predefinita appena collegata non si apre in duplex (non ancora pronta), JACK resta in sola uscita e il duplex viene ritentato fino a 3 volte. Prove con la webcam USB 1bcf:2281 passata alla VM come dispositivo Incus `fxkit-webcam`: avvio in duplex (`-i 2 -C …Streaming Webcam mic`), webcam staccata → JACK riavviato in sola uscita, webcam ricollegata → di nuovo duplex, poi stabile. La TSMEGA passata dall'utente via SPICE non si avvia in Windows (codice 10 per audio UAC2 e MIDI, 28 per l'interfaccia DFU): limite del reindirizzamento USB, non di FX-Kit. Domanda dell'utente su più schede insieme come in Linux: il JACK Windows incluso apre una sola scheda e non contiene `audioadapter`; proposte ASIO4ALL/FlexASIO oppure JACK ricompilato, in attesa di decisione. Linux: 2.0.4 costruita e installata (self-test OK), motore Linux non riavviato (cambi solo Windows). Webcam poi restituita al PC su richiesta (`incus config device remove windows11 fxkit-webcam`): FX-Kit Linux l'ha ritrovata da solo (`Webcam_in:capture_1/2`). Rimasti: ARMHF 2.0.3/2.0.4 non costruiti; nessuna release pubblicata, nessun push.

### 2026-12-19 — 2.0.2 locale: finestra Routings senza barra di stato

Su segnalazione dell'utente (screenshot della Matrice JACK: «la parte sotto non serve più») tolta la fascia in fondo alla finestra separata Routings. Era la barra di stato della finestra strumenti, vuota quasi sempre. I messaggi del motore (per esempio i volumi regolati) continuano a comparire nella barra di stato della finestra principale, che riceve lo stesso stato. Restano solo nella finestra Routings gli errori di collegamento locali di quella pagina. Classe `without-status` applicata solo con `panel=routing`; le finestre Accordatore, Post FX, parametri e aiuto conservano la barra. Build 2.0.2 (livello patch calcolato in automatico), pacchetto amd64 con SHA256 verificato, installato sul PC, `fx-kit-self-test` riuscito, motore e finestra riavviati; screenshot a 1040×760: lo schema arriva in fondo alla finestra. MSI e pacchetto ARMHF 2.0.2 non costruiti; nessuna release pubblicata.

### 2026-12-19 — Release 2.0.1 pubblicata su GitHub; finestra a comparsa bloccata sopra Master Loop Control

Su richiesta dell'utente («pubblica .msi e .deb, con note rilasci e tutti i manuali aggiornati») pubblicata la release `v2.0.1` in `somotechsrl/FX-Kit` (pubblico), contrassegnata come più recente. Allegati: `fx-kit-bundle_2.0.1_amd64.deb`, `fx-kit-bundle_2.0.1_armhf.deb`, `fx-kit-bundle_2.0.1_windows11-x64.msi`, i rispettivi `.sha256`, `manuale-fx-kit-2.0.1.pdf` e `fx-kit-manual-2.0.1-en.pdf`; nessun archivio ZIP dei sorgenti allegato (restano solo quelli automatici di GitHub). Note di rilascio in italiano con le novità dalla 1.0.87 (rilevamento automatico schede USB/HDMI, etichette brevi, ponti zita senza pop, volumi PRE e POST FX, Routings adattivi e ridimensionabili, duplex Windows, versioni automatiche, ordine del pannello Ingresso, parametri JACK da impostare con QjackCtl). Durante il controllo prima della pubblicazione è emerso che il primo `.deb` amd64 conteneva ancora i manuali precedenti: ricostruito con i PDF aggiornati, reinstallato sul PC (`fx-kit self-test` riuscito). Commit `dfa704a` (manuali rigenerati) e tag annotato `v2.0.1` inviati a `origin`. Verifica dopo la pubblicazione: tutti gli allegati riscaricati, SHA256 corretti per i tre pacchetti, manuali identici a quelli in `docs/`. Il pacchetto MSI non è stato provato su Windows e non è stato copiato nella VM windows11 (nessuna richiesta esplicita); il duplex Windows resta da collaudare.

Segnalazione dell'utente: il titolo «Master Loop Control» non rispondeva al clic. Nella pagina il titolo non è coperto e il clic simulato in Chrome senza finestra seleziona correttamente il contesto. Causa trovata nella finestra nativa: una superficie a comparsa trasparente (override-redirect, 642×530, processo `fx-kit-native`) rimasta mappata sopra il titolo, probabilmente il menu di un selettore WebKitGTK non richiuso. Chiusa e riaperta soltanto la finestra (`fx-kit-gui`); motore `fx-kit-server` rimasto attivo; la superficie è sparita. Da capire quale controllo la lasci appesa, se il problema si ripresenta.

### 2026-12-19 — 2.0.1 locale: ordine del pannello Ingresso, verifica delle istanze effetto

Prima versione numerata in automatico (interna). Su richiesta dell’utente il
piede del pannello Ingresso segue il percorso del segnale: a sinistra
Dispositivo, Patch, Carica/Salva progetto, Apri editor desktop; a destra Nome
ingresso, On/Off e manopola del volume PRE (verificato con screenshot). Su
richiesta verificato che restino attive solo le istanze degli effetti accesi:
dal codice, un ingresso spento o con PRE Off e un POST FX spento non hanno
controller né stadio; il cambio dispositivo rilascia il backend e il suo
processo `carla-host` (Host::drop), la chiusura del controller ferma il thread e
gli editor. A sistema avviato un solo motore effetti, il PRE dell’unico ingresso
acceso (`FXKit_Rust_Pre_6_gfx`). Corretti manuale (it/en, PDF) e README, che
descrivevano ancora motori lasciati aperti fino alla chiusura. Installata in
locale la 2.0.1 (self-test, riavvio dal lanciatore).

### 2026-12-19 — 1.0.96–2.0.0 locali: niente pop dai ponti zita, volumi PRE e POST FX, nuovi Routings, duplex Windows, versioni automatiche

**Crepitii/pop zita** (segnalati dall’utente): a regime nessun xrun; gli xrun da
213 ms comparivano solo quando i ponti si chiudevano (riavvii, aggiornamenti).
Prova sul ponte inutilizzato della webcam: con SIGTERM zita esce senza chiudere il
client JACK e JACK si blocca 213 ms (pop); con SIGINT esce pulito. Dalla 1.0.96 i
ponti zita si chiudono con SIGINT (`OwnedProcess::interrupt_to_stop`); verificato
con due riavvii: 1.0.95 sette xrun dai ponti, 1.0.96 nessuno. Restano 3 xrun dalla
chiusura dei SooperLooper, solo all’arresto del motore.

**Volume PRE** (1.0.97): manopola standard nel pannello Ingresso e sul blocco PRE
in Routings, guadagno nello stadio `FXKit_Rust_Channel_N` già presente dopo
l’effetto, salvato in `Channel.db`. **Volume POST FX** (2.0.0): nuovo stadio
`FXKit_Rust_PostFx_<loop|drums>` tra rack e mix, attivo con il POST FX acceso,
salvato in `rack.json`. **Routings** (2.0.0): tutti i blocchi della stessa altezza
(50), nome in alto, pulsanti sotto, manopola a destra; lo schema si adatta alla
finestra (zoom CSS, nessuno scorrimento); la finestra senza cornice si
ridimensiona dai bordi (fx-kit-native). Verificato con screenshot headless.
**Windows «duplex predefinito»**: JACK parte sui dispositivi predefiniti di
ingresso e uscita (elenco PortAudio letto a blocchi, WASAPI preferito), ricade
sulla sola uscita se il duplex non si apre e si riavvia quando i predefiniti
cambiano (controllo ogni 5 s fuori dal thread del motore). Compilato e clippy
puliti per `x86_64-pc-windows-gnu`; **non provato su Windows**, MSI non
costruito, VM windows11 non toccata.

Su richiesta dell’utente la versione è passata a **2.0.0**, e
`packaging/versioning.py next` calcola ora da solo il livello rispetto
all’ultima release pubblicata (tag): major se spariscono comandi API o
impostazioni salvate, minor se ne compaiono, altrimenti interna (patch); con
2.0.0 la prossima sarà 2.0.1. Pannello impostazioni JACK iniziato e poi
annullato dall’utente («usiamo i defaults»): nessun file scritto. Su richiesta,
manuale (it/en, PDF rigenerati) e README spiegano che i parametri di JACK si
impostano con QjackCtl o `jack_control`, mentre FX-Kit carica da sé i ponti
delle schede. Installata e verificata in locale la 2.0.0 (self-test, riavvio dal
lanciatore). Nessun push, nessuna release GitHub, Cornalba non aggiornata.

### 2026-12-19 — Rimosso dal PC il vecchio pacchetto fx-kit-guitarix

Su richiesta dell’utente rimosso il pacchetto storico `fx-kit-guitarix` 0.1.15-1
(«Guitarix standalone offline audio kit»), il cui servizio di sistema
`fx-kit-guitarix-engine` teneva attivi dal mattino un dockerd/containerd privati
(socket `/run/fx-kit-guitarix`). Verificato prima: nessun container né volume,
solo immagini (3,3 GB in `/var/lib/fx-kit-guitarix`), nessun dato dell’utente.
`dpkg -r` (il prerm ha fermato e disabilitato il servizio), poi rimossi
`/var/lib/fx-kit-guitarix` e `/run/fx-kit-guitarix`. Nessun processo residuo;
Docker di sistema e `docker0` intatti; VPN `openvpn@yais-lodi` attiva, MainPID
22644 e `tun0` 10.200.0.26 invariati prima e dopo. Lasciati i pacchetti
`guitarix` di Ubuntu e il gruppo `fx-kit`. FX-Kit 1.0.95 non toccato.

### 2026-12-19 — 1.0.91–1.0.95 locali: rilevamento automatico delle schede USB e HDMI sul PC

Su richiesta dell’utente (tutto automatico, nessuna configurazione personalizzata,
rilevamento dinamico; FX-Kit potrà sostituire QjackCtl) il motore apre da sé i
ponti zita verso le schede audio sul PC. Ogni secondo legge `/proc/asound`: schede
USB in entrambe le direzioni (stream0) e uscite HDMI/DP con monitor collegato
(controlli `HDMI/DP,pcm=N Jack`, nome del monitor dall’ELD); la scheda integrata PCH
resta a PipeWire. Gli ingressi si aprono sempre; le uscite solo se scelte in
Routings (scelta dell’utente «Su richiesta»), perché le schede condividono il bus
USB 2.0 e con tutte le uscite aperte zita-a2j falliva con ENOSPC (banda esaurita,
verificato con strace): ingressi Zoom e A100 mancanti in 1.0.91–1.0.92. Le uscite
non aperte compaiono comunque in Routings. Ponti falliti: ritentati dopo 25 s,
non ogni secondo. In 1.0.93–1.0.94 i client si chiamavano `FXKit_Device_in_<scheda>`
e i canali salvati con `U192k_in`/`TSMEGA_in` (canali 1 e 6, Carla) restavano
scollegati: dalla 1.0.95 i nomi sono quelli consueti `<scheda>_in`/`<scheda>_out`
e i canali si ricollegano (verificato con jack_lsp). Su richiesta dell’utente le
etichette mostrano solo il nome breve fisico (es. «TSMEGA · 1 + 2», «UMC404HD 192k»,
«LG FULL HD 1»), senza prefissi né in/out. Installata e verificata in locale la
1.0.95 (self-test, riavvio tramite lanciatore). Da fare: l’utente riseleziona in
Routings le uscite HDMI salvate col vecchio nome `hdmi_spkr` e ridefinisce gli
ingressi in Ardour; Windows «duplex predefinito» non ancora fatto. Notato ancora
attivo dal mattino un vecchio dockerd privato `/usr/lib/fx-kit-guitarix` (non
FX-Kit attuale): non toccato.

### 2026-12-19 — 1.0.90 locale: arresto del motore in 2 s, sessioni salvate in chiusura

Su richiesta dell’utente analizzato l’arresto lento del motore (26–45 s, a volte
SIGKILL). Misura reale con campionamento dei processi figli e stack gdb: le
unità transitorie create da `bin/fx-kit` usavano il KillMode predefinito, quindi
systemd inviava SIGTERM anche ai SooperLooper insieme al motore; i looper
smettevano di rispondere e `Engine::stop` attendeva 4 s per ciascuna delle 6
conferme di salvataggio (`wait_ack`), tutte scadute: il salvataggio finale
delle sessioni non avveniva (file `looper*.slsess` fermi alle 11:04 dopo
l’arresto delle 11:30; restavano i salvataggi periodici). Correzione nella
funzione condivisa `start_unit`: `KillMode=mixed`, come il profilo Raspberry;
il SIGTERM arriva solo al processo principale, che chiude i figli in ordine.
Pacchetto 1.0.90 installato, self-test OK; arresto misurato in 2,3 s senza
errori e sessioni dei 6 looper salvate all’arresto. FX-Kit riaperto dal
lanciatore (1.0.90, KillMode=mixed, pedali sul TSMEGA, JACK sempre attivo).
Nota operativa: `systemctl --user restart` riusa l’unità transitoria con il
vecchio ambiente (versione mostrata errata); riavviare con stop e lanciatore.
Su Windows nessuna modifica (nessuna unità systemd). Nessuna release.

### 2026-12-19 — 1.0.88 locale: selettore pedaliera e Learn A–D (Tone Shifter Mega)

L’utente ha collegato un MeloAudio Tone Shifter Mega (client ALSA `TSMEGA`,
USB 2eee:0012, anche interfaccia audio) e ha chiesto di usarne i tasti come
A–D al posto del Chocolate, con un selettore dei dispositivi e una procedura di
learn. Cattura con `aseqdump`: A–D inviano Program Change 0–3 sul canale 1,
solo alla pressione e senza rilascio. Implementato un unico motore condiviso:
nuovo `rust/core/src/pedal_map.rs` traduce CC, Program Change e note
imparati nei frame CC80–83 del riconoscitore esistente (il Chocolate resta la
mappa predefinita). Con il Program Change, privo di rilascio, è disponibile
solo la pressione breve. Motore: dispositivo scelto (`pedal_device`) e mappe
per dispositivo (`pedal_maps`) in `device.json`, comandi `pedal-device`,
`pedal-learn` (finestra di 15 s, annullabile) e `pedal-reset`, elenco degli
ingressi MIDI su ALSA e WinMM. Interfaccia: barra inferiore intitolata
«Pedaliera», con selettore, pulsante Learn e finestra con la mappa A–D;
Programma/Ripristina restano visibili solo con il Chocolate USB. Lingue, guida
e sorgente del manuale (IT/EN) aggiornati; PDF non rigenerato. Test Rust
(inclusi 3 nuovi), clippy, conformità Python e `cargo check` per Windows OK.
Durante la sessione l’utente ha segnalato l’assenza di audio: misure in sola
lettura con `jack_rec` mostravano zeri esatti da `TSMEGA_in`; risolto
dall’utente ricollegando il pedale. La build Docker ha dovuto ricompilare
Carla perché sul PC non c’erano più immagini `fx-kit-runtime` (né
`ubuntu:24.04`), rimosse prima della sessione; due tentativi falliti per
errore SSL temporaneo (curl 35), il terzo riuscito. Pacchetto
`fx-kit-bundle_1.0.88_amd64.deb` installato su questo PC, self-test OK; il
motore in esecuzione non è stato riavviato dall’agente. Non provato dal vivo
il learn con il TSMEGA. `cargo fmt` ha riformattato anche file non toccati
(solo formattazione, non committati e lasciati nella copia di lavoro).
Seguito (1.0.89): l’utente ha bisogno delle funzioni lunghe, che con i
Program Change del TSMEGA (senza rilascio, profilo B) non sono possibili; dalle
fonti trovate il pedale non ha tasti momentanei e non esiste un protocollo
SysEx documentato per programmarlo come il Chocolate. Aggiunte quattro righe di
learn «A lungo … D lungo» (chiavi `A-long`…`D-long`): un tasto libero esegue
direttamente l’azione lunga della lettera tramite lo stesso riconoscitore
(`PedalGestures::long`). Test, clippy OK; 1.0.89 installata, self-test OK. Il
riavvio del motore delle 11:13 (su richiesta) si è sovrapposto a un reset
audio lanciato da un terminale dell’utente (alsa-state, killall pipewire):
JACK si è chiuso, il vecchio motore è stato terminato con SIGKILL dopo il
timeout e la 1.0.88 è poi uscita senza JACK; l’utente ha ripristinato JACK e
FX-Kit (motore attivo dalle 11:14:49, ancora 1.0.88 in memoria). Alle 11:24, su richiesta, motore riavviato con la 1.0.89 (PID 929290,
pedali iscritti al TSMEGA, JACK rimasto attivo); anche questa volta il vecchio
motore non ha risposto al SIGTERM ed è stato terminato con SIGKILL dopo 45 s:
problema di arresto riproducibile, da analizzare. Nessuna release, Cornalba e Windows non aggiornati.

### 2026-12-18 — 1.0.87: manuale inglese, release, Cornalba e Windows, riordino GitHub

Manuale bilingue: `packaging/build_manual.py` genera ora `docs/manuale-fx-kit.pdf`
e `docs/fx-kit-manual-en.pdf` dalla stessa impaginazione; l’inglese viene da
`packaging/manual_en.json` (chiavi = testo italiano, una traduzione mancante
ferma la build) con schermate inglesi in `docs/guida/images-en`. Deb, payload
Windows e menu Start dell’MSI includono entrambi. Pacchetti 1.0.87 (amd64,
armhf, MSI) ricostruiti e verificati (checksum, contenuto, ProductVersion);
release `v1.0.87` pubblicata in `somotechsrl/FX-Kit` con pacchetti, checksum
e i due manuali, checksum riverificati dalla release. Correzioni incluse: PFX
disattivato con POST FX spento (prima la finestra andava in errore), card
degli effetti con tre righe di nome. Immagini della guida rifatte dalla 1.0.87.
Cornalba aggiornata su richiesta: SHA256 identico, `dpkg -i` OK, 1.0.87 con
entrambi i manuali, self-test OK, backup `device.json.pre-1.0.87`; FX-Kit era
spento e non è stato avviato; VPN `openvpn@yais-cornalba` MainPID 3260 e
`tun0` 10.200.0.6 invariati. Windows 11 (VM `windows11`, su richiesta): MSI
copiato e verificato (SHA256 3060EAD9…7F0F17), Desktop aggiornato al posto
del 1.0.86, `msiexec /qn` codice 0, VERSION 1.0.87, collegamenti ai due
manuali nel menu Start. Riordino GitHub: l’utente ha chiesto di rendere
privato FX-Kit tranne le release (non possibile su GitHub), poi il modello di
Fieldbus Toolkit; è stato creato `FX-Kit-releases` e rinominato
`FX-Kit-downloads` per conservare le Pages, avviando la copia di tutte le
release (poche completate). Decisione finale dell’utente: FX-Kit resta
pubblico con le sue release e i repository `FX-Kit-*` vanno eliminati.
Eliminati `FX-Kit-Releases` (ex FX-Kit-downloads) e `FX-Kit-releases-staging`
con «Elimina subito», dopo l’avviso esplicito: sono andate perse le release
presenti solo lì (v1.0.9, v1.0.14, v1.0.18, v1.0.20, v1.0.22, v1.0.25, v1.0.32,
v1.0.33 e alcuni pacchetti di v1.0.0 e v1.0.63) e il sito GitHub Pages con la
guida; i sorgenti del sito restano in `docs/`. README e AGENTS.md aggiornati
(release solo in FX-Kit, nessun repository separato). Altro: il mouse a scatti
segnalato dall’utente dipendeva dalla batteria scarica; su sua richiesta è
stato spento il DUT `dut-ro-rpi3` (voce nel registro NoWireOS-U).

### 2026-12-18 — 1.0.87 locale: etichette Ingresso, finestra adattata, card compatte, PFX

Modifiche richieste dall’utente dopo la 1.0.86, installate solo su questo PC
(pacchetto `fx-kit-bundle_1.0.87_amd64.deb` in `dist/`, self-test OK, FX-Kit
riavviato su richiesta). Etichette Chocolate nel contesto Ingresso: «Ingresso
successivo» e «Mute ingresso» (motore Rust, oracolo Python, lingue). La
finestra nativa adatta una volta l’altezza al contenuto dopo il primo disegno
(limite: altezza del monitor meno 80 px). Zona Input più compatta: card degli
effetti più basse ma dimensionate per tre righe di nome, verificato con il nome
«LSP Sidechain Compressor Stereo» a 1400, 1050 e 390 px senza tagli. Errore
«PFX non apre»: con il POST FX spento lo stato del rack non contiene gli effetti
e la finestra andava in errore (`renderEffects` su `null`). Ora i pulsanti PFX
dei loop e della Batteria sono disattivati quando il POST FX è spento, con
suggerimento «accendilo nei Routings», e il renderer tollera lo stato vuoto;
non provata l’apertura con un POST FX acceso per non alterare la
configurazione dell’utente. Manuale (sorgente) e guida aggiornati; PDF del
manuale non rigenerato. Commit 78b584e, a1c8e61, fb85cc6, 3a7849e; push su
richiesta. Nessun pacchetto o release pubblicati, Cornalba e Windows 11 restano
alla 1.0.86. Aperto: release 1.0.87 (ARMHF, MSI, GitHub, FX-Kit-downloads)
solo se richiesta.

### 2026-12-18 — 1.0.86 su Cornalba e Windows 11, immagini e sito dei download

Su richiesta dell’utente («aggiorna Cornalba»): pacchetto amd64 1.0.86
trasferito in `/var/tmp` di `cornalba.yais.vpn`, SHA256 identico, copia di
`~/.config/fx-kit/device.json` in `device.json.pre-1.0.86`, `sudo -n dpkg -i`
riuscito, versione 1.0.86 e `fx-kit self-test` OK; FX-Kit era spento prima e
dopo. VPN `openvpn@yais-cornalba.service` attiva con MainPID 3260 e `tun0`
10.200.0.6 invariati. Su richiesta esplicita («installalo su windows») l’MSI
1.0.86 è stato copiato via QGA sulla VM `windows11`, verificato (SHA256
6C3FB2BC…4392D3), messo sul Desktop di localuser al posto del 1.0.85 e
installato con `msiexec /qn` (codice 0, VERSION 1.0.86). Il motore 1.0.85 in
esecuzione (PID 11204) è stato chiuso per l’installazione e non riavviato.
Segnalazione dell’utente: immagini su GitHub ancora vecchie (guida 1.0.18).
Rifatte con Chrome headless via DevTools sull’interfaccia reale le catture
di panoramica, batteria, master, Ingresso, loop, Chocolate, schema Routings,
matrice JACK e POST FX (accordatore e parametri invariati); testi della guida
aggiornati, manuale PDF rigenerato e sostituito nella release v1.0.86
(pacchetti invariati). Il sito pubblico `somotechsrl/FX-Kit-downloads` era
fermo alla 1.0.63 nelle pagine, pur avendo una release v1.0.85: creata la
release v1.0.86 con i tre pacchetti e checksum (riverificati dopo il
download), aggiornati README, pagina iniziale, guida, manuale e pagina
plug-in Windows (commit `ed5f273`); GitHub Pages ricostruito e immagine
online verificata. Osservazione aperta: il Chocolate mostra ancora «Canale
successivo» e «Mute canale», mentre documentazione e pannello parlano di
«Ingresso»; da allineare in una prossima versione.

### 2026-12-18 — Release 1.0.86: effetti PRE indipendenti per ogni ingresso

Su proposta dell’utente (basso e chitarra collegati insieme, ciascuno con i
propri effetti, senza cambiare ingresso) è stato prima presentato un mockup
(artifact claude.ai Design «FX-Kit», tab più piccole, Chocolate D invariato)
e poi implementato il modello deciso dall’utente nel corso della sessione:
un PRE per ogni ingresso, come ogni loop ha il suo POST FX. Nei Routings gli
ingressi restano con On/Off (richiesta esplicita), ma se ne possono accendere
più di uno; ogni ingresso acceso ha accanto il suo nodo PRE con On/Off e M.
Il pannello principale si chiama ora «Ingresso» (anche il contesto Chocolate,
prima «Effetto») e mostra una scheda per ogni ingresso acceso, intitolata con
il nome dell’ingresso (rinominabile), con indicatore di segnale e mute.
Chocolate: D invariato, A = ingresso successivo, A lungo = mute, B/C come
prima; la selezione della patch da Chocolate è stata sacrificata su richiesta.
On/Off spegne gli effetti di Guitarix, Carla e ToneLib GFX (ingresso diretto,
processore fermo, dispositivo ricordato); ToneLib Zoom e Pocket Master hanno
una sola istanza e servono un solo ingresso acceso alla volta (segnalato
dall’utente; controllo nel motore e opzione disabilitata nella tendina). Senza
effetto attivo il pannello mostra «<ingresso> · Bypass». Un ingresso spento
conserva le impostazioni e non avvia processori né stadi JACK (nessuna CPU o
memoria, come chiesto). Porte fisiche mai condivise fra ingressi accesi:
accendere una coppia spegne i singoli sovrapposti, l’unione di due porte già
accese è rifiutata. Slot ricordati: `pre_channels` = 16 nel kit. Istanze
separate per ingresso (`FXKit_Rust_Pre_<n>_*`, RPC 19960+n, stato
`state/pre-fx/<n>`) tramite la funzione condivisa `effects::scoped`, ora usata
anche dai rack POST. Scene: il primo ingresso resta nel formato precedente,
gli altri in `additional.pre_channels` con `effects-pre-N.carxp`. Preferenze
migrate automaticamente; copia di sicurezza di `~/.config/fx-kit/device.json`
nello scratchpad della sessione prima dell’installazione.

Verifiche: cargo build/test/clippy senza errori né avvisi; 25 test Python e
conformità Rust verdi; `validate_audio_runtime.py --rust-isolated` riuscito;
`--rust-engine` fallito una volta su un passo di Sync sensibile ai tempi
(PC con load average 10–12 durante le build Docker) e riuscito interamente
alla ripetizione. Primo bundle 1.0.86 scartato: l’immagine Docker era stata
costruita mentre `prepare.py` rigenerava il contesto in un altro job, e
conteneva l’interfaccia vecchia; ricostruito in sequenza e verificato
(contenuti nuovi, SHA256 OK). Installato `fx-kit-bundle_1.0.86_amd64.deb`
solo su questo PC (nessun ARMHF, MSI o Cornalba), `fx-kit self-test` OK.
README e manuale PDF aggiornati (manuale generato in container usa e getta
con reportlab). Su autorizzazione dell’utente FX-Kit è stato riavviato
(prima il motore 1.0.85 era ancora in esecuzione); migrazione delle preferenze
corretta (UMC202HD · 2 con Carla conservato) e grafo JACK verificato con due
ingressi accesi. Durante la prova l’utente ha segnalato che due ToneLib GFX non
funzionavano: il socket di controllo del secondo host Carla
(`state/pre-fx/2/.../FXKit_Rust_Pre_2_gfx/control.sock`, 123 caratteri)
superava il limite Unix di 108 byte e l’host ripartiva di continuo. Lo stesso
limite colpiva già i rack POST con un VST3 (Batteria: 133 caratteri). I socket
Carla sono ora in `$XDG_RUNTIME_DIR/fx-kit/carla-<hash FNV della cartella>.sock`
con test dedicato. Corretti anche i nomi troncati nelle schede (larghezza
secondo il nome, mai ellissi), «Nome ingresso» e On compatto su mobile.
Pacchetto 1.0.86 ricostruito (non ancora distribuito altrove) e reinstallato,
self-test OK, FX-Kit riavviato: entrambe le istanze GFX stabili, interfaccia
verificata con catture headless a 1400 e 390 px. L’utente ha confermato il
funzionamento e chiesto il push dei sorgenti «con riserva» (fatto, senza tag né
release). Poi, su segnalazione dell’utente: pallini degli ingressi che
lampeggiavano di giallo (ogni lettura dello stato azzerava i picchi JACK, e
con più client ciascuno leggeva silenzio; inoltre UMC202HD · 3 ha un rumore di
fondo a circa −52 dB, a ridosso della soglia di −50) → livello misurato una
volta per ciclo del motore con discesa di 20 dB/s e isteresi nel pannello
(verde sopra −40, giallo sotto −48); vu-meter spostato in una barra sotto nome
e M (prima coperto dalla M); nodo PRE in bypass tratteggiato nello schema
Routings. Pacchetto amd64 1.0.86 ricostruito e reinstallato, self-test OK.
Richiesta dell’utente «aggiorna tutti i package anche su GitHub»: build ARMHF
avviata e fermata da me (sorgenti superati dalle correzioni), build Windows
interrotta dall’utente; ARMHF, MSI e release GitHub 1.0.86 ancora da fare.
Su successive segnalazioni: i riquadri PRE dei Routings mostrano solo
l’effetto (il nome dell’ingresso è già nel riquadro accanto; resta nel tooltip
e nelle etichette accessibili); «Carica progetto…» apriva la scelta file di
WebKit come dialogo modale agganciato da GNOME alla finestra di FX-Kit, con la
lista non scorribile: la finestra desktop risponde ora a `run-file-chooser`
con `gtk::FileDialog` senza genitore, come già il salvataggio dei download
(non provato a schermo da me). Pacchetto amd64 reinstallato con riavvio della
sola finestra (motore invariato). L’utente vuole provare la versione prima di
ARMHF, MSI e release; ha chiesto commit e push dei sorgenti. Dopo le prove ha
chiesto ARMHF, MSI e release: costruiti `fx-kit-bundle_1.0.86_armhf.deb`
(`build_raspberry_deb.py`, test packaging ARM OK) e
`fx-kit-bundle_1.0.86_windows11-x64.msi` (clippy Windows senza avvisi,
payload da `.cache-build/windows-rust/release-1.0.86`, differenze rispetto
alla 1.0.85 solo nei file attesi). Tag `v1.0.86` e release GitHub con i tre
pacchetti, checksum e `manuale-fx-kit-1.0.86.pdf`; checksum riverificati
scaricando gli asset. L’MSI non è stato copiato né installato sulla VM
`windows11` (nessuna richiesta) e non è stato provato su Windows; ARMHF non
installato su schede; Cornalba non aggiornata.

### 2026-12-18 — Windows 11: verifica MSI 1.0.85 e accesso localuser ripristinato

Su richiesta di installare il pacchetto Windows 11 è stato verificato via QGA
che sulla VM `windows11` FX-Kit 1.0.85 era già installato e che l’MSI sul
Desktop coincide con `dist/fx-kit-bundle_1.0.85_windows11-x64.msi` (SHA256
`e08e4600…c94207`); nessuna reinstallazione. L’utente ha poi segnalato di non
riuscire più ad accedere come `localuser`, nemmeno con il collegamento RDP:
la password dell’account locale era scaduta il 15/12/2026 alle 21:24 (criterio
predefinito di 42 giorni, eventi 4625 con SubStatus 0xC0000071). Impostato
`PasswordNeverExpires` sull’account senza cambiare la password; prova RDP con
la credenziale salvata riuscita (evento 4624 alle 09:25:31). L’accesso
automatico usa la stessa password e dovrebbe tornare a funzionare al prossimo
avvio: non verificato con un riavvio.

### 2026-12-16 — Creazione del registro

Registro creato in applicazione della regola generale «Registro delle attività
per progetto» richiesta dall’utente per tutti i progetti sotto PlatformIO.
Nessuna attività precedente riportata: lo storico anteriore è nella cronologia
git e negli AGENTS.md.
