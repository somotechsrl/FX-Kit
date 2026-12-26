# FX-Kit per Windows 11 x64

L'MSI contiene il motore Rust condiviso, l'interfaccia Web, le risorse della
batteria, JACK2, QjackCtl, SooperLooper e Carla. Il lanciatore apre l'interfaccia
nella modalità app di Edge o nel browser predefinito.

Il profilo Windows usa le porte JACK per l'audio e WinMM per il controller
Chocolate, Zoom G Series e Pocket Master. Gli editor desktop specifici di
Linux e i rack POST non sono inclusi.

L'avvio automatico di JACK apre in stereo l'uscita predefinita di Windows,
preferendo WASAPI. Per attivare un ingresso, configura JACK in QjackCtl e
avvialo prima di FX-Kit.

## Editor per gli effetti

- [ToneLib Zoom](https://tonelib.net/downloads.html) è un editor gratuito da
  installare a parte. FX-Kit comunica via MIDI direttamente con la pedaliera
  Zoom. Se Windows segnala che la porta è occupata, chiudere l'altro editor
  prima di collegarla.
- [SonicMaster](https://github.com/Skyggedans/SonicMaster/releases) si installa
  a parte per modificare i preset di Pocket Master. FX-Kit usa il proprio
  collegamento MIDI alla pedaliera.
- [ToneLib GFX](https://tonelib.net/downloads.html) si installa e si attiva
  con il programma ufficiale. Alla conferma l'MSI propone di scaricarlo
  automaticamente e lo apre dopo il pulsante Fine. Se il VST3 è già presente,
  salta il download. Il pacchetto di FX-Kit non contiene il software o la
  licenza ToneLib. Il profilo **ToneLib GFX** carica tramite Carla il VST3
  installato in `C:\Program Files\Common Files\VST3`. **Apri editor**
  apre la finestra del plug-in. Se il VST3 manca, la barra di stato chiede
  di installarlo.
- Seleziona **Carla** negli effetti PRE e usa **Apri editor desktop** per
  aprire Carla Control. **Carica progetto…** e **Salva progetto…** gestiscono
  i file `.carxp` dall'interfaccia FX-Kit.

## Build e pacchetto

1. Compilare il motore con
   `cargo build --locked --release --target x86_64-pc-windows-gnu -p fx-kit-engine --features windows-launcher`.
2. Nel sistema Windows di build, preparare Cygwin x64, il JACK2 SDK e Rubber
   Band secondo la [guida SooperLooper](https://github.com/abarker/sooperlooper-mods/blob/main/windows/README.md).
   Usare `build-audio.sh <sorgenti> <sdk-jack> <destinazione>`. La cartella
   delle sorgenti contiene `sooperlooper-source.tar.gz`, `liblo.tar.gz` e
   `rubberband-3.3.0.tar.bz2`. Lo script verifica le sorgenti che ricompila
   e applica le patch condivise del looper.
3. Raccogliere le DLL di SooperLooper e il runtime JACK con
   `collect-audio.ps1`. Indicare in `JackClientDll` la libreria JACK x64
   ufficiale. Poi, sul PC di packaging, compilare quella corretta con
   `packaging/windows/build-jack-client.sh <jack-client>`: lo staging la
   sostituisce. Un client che si chiude non blocca più il server.
4. Sul PC di packaging, usare
   `python3 packaging/windows/stage.py --audio <audio> --engine <exe> --launcher <launcher-exe> --carla <Carla> --jack-client <jack-client> --destination <payload>`
   e poi `python3 packaging/windows/build_msi.py --payload <payload>`.
   Indicare la cartella `Carla` dell’archivio ufficiale Windows x64, estratta
   insieme a `Carla-Control` e `README.txt`. Il secondo
   comando usa `wixl` e `msibuild` e scrive l'MSI e il checksum in `dist/`.
5. In una VM Windows 11 senza JACK già attivo, verificare il payload con
   `tests/windows_audio_smoke.ps1 -Bundle <payload> -Probe <jack_signal_probe.exe>`.

Lo staging scarica anche le build ufficiali Windows x64 di libsndfile 1.2.2 e
libsamplerate 0.2.2 (SHA256 verificato, cache in `.cache-build/windows-native-audio`):
`sndfile.dll` e `samplerate.dll` servono al motore per importare ed esportare
l'audio dei loop in WAV, FLAC, OGG, Opus, MP3 e AIFF. Le copie Cygwin restano
riservate a SooperLooper.

Le sorgenti GPL del looper e le librerie ricompilate sono raccolte sotto
`licenses` nel payload. I pacchetti Cygwin presenti e le relative licenze
sono indicati in `licenses/cygwin`. JACK2 ufficiale è disponibile
presso il [progetto JACK](https://github.com/jackaudio/jack2); sorgenti e patch
della libreria client sono in `licenses`.
