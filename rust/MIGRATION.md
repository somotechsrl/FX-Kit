# Runtime Rust di FX-Kit

Il branch `rust-migration` porta in Rust il coordinatore audio, MIDI, batteria,
scene, routing, servizio HTTP e desktop GTK 4. Il bundle usa questi eseguibili;
gli script Python del progetto restano come riferimenti per la conformità e
strumenti di build, senza entrare nel runtime installato.

## Architettura

`fx-kit-engine` possiede soltanto i processi che avvia. SooperLooper rimane un
processo indipendente per ciascun loop, controllato tramite OSC locale. Carla
è un altro processo Rust, che carica la libreria nativa del produttore e riceve
comandi tramite socket Unix privato. Guitarix usa JSON-RPC locale; ToneLib GFX
lavora in un display X11 privato, con MIDI e lettura dei preset. I controlli
Zoom e Pocket Master usano ALSA/SysEx. ToneLib Zoom e SonicMaster rimangono
editor esterni dei produttori.

GUI, Web, CLI e Chocolate usano lo stesso dispatcher e le stesse transizioni.
Il desktop Rust GTK 4 incorpora la stessa interfaccia Web con WebKitGTK 6: layout,
controlli e finestre condividono i sorgenti della precedente GUI Python. Il renderer
usa accelerazione disattivata, sessione effimera e navigazione limitata al motore locale.
I rack POST riutilizzano i controller PRE, con nomi JACK e porte propri.
Scene e archivi `.fxloop` mantengono il formato precedente: il caricamento
non modifica il dispositivo, i collegamenti del mixer o i rack POST.
Il progetto PRE di Carla e i parametri compatibili degli altri dispositivi
fanno parte della scena. Un recupero precede il caricamento.

Il bridge desktop usa GStreamer nativo. Gli ingressi USB con clock indipendenti
usano Zita. La modalità JACK isolata mantiene separati i due server e comunica
tramite il ponte audio nativo; la supervisione e il controllo sono in Rust.
Volumi, scambio L/R, meter, raggruppamento dei canali e validazione delle porte
sono condivisi con la modalità normale.

## Dati e installazione

Il pacchetto completo è `fx-kit-bundle_<versione>_<architettura>.deb`. AMD64
include motore, desktop Rust e lanciatore Web; ARMHF (Raspberry Pi 3 B+ a 32 bit
e NanoPi) usa il medesimo motore headless. Linux è l'unica piattaforma supportata.

I lanciatori installati impostano `FX_KIT_NAMESPACE=fx-kit`: dati in
`~/.local/share/fx-kit/tlzoom-kit/kit`, preferenze generali in `~/.config/fx-kit`, batteria nel percorso esistente
`~/.config/tlzoom-kit/drums.json` e
manifest in `$XDG_RUNTIME_DIR/fx-kit/web.json`. Le registrazioni esistenti
rimangono nei loro percorsi. I profili dei processori vengono copiati una
sola volta da `state/native` ai nuovi percorsi, conservando gli originali.
Il lettore delle preferenze accetta anche il precedente formato delle uscite.

Un avvio diretto del binario dal checkout mantiene invece il namespace
sperimentale `fx-kit-rust`. Sono disponibili `--resources`, `--root`,
`--runtime` e `--manifest`. La porta zero sceglie una porta libera.
`--no-start` espone l'API con audio fermo; `--headless` supervisiona JACK ALSA.

## Verifiche

```sh
/home/localuser/.cargo/bin/cargo test --locked --workspace
/home/localuser/.cargo/bin/cargo clippy --locked --workspace --all-targets -- -D warnings
python3 -m unittest discover -s tests -p test_rust_conformance.py
python3 tests/rust_native_smoke.py
FX_KIT_BUILD_ENGINE='sudo -n docker -H unix:///run/fx-kit/docker.sock' \
  python3 packaging/validate_audio_runtime.py --rust-engine
```

Le varianti `--rust-isolated` e `--rust-desktop` verificano rispettivamente
i due server JACK e gli editor in un desktop X11 privato. Le prove usano
sempre IPC privato, dati temporanei e MIDI virtuale esplicitamente selezionato.
Non montano registrazioni personali e non avviano JACK di prova nello spazio
IPC del desktop.

La prova audio comprende segnale reale, REC/PLAY, DUB/Undo, gain/pan, scene ed
effetti PRE, import/export HTTP, batteria PCM, REC Sync, sfumature, selezioni
I/O, matrice JACK, parametri e bypass Carla/Guitarix/GFX, rack POST indipendente,
gesti MIDI brevi/lunghi e arresto/riavvio. La correlazione di due registrazioni
identiche verifica la fase audio dopo Master start, pausa/ripresa e riavvio della
batteria Sync con loop inizialmente sfasati (`--rust-sync`).
La patch comune `packaging/sooperlooper-sync-bounds.patch`, inclusa anche nei bundle ARM,
protegge il buffer sync di SooperLooper da eventi clock con offset uguali o arretrati.
Il clock prepara la griglia durante un breve silenzio iniziale. Il REC programmato
attende conferma della disattivazione temporanea della correzione manuale dei colpi
in ritardo; il valore precedente viene ripristinato appena parte la registrazione.
Questo evita che un comando anticipato venga spostato sulla battuta precedente.
 Una richiesta HTTP incompleta deve
lasciare operativi aggiornamenti di stato e MIDI fisico.

La GUI viene verificata a 320, 390, 720, 981, 1180 e 1500 pixel: controlli
allineati, circolini informativi e barra di stato di dimensioni stabili.
La build ARMHF viene controllata anche con il test dei protocolli
in emulazione. Questo non misura latenza, consumo di memoria o affidabilità
sulle schede fisiche. Zoom/Pocket e le piattaforme ARM richiedono comunque
la verifica pratica sui dispositivi dell'utente.

## Consegna autorizzata

L'utente ha richiesto il completamento sul branch di sviluppo, la creazione
del solo bundle AMD64 e l'installazione locale in sostituzione del vecchio
FX-Kit, conservando dati e configurazioni. Non occorre un'altra conferma.
Cornalba e i pacchetti GitHub restano esclusi. Si salvano i sorgenti senza
pubblicare i `.deb`.

Un possibile adapter con quattro pulsanti GPIO e un display OLED/LCD per
Raspberry è stato discusso, ma non è stato richiesto come implementazione.
