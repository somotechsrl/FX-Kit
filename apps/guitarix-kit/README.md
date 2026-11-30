# Guitarix

Kit nativo con Guitarix incorporato, batteria FX-Kit e due SooperLooper stereo
indipendenti. Usa i pannelli, la selezione ingressi MIDImix, il clock, Sync/intro,
Chocolate e il salvataggio delle sessioni condivisi con gli altri kit.

Avvio dal selettore FX-Kit o con `fx-kit guitarix-kit`. Il pacchetto autonomo
si avvia con `fx-kit-guitarix`.

Disposizione: Batteria e MIDImix in alto, Guitarix al centro, due looper in basso.
I rack di Guitarix sono affiancati, con selettore preset e senza una seconda finestra
esterna. La finestra conserva le dimensioni; l'area editor scorre quando lo spazio
è inferiore al minimo richiesto da Guitarix. X11 o XWayland sono necessari.

Selezionare l'ingresso Ardour tramite SOLO nel pannello MIDImix. Senza SOLO
Guitarix non riceve audio. Il suo ingresso mono riceve i canali selezionati;
le uscite stereo alimentano entrambi i looper in parallelo. Solo il primo
monitora il segnale diretto. Batteria e loop vengono sommati nella traccia
`FX-Kit` di Ardour; la batteria non entra nelle registrazioni. Senza Ardour,
il mix è inviato al JACK Source di PipeWire, se già disponibile.

Guitarix usa un client dedicato `FXKit_Guitarix`, con autocollegamento disabilitato.
Le sue impostazioni e i suoi banchi sono separati da Guitarix standalone:
`~/.local/share/fx-kit/guitarix-kit/kit/state/editor-config/guitarix/`.
La disposizione iniziale è definita nei parametri `editor_settings` di `apps.json`;
il pannello esteso dei banchi è inizialmente chiuso per lasciare spazio agli effetti.
le successive preferenze dell'utente vengono conservate. Chiudere il kit dalla
finestra principale per salvare editor e loop. Nessun ponte OSC o JSON-RPC.

Verifica isolata con editor reale e JACK dummy, senza hardware:

```sh
dbus-run-session -- xvfb-run -a -s '-screen 0 1920x1080x24' \
  /usr/bin/python3 tests/guitarix_embed_smoke.py
```

La prova richiede accesso al sequencer ALSA per le porte MIDI virtuali di
SooperLooper, ma esclude la scoperta e il collegamento dei controller fisici.
Il collaudo fisico di ingresso, latenza e pedaliera resta distinto.

## Registrazione multitraccia sincronizzata

**A · Loop** è il pulsante in alto a destra di ogni SooperLooper, prima di **B · ↶** e **C · ×**, ed è **On per impostazione predefinita**. Con Sync attivo e batteria già in riproduzione, premi REC: la registrazione attende il prossimo inizio del giro sincronizzato senza ripetere l’intro né fermare o riavviare le altre tracce. Il riferimento è il loop più lungo in Play (altrimenti la frase della batteria). Una seconda pressione di REC o Stop annulla l’attesa senza interrompere la base. A batteria ferma viene eseguita l’intro normale; con Loop Off ogni nuovo REC Sync ripete l’intro. Con Sync Off il REC rimane libero. La scelta Loop viene conservata separatamente per ogni traccia.

## Cambio dispositivo durante la riproduzione

Il cambio di Dispositivo modifica i collegamenti audio mantenendo aperti i motori già avviati. Loop e batteria continuano a girare; JACK e i bridge zita non vengono riavviati. Tornando a un dispositivo già usato viene riutilizzato il suo motore, con le impostazioni correnti. Solo il dispositivo selezionato riceve l’ingresso e raggiunge il mix: quelli inattivi restano scollegati. I motori vengono liberati alla chiusura di FX-Kit; mantenerli pronti richiede memoria e risorse audio per i dispositivi usati nella sessione.

## Continuità degli indicatori grafici

Circoli, VU meter e tempi continuano ad aggiornarsi anche se il gestore grafico X11 perde una conferma di visualizzazione. Il disegno usa il clock locale di GTK senza attendere quella conferma. Questa impostazione riguarda soltanto le finestre dell’app: audio, JACK, bridge e registrazioni restano indipendenti.
