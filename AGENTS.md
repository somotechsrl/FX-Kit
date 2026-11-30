# Installazione locale

- Installare gli aggiornamenti sul PC locale per impostazione predefinita, completando build e verifiche. Aggiornare Cornalba soltanto su richiesta esplicita.

# Aggiornamento Cornalba

- Host: `cornalba.yais.vpn`, accesso SSH come `localuser` con chiave e `sudo -n`.
- «Aggiorna Cornalba» significa installare il pacchetto `.deb` FX-Kit più recente già preparato e verificato in `dist/`.
- Trasferire il pacchetto in `/var/tmp`, confrontare SHA256 e installare con `sudo -n dpkg -i`; verificare versione installata, servizio `fx-kit-engine.service` e `fx-kit self-test`.
- Conservare registrazioni, scene, scalette, preset e configurazioni dell'utente.
- Non interrompere la VPN `openvpn@yais-cornalba.service`; confrontare stato, MainPID e indirizzo di `tun0` prima e dopo l'aggiornamento.

# Salvataggio GitHub

- Non caricare o aggiornare i pacchetti `.deb` su GitHub, salvo nuova richiesta esplicita. Salvare i sorgenti; mantenere i pacchetti per l’installazione in locale.
- Non allegare archivi ZIP dei sorgenti alle release.

# Test audio

- Eseguire i test JACK del runtime con `packaging/validate_audio_runtime.py`, che usa IPC privato e non monta i dati personali.
- Non avviare server JACK di prova in container con `--ipc host`: il loro spazio PID separato può far rimuovere i segmenti condivisi del server audio desktop ancora attivo.
- `--ipc host` resta necessario per l'applicazione normale che si collega al JACK condiviso; non usarlo per creare server di test.
