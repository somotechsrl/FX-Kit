# TlZoom

Kit Linux per **pedaliere Zoom supportate da ToneLib Zoom**, tra cui G5n e G3n, derivato da Tonelib-kit. Integra **ToneLib Zoom**, SooperLooper stereo, batteria e controlli MIDImix in una finestra. I quattro moduli hanno riquadri indipendenti: Batteria verde acqua, MIDImix blu, ToneLib Zoom ambra e Looper viola. Titoli, bordi e spaziature usano lo stesso componente condiviso. ToneLib Zoom modifica gli effetti sulla pedaliera; l’elaborazione della chitarra avviene sulla G5n.

## Avvio

Installa [ToneLib Zoom per Linux](https://tonelib.net/downloads.html), poi:

```bash
./install-tonelib
./start-tonelib
```

Il collegamento **TlZoom** viene aggiunto al desktop e al menu applicazioni. Su questo PC le dipendenze e il collegamento sono già installati. Se necessario, `./stop-tonelib` chiude il kit. I comandi `start-tlzoom`, `stop-tlzoom` e `install-tlzoom` sono alias equivalenti.

Accendi la **pedaliera Zoom** e collegala via USB. ToneLib Zoom riconosce automaticamente i modelli supportati; non occorre selezionare il numero ALSA. L’intestazione mostra separatamente lo stato MIDI dell’editor e dell’audio USB. Se l’editor era aperto sul desktop, il launcher lo chiude normalmente e lo riapre nel contenitore, consentendogli di salvare le preferenze.

## Audio e controller

**Zoom viene usato soltanto per il controllo MIDI. Il kit non apre flussi audio USB sulla pedaliera**, né in ingresso né in uscita. Il valore predefinito `audio_source` in `config/kit.json` è `ardour`.

Il mixer integrato mostra le tracce di Ardour. Premi **PLAY** sulla traccia che deve alimentare il looper: viene riutilizzata la selezione esclusiva degli ingressi del kit originale, con gestione stereo/mono e protezione dal feedback. Senza un PLAY selezionato il looper non riceve audio. La traccia **FX-Kit** non può essere selezionata come sorgente.

```text
Ingresso scelto nel mixer Ardour → SooperLooper → FX-Kit in Ardour
                                           + batteria
Zoom USB → solo controllo MIDI degli effetti
```

Il segnale analogico della pedaliera deve arrivare alla scheda audio scelta in Ardour. Il kit segue le sorgenti già collegate agli ingressi della traccia selezionata; non usa l’uscita del master. Per evitare doppio monitoraggio, la selezione PLAY applica il mute alla traccia originale e ne ripristina lo stato precedente cambiando sorgente o chiudendo il kit.

Looper e batteria tornano alla traccia stereo **FX-Kit**. L’uscita d’ascolto è gestita da Ardour. La batteria viene sommata dopo il looper e non entra nelle registrazioni. JACK resta a **48.000 Hz**; nessun ricampionamento da/verso la USB Zoom è necessario.

Chocolate/SINCO usa D per cambiare contesto. Nel contesto Effetto: A breve
passa alla patch successiva (giù), A lungo alla precedente (su), B scorre gli
effetti reali in rotazione e C commuta On/Off. Nome della patch, effetto e stato
sono visibili sopra l’editor. Le patch si fermano agli estremi della lista;
la rotazione degli effetti salta slot vuoti e continuazioni. I comandi usano
MIDI USB e rileggono lo stato dalla Zoom, senza scrivere dump o patch complete.
Nei contesti dei looper restano REC/PLAY, DUB/UNDO, Stop/Restart e Clear. MIDImix mantiene fader, banchi e misuratori. I pedali Zoom e ToneLib Zoom gestiscono gli effetti hardware via MIDI.

## Dati e indipendenza

- La copia sorgente è autonoma e conserva la cronologia Git del progetto di origine; remote GitHub privato `somotechsrl/TlZoom-kit`.
- Servizi `tlzoom-*`, client `TLZoom_Looper`, porte OSC `19961`, stato e preferenze `tlzoom-kit` sono separati da Tonelib-kit.
- Il profilo nativo `~/.config/ToneLib Zoom/ToneLib Zoom.cfg` viene conservato. Non vengono importati preset o licenze GFX e non vengono scritte patch sulla pedaliera durante l’avvio.
- Chiudi gli altri kit prima di usare questo: i controller fisici sono condivisi.
- `./save-loop` conserva il loop in `state/`; `./save-config` esporta soltanto preferenze Zoom ripulite da token e percorsi personali.
- La chiusura ferma soltanto i servizi TlZoom-kit; JACK e i driver della workstation rimangono attivi.

Log: `log/avvio.log`, `log/gui.log`, `log/engine.log`, `log/g5n-audio.log`. Gli stati correnti si trovano sotto `$XDG_RUNTIME_DIR/jack-hooks-$UID/tlzoom-*.json`.

## Icona e verifiche

Icona dedicata: `tlzoom-icon.png`, con trasparenza, generata con lo strumento integrato imagegen. Prompt conservato in `packaging/icon-prompt.txt`.

```bash
python3 -m unittest discover -s tests -q
python3 -m unittest discover -s config/Jack/Drivers.d/tests -q
xvfb-run -a python3 tests/gui_bank_smoke.py
xvfb-run -a -s '-screen 0 1600x1000x24' python3 tests/gui_resize_smoke.py
```

Il pacchetto `.deb` contiene il runtime Ubuntu 22.04, il binario ufficiale ToneLib Zoom, WebKit, JACK, SooperLooper, i ponti Zita e la libreria batteria. Non richiede download dell’editor al primo avvio. Restano necessari il sistema desktop Linux amd64, systemd e le librerie di base dichiarate come dipendenze del pacchetto.

Gli indicatori Zoom e Chocolate diventano verdi quando il rispettivo collegamento MIDI è attivo. Il popup Zoom conferma che il suo audio USB è disattivato e mostra l’ingresso Ardour selezionato.

Il pulsante Check è rimosso. L’intestazione mostra anche lo stato di Chocolate/SINCO, verificando il collegamento ALSA al controller del kit. Il comando `check-pedals` resta disponibile per manutenzione manuale. Le attribuzioni delle librerie, della batteria e del codice ereditato sono in `NOTICE`, `LICENSES/` e `data/drums/`.

## Registrazione multitraccia sincronizzata

**A · Loop** è il pulsante in alto a destra di ogni SooperLooper, prima di **B · ↶** e **C · ×**, ed è **On per impostazione predefinita**. Con Sync attivo e batteria già in riproduzione, premi REC: la registrazione attende il prossimo inizio del giro sincronizzato senza ripetere l’intro né fermare o riavviare le altre tracce. Il riferimento è il loop più lungo in Play (altrimenti la frase della batteria). Una seconda pressione di REC o Stop annulla l’attesa senza interrompere la base. A batteria ferma viene eseguita l’intro normale; con Loop Off ogni nuovo REC Sync ripete l’intro. Con Sync Off il REC rimane libero. La scelta Loop viene conservata separatamente per ogni traccia.

## Cambio dispositivo durante la riproduzione

Il cambio di Dispositivo modifica i collegamenti audio mantenendo aperti i motori già avviati. Loop e batteria continuano a girare; JACK e i bridge zita non vengono riavviati. Tornando a un dispositivo già usato viene riutilizzato il suo motore, con le impostazioni correnti. Solo il dispositivo selezionato riceve l’ingresso e raggiunge il mix: quelli inattivi restano scollegati. I motori vengono liberati alla chiusura di FX-Kit; mantenerli pronti richiede memoria e risorse audio per i dispositivi usati nella sessione.

## Continuità degli indicatori grafici

Circoli, VU meter e tempi continuano ad aggiornarsi anche se il gestore grafico X11 perde una conferma di visualizzazione. Il disegno usa il clock locale di GTK senza attendere quella conferma. Questa impostazione riguarda soltanto le finestre dell’app: audio, JACK, bridge e registrazioni restano indipendenti.
