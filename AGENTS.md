# Aggiornamento Cornalba

- Host: `cornalba.yais.vpn`, accesso SSH come `localuser` con chiave e `sudo -n`.
- «Aggiorna Cornalba» significa installare il pacchetto `.deb` FX-Kit più recente già preparato e verificato in `dist/`.
- Trasferire il pacchetto in `/var/tmp`, confrontare SHA256 e installare con `sudo -n dpkg -i`; verificare versione installata, servizio `fx-kit-engine.service` e `fx-kit self-test`.
- Conservare registrazioni, scene, scalette, preset e configurazioni dell'utente.
- Non interrompere la VPN `openvpn@yais-cornalba.service`; confrontare stato, MainPID e indirizzo di `tun0` prima e dopo l'aggiornamento.
