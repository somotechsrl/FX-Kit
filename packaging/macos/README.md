# FX-Kit per macOS

Un unico pacchetto `.pkg` per Mac Intel con macOS 11 o successivo: motore Rust
condiviso, JACK2, SooperLooper, Carla, batteria e interfaccia Web. Installa
`FX-Kit.app` in Applicazioni e non richiede Homebrew né altri programmi.

## Installazione e uso

- Il pacchetto non è firmato con un certificato Apple. Al primo tentativo macOS
  lo blocca: apri **Impostazioni di Sistema → Privacy e sicurezza** e scegli
  **Apri comunque** (fino a macOS 14 basta Control-clic sul file e **Apri**).
- Apri **FX-Kit** da Applicazioni e consenti l’uso del microfono: serve per gli
  ingressi della scheda audio. L’interfaccia si apre nel browser; l’icona nel
  Dock la riapre e **Esci** ferma il motore.
- FX-Kit avvia JACK sulle schede predefinite del sistema. Per sceglierne altre
  usa **Schede audio**. Con due schede diverse JACK le unisce da solo.
- Pedaliere MIDI, Zoom G Series e Pocket Master usano CoreMIDI.
- L’effetto **Carla** carica i plug-in per Mac Intel installati nel sistema: LV2,
  VST2 e VST3 si aggiungono con **Aggiungi effetto**. Le Audio Unit non compaiono
  nell’elenco: si inseriscono con
  [Carla per macOS](https://github.com/falkTX/Carla/releases), si salva il
  progetto `.carxp` e lo si apre in FX-Kit con **Carica progetto…**. Parametri e
  finestre dei plug-in si aprono da FX-Kit; l’editor Carla Control non è incluso.
- Guitarix non fa parte di questa build.
- Impostazioni e registrazioni sono in `~/Library/Application Support/FX-Kit` e
  restano dopo la disinstallazione, che consiste nello spostare FX-Kit.app nel
  Cestino. Il registro del motore è `run/engine.log` in quella cartella.

Dal Terminale, `/Applications/FX-Kit.app/Contents/MacOS/FX-Kit self-test`
controlla il pacchetto installato.

## Build

Serve un Mac Intel con i Command Line Tools e Rust (`rustup`). `SOURCES.sha256`
elenca gli archivi dei sorgenti, da raccogliere in una cartella con quei nomi;
gli indirizzi dei progetti sono in `SOURCES.txt`.

1. Sul PC di packaging: `python3 packaging/macos/stage.py --sources <sorgenti> --destination <payload>`.
2. Sul Mac, compilare JACK, SooperLooper, Carla e le librerie:
   `packaging/macos/build-audio.sh <sorgenti> <audio>`.
3. Sul Mac, compilare il motore con
   `MACOSX_DEPLOYMENT_TARGET=11.0 cargo build --locked --release -p fx-kit-engine`.
   I test richiedono le librerie del punto 2:
   `DYLD_LIBRARY_PATH=<audio>/local/lib cargo test --locked -p fx-kit-engine`.
4. Sul Mac, creare app e pacchetto:
   `packaging/macos/build-pkg.sh <audio> <fx-kit-engine> <payload> <destinazione>`.

Lo script rende relativi i percorsi delle librerie, si ferma se ne resta una
esterna al pacchetto e firma l’app in modo locale (ad hoc).
