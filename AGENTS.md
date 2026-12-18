# Installazione locale

- Installare gli aggiornamenti sul PC locale per impostazione predefinita, completando build e verifiche. Aggiornare Cornalba soltanto su richiesta esplicita.

# Aggiornamento Cornalba

- Host: `cornalba.yais.vpn`, accesso SSH come `localuser` con chiave e `sudo -n`.
- «Aggiorna Cornalba» significa installare il pacchetto `.deb` FX-Kit più recente già preparato e verificato in `dist/`.
- Trasferire il pacchetto in `/var/tmp`, confrontare SHA256 e installare con `sudo -n dpkg -i`; verificare versione installata e `fx-kit self-test` (dalla 1.0.71 il pacchetto è nativo, senza `fx-kit-engine.service`).
- Conservare registrazioni, scene, scalette, preset e configurazioni dell'utente.
- Non interrompere la VPN `openvpn@yais-cornalba.service`; confrontare stato, MainPID e indirizzo di `tun0` prima e dopo l'aggiornamento.

# Pacchetto unico — scelta permanente

- FX-Kit deve essere costruito, installato e distribuito con un solo pacchetto completo per piattaforma/architettura: `fx-kit-bundle_<versione>_amd64.deb` su questo PC.
- Il pacchetto unico include motore, interfaccia desktop e lanciatore Web. Non generare, installare o pubblicare nuovi pacchetti separati `fx-kit`, `fx-kit-gui` e `fx-kit-web`.
- Le release GitHub devono contenere soltanto il pacchetto completo e i relativi checksum; conservare le vecchie release senza modificarle.
- Questa scelta resta valida per tutti i futuri aggiornamenti, salvo una nuova richiesta esplicita dell’utente.

# Salvataggio GitHub

- Non caricare o aggiornare i pacchetti `.deb` su GitHub, salvo nuova richiesta esplicita. Salvare i sorgenti; mantenere i pacchetti per l’installazione in locale.
- Non allegare archivi ZIP dei sorgenti alle release.

# Repository GitHub — scelta del 18 dicembre 2026

- Come Fieldbus Toolkit: `somotechsrl/FX-Kit` è privato e contiene solo i sorgenti, senza release: su richiesta dell’utente le release sono state eliminate dopo averle copiate e verificate in FX-Kit-Releases. L’unico repository pubblico è `somotechsrl/FX-Kit-Releases` (ex FX-Kit-downloads, rinominato), con tutte le release e il sito GitHub Pages (`README.md`, `docs/index.html`, `docs/guida/`, `docs/manuali/`).
- Ogni nuova release si pubblica soltanto in FX-Kit-Releases: pacchetto completo per piattaforma, checksum e manuali in italiano e inglese (`manuale-fx-kit-X.Y.Z.pdf`, `fx-kit-manual-X.Y.Z-en.pdf`). Aggiornare insieme il sito: versione, guida e relative immagini, manuali.
- Il token `gh` di questo PC non può attivare le Pages: non ricreare il repository pubblico, che le ha già attive.

# Installer sul Desktop Windows

- Ogni volta che viene creato e verificato un nuovo MSI di FX-Kit, sostituire sul Desktop dell’utente Windows le copie precedenti dell’installer con il nuovo bundle. Usare il Desktop effettivo dell’utente, anche se reindirizzato, e verificare lo SHA256 della nuova copia prima di rimuovere i vecchi MSI di FX-Kit dal Desktop. Conservare i pacchetti in `dist/`.

# Test audio

- Eseguire i test JACK del runtime con `packaging/validate_audio_runtime.py`, che usa IPC privato e non monta i dati personali.
- Non avviare server JACK di prova in container con `--ipc host`: il loro spazio PID separato può far rimuovere i segmenti condivisi del server audio desktop ancora attivo.
- `--ipc host` resta necessario per l'applicazione normale che si collega al JACK condiviso; non usarlo per creare server di test.

# Pacchetto nativo amd64 — scelta permanente

- Dal 14 dicembre 2026, su richiesta dell'utente, il pacchetto amd64 è nativo: nessun dockerd privato (cancellava il `docker0` dell'host) e nessun container sul PC di destinazione. Binari in `/opt/fx-kit`, dipendenze dai pacchetti Ubuntu 24.04, servizi utente systemd `fx-kit-server`/`fx-kit-jack`/`fx-kit-bridge`.
- Docker resta solo strumento di build e dei test audio privati sul PC di sviluppo.

# Piattaforme supportate

- FX-Kit supporta Linux e Windows 11 x64. La build Windows usa il motore Rust condiviso e il bundle MSI unico. Non reintrodurre macOS salvo nuova richiesta esplicita.
- Conservare il percorso Linux AMD64 e le release storiche.
- Il percorso ARM64 è stato eliminato su richiesta dell'utente (14 dicembre 2026), perché troppo pesante: non produrre più bundle ARM64.
- Raspberry Pi 3 B+ con Raspberry Pi OS a 32 bit (Debian 13 Trixie) e NanoPi NEO H3 (512 MB) con Debian 13 Trixie usano lo stesso bundle ARMHF, con il motore headless condiviso: un unico pacchetto che contiene i profili di entrambe le schede.
