# Migrazione Rust di FX-Kit

Il branch `rust-migration` parte da `debian` / FX-Kit 1.0.33. Il codice Rust è
sperimentale (`1.0.34-alpha.1`). Non sostituisce il pacchetto stabile installato.

## Stato effettivo

La conversione completa **non è conclusa**. Il desktop GTK e il nuovo servizio
`fx-kit-engine` sono scritti in Rust. Il nuovo servizio controlla direttamente
quattro processi SooperLooper tramite OSC, senza avviare script Python del
progetto. Rimane possibile collegare esplicitamente il desktop all’API del
motore precedente per le prove di compatibilità.

Il runtime Rust è ancora di sviluppo: non sostituisce il bundle stabile.
SooperLooper, Carla e gli editor dei produttori restano processi indipendenti,
avviati senza shell. Questa separazione è la scelta confermata dall’utente.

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
| Supervisione SooperLooper, Sync e clock audio | Runtime Rust indipendente; REC Sync, cancellazione e sfumature provati con JACK privato |
| Riproduzione e generazione batteria | Decodifica Ogg, rendering su worker e riproduzione JACK Rust; clock derivato dai campioni |
| ALSA, JACK, mixer, livelli e matrice audio | Graph, gain stage, routing stereo, meter e tuner Rust; restano bridge desktop, livelli per uscita e matrice completa |
| Controlli live Zoom/Pocket/Guitarix/GFX/Carla | Adapter Rust Zoom/Pocket/Guitarix implementati e compilati; verifica live ancora necessaria. GFX/Carla da trasferire |
| Editor desktop, POST FX e automazione X11 | Avvio diretto e gestione processi editor Rust; POST FX e automazione/readback GFX/Carla da trasferire |
| Parità completa delle schermate native | Dialoghi nativi import/export e avvio/arresto disponibili; mancano parametri effetti e matrice completa |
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

## Nuovo motore indipendente

```sh
cargo build --locked --workspace
cargo run --locked -p fx-kit-engine -- --resources "$PWD" --port 17891
cargo run --locked -p fx-kit-native -- --session "$XDG_RUNTIME_DIR/fx-kit-rust/web.json"
```

Il nuovo motore richiede un server JACK già disponibile e SooperLooper nel PATH.
Non avvia o arresta il server JACK del desktop. I dati sperimentali predefiniti
sono in `$XDG_DATA_HOME/fx-kit-rust/tlzoom-kit/kit` (in assenza della variabile,
`~/.local/share/fx-kit-rust/tlzoom-kit/kit`); impostazioni e scene della versione
stabile restano separate. Percorsi espliciti: `--resources`, `--root`, `--runtime`,
`--manifest`. La porta Web si può impostare a zero per sceglierne una libera.
`--no-start` espone l’API con audio fermo. Il desktop offre Avvia/Ferma motore.

La libreria e la GUI condividono transizioni, gesti Chocolate, clock di
visualizzazione, validazione dei parametri e compatibilità degli archivi.
L’ALSA adapter invia i gesti fisici allo stesso dispatcher dei comandi Web.
Zoom/Pocket e Guitarix lavorano su una coda separata e limitata, per evitare
che una risposta USB lenta blocchi il controllo audio.

Prova del motore Rust con dati temporanei e IPC JACK privato:

```sh
FX_KIT_BUILD_ENGINE='sudo -n docker -H unix:///run/fx-kit/docker.sock' \
  python3 packaging/validate_audio_runtime.py --rust-engine
```

Questa prova verifica un segnale audio reale, quattro processi SooperLooper,
REC/PLAY, DUB/Undo, gain/pan, salvataggio e ripristino scene, batteria PCM,
REC Sync, sfumature, autenticazione e arresto/riavvio del servizio audio.
Non usa i dati personali né lo spazio IPC del server JACK desktop.

Restano da completare gli adapter degli editor GFX/Carla e POST FX, il routing
avanzato e i bridge audio dei dispositivi, la parità dei pannelli nativi e i
bundle delle tre architetture. I trasferimenti HTTP e i dialoghi nativi di
import/export sono implementati; il roundtrip HTTP è incluso nel test isolato.
Non installare questo runtime come sostituzione completa della versione stabile.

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
