# Migrazione Rust di FX-Kit

Il branch `rust-migration` parte da `debian` / FX-Kit 1.0.33. Il codice Rust è
sperimentale (`1.0.34-alpha.1`). Non sostituisce il pacchetto stabile installato.

## Stato effettivo

La conversione completa **non è conclusa**. Il nuovo desktop è un programma
GTK 4 scritto in Rust, senza WebKit e senza interprete Python incorporato.
Per controllare l'audio si collega ancora all'API del motore Python esistente.
La presenza di un eseguibile Rust non rende Rust il motore che gli risponde.

| Componente | Stato |
| --- | --- |
| Branch isolato e workspace Cargo | Disponibili |
| Desktop GTK nativo | Prima implementazione compilabile e verificabile |
| Stato e catalogo del motore, comandi tipizzati | Client Rust con trasporto locale autenticato |
| OSC e clock OSC | Codec e invio Rust, con controlli sui pacchetti |
| Protocollo Pocket Master | Framing, CRC, comandi e lettura dei dump Rust |
| Patch Zoom | Decodifica, CRC e parametri Rust |
| Transizioni loop, pan, volume e fade | Logica condivisa Rust |
| Selezione Chocolate e pressioni brevi/lunghe | Dispatcher e riconoscitore Rust |
| Interpolazione della posizione e accordatore YIN | Libreria Rust |
| Scene e archivi `.fxloop` | Lettura/scrittura Rust compatibile, con staging e recupero |
| Supervisione SooperLooper, Sync e clock audio | Ancora da trasferire dal runtime Python |
| Riproduzione e generazione batteria | Ancora da trasferire |
| ALSA, JACK, mixer, livelli e matrice audio | Trasporto operativo ancora da trasferire |
| Controlli live Zoom/Pocket/Guitarix/GFX/Carla | Parser disponibili; adapter operativi ancora da trasferire |
| Editor desktop, POST FX e automazione X11 | Ancora da trasferire |
| Parità completa delle schermate native | In corso: mancano parametri effetti, matrice e trasferimento scene da dialoghi nativi |
| Bundle completo Rust AMD64, ARM64 e ARMHF | Non ancora disponibile |

Le funzioni Rust sono condivise tra libreria, CLI e desktop. I file Python
restano come motore stabile e riferimento dei test differenziali durante il
passaggio; non vanno cancellati prima della verifica della loro sostituzione.

L'interfaccia nativa offre già batteria, trasporto Master, scelta dispositivo,
patch, On/Off effetti, quattro pannelli loop, volume e pan, Chocolate, elenco
scene e comandi di salvataggio, lettura e cancellazione, endpoint di routing e
accordatore. Alcuni controlli avviano operazioni: per ispezionarla accanto alla
versione stabile usare `--read-only`.

## Compilazione e prova

Dipendenze Linux: Rust tramite rustup, `pkg-config`, `libgtk-4-dev` (GTK >= 4.12)
e toolchain C di sistema. `rust-toolchain.toml` e `Cargo.lock` fissano gli
strumenti e le dipendenze. I target supportati restano Linux AMD64, Linux ARM64
e Linux ARMHF; al momento la build nativa è stata verificata solo su AMD64.

```sh
. "$HOME/.cargo/env"
cargo build --locked --workspace
cargo test --locked --workspace
cargo clippy --locked --workspace --all-targets -- -D warnings
python3 -m unittest discover -s tests -p test_rust_conformance.py
python3 tests/rust_native_smoke.py
```

La CLI e la libreria si possono costruire senza GTK:

```sh
cargo build --locked -p fx-kit-rust
cargo run --locked -p fx-kit-rust -- self-test
```

Anteprima autonoma senza audio o MIDI:

```sh
cargo run --locked -p fx-kit-native -- --preview
```

Lettura del motore locale già avviato, senza inviare comandi:

```sh
cargo run --locked -p fx-kit-native -- --read-only
```

Senza `--read-only`, i controlli inviano comandi al motore locale. La chiusura
della finestra non arresta l'audio. I token del manifest restano riservati, non
compaiono nell'interfaccia e non vengono stampati nei messaggi diagnostici.

Verifica della geometria nativa in una sessione X11 separata:

```sh
GSK_RENDERER=cairo xvfb-run -a target/debug/fx-kit-native --smoke --width 1180
GSK_RENDERER=cairo xvfb-run -a target/debug/fx-kit-native --smoke --width 390
```

`--smoke-live` legge il motore corrente e verifica l'interfaccia in sola lettura.
Non apre server JACK e non modifica scene, dispositivi o collegamenti audio.
Il client Rust è stato verificato anche con REC/PLAY, DUB/Undo, volume, pan, Chocolate e scene sul motore temporaneo avviato da:

```sh
python3 packaging/validate_audio_runtime.py --rust-client
```

Gli altri test JACK continuano a usare `packaging/validate_audio_runtime.py`
con IPC privato, come nella versione stabile.

## Criteri di completamento

La migrazione sarà completa quando tutti i servizi e i comportamenti di
proprietà di FX-Kit saranno implementati in Rust, con parità verificata per
registrazione, overdub, Undo, Sync, fade, scene, dispositivi, routing e GUI.
Il programma non dovrà avviare script Python del progetto per fornire le sue
funzioni. SooperLooper, plugin ed editor dei produttori rimangono dipendenze
esterne; non sono oggetto di riscrittura.

Prima di sostituire la versione stabile servono prove audio isolate, prove sui
dispositivi disponibili, build per le tre architetture e verifica dei bundle.
Non pubblicare questo branch come conversione completata o installer Rust finale.

Riferimento per i binding nativi: [GTK 4 per Rust](https://gtk-rs.org/gtk4-rs/stable/latest/book/project_setup.html).
