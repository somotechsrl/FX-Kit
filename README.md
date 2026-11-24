# FX-Kit

Un'unica applicazione GTK per una performance con quattro loop indipendenti,
master, batteria, mixer MIDImix e controller effetti. La tendina Dispositivo
sceglie **Zoom**, **Pocket Master**, **Guitarix**, **ToneLib GFX** oppure
**Nessuno** (pannello **NO FX**). La scelta viene conservata per l'avvio successivo.

Patch, selezione effetti e On/Off si gestiscono dal pannello comune o da
Chocolate. Il nome della patch è evidenziato in alto a destra. Cliccando una
scheda si aprono i parametri della patch corrente: popup condiviso per i modelli
supportati di Zoom, Pocket Master e Guitarix; editor originale per ToneLib GFX.
Le modifiche vengono validate e rilette dal dispositivo. Il controller non invia
comandi di salvataggio dei preset alle pedaliere.

Il pulsante **Apri editor** incorpora in una finestra dedicata **ToneLib Zoom**,
**SonicMaster**, **Guitarix** o **ToneLib GFX**. Gli editor Linux sono inclusi nel
bundle; Wine e Guitar Lab sono esclusi. L'interfaccia nativa di Guitarix si
collega allo stesso motore audio del controller. Preset e impostazioni dei
motori software del kit sono isolati da quelli delle applicazioni esterne.

L'audio rimane locale: JACK, SooperLooper e GStreamer; nessun Web Audio.
Pocket Master usa il proprio ingresso USB a 44,1 kHz, adattato ai 48 kHz del
kit. SOLO nel mixer seleziona una sorgente manuale anche con Pocket Master;
disattivandolo torna l’USB automatico. Per Zoom e NO FX serve una sorgente SOLO.
Guitarix e ToneLib GFX elaborano la stessa sorgente prima dei loop. Non è
presente una seconda tendina audio. La batteria viene miscelata dopo i loop,
senza essere registrata. I ritorni del kit sono esclusi dagli ingressi.

## Chocolate

D breve avanti, lungo indietro; il titolo di ciascun pannello seleziona lo stesso contesto.
I comandi fuori dal contesto selezionato sono disabilitati.

| Contesto | A | B | C |
| --- | --- | --- | --- |
| Loop | REC/PLAY | DUB; lungo Undo | Stop/Restart; lungo Clear |
| Master | Play | Pause | Stop con Fade |
| Batteria | Start | Stop | Pause |
| Effetti | Patch successiva; lungo precedente | Effetto successivo in rotazione | On/Off |

Le pressioni lunghe durano 0,8 secondi. Il circolo del master segue il loop
registrato più lungo; senza loop usa l'avanzamento della batteria.

## Interfaccia

Batteria e mixer condividono la riga superiore. Il mixer mostra otto canali in
due righe da quattro: descrizione evidenziata, MUTE e SOLO, volume e VU orizzontali.
MUTE silenzia la traccia in Ardour e il suo ingresso nei looper; SOLO sceglie
la sorgente del kit. Il mute automatico del segnale diretto resta separato
dal comando MUTE e viene ripristinato quando si cambia sorgente o si chiude il kit.
Il controller effetti ha una catena centrata, linea di segnale e selettori
compatti, con master affiancato. Seguono quattro loop con i comandi in una
sola riga. A larghezze ridotte i componenti condivisi si dispongono su più righe.
La batteria raggruppa suono, ritmo e Sync, trasporto/Fade/volume, avanzamento.
Sync e SOLO condividono dimensioni e stile. L'icona è nell'intestazione.
La finestra segue l'altezza del contenuto e scorre su schermi più piccoli.
Le informazioni complete si aprono con i pulsanti «i». Gli esiti operativi
usano la barra di stato comune, con dimensioni stabili.

## Installazione e aggiornamenti

Il `.deb` include il motore container privato e il runtime Linux offline.
Non serve un'installazione Docker separata. I normali servizi desktop,
systemd e JACK sono integrati con la sessione locale. Avvio: `fx-kit` oppure
l'icona FX-Kit nel menu. Verifica dipendenze: `fx-kit self-test`.

Le registrazioni, i preset personali e le configurazioni rimangono dell'utente.
L'identificatore interno `tlzoom-kit` è conservato per riutilizzare i loop già
presenti in `~/.local/share/fx-kit/tlzoom-kit/kit`. La scelta dispositivo è in
`~/.config/fx-kit/device.json`.

## Sviluppo

Un solo motore comune in `runtime/`; le differenze fra dispositivi sono profili
espliciti e adapter MIDI. La sorgente del bundle è `apps/tlzoom-kit`; le altre
sorgenti storiche non vengono incluse nel pacchetto. La build parte da Ubuntu
24.04 pulito. Gli editor Linux locali si preparano da `.cache-build/vendor`
(ToneLib-GFX, SonicMaster e librerie del vecchio ToneLib Zoom); non servono Wine
o Guitar Lab. I binari dei produttori non entrano nel repository.

```bash
python3 packaging/prepare.py
docker build --network host -t fx-kit-runtime:$(cat VERSION) .cache-build/context
python3 packaging/build_deb.py
```

Il builder usa `FX_KIT_BUILD_ENGINE` per selezionare il daemon di build.
La documentazione PDF viene generata con `packaging/build_manual.py`.
Test unitari: `PYTHONPATH=runtime /usr/bin/python3 -m unittest discover -s tests`.
I test GTK e audio in `tests/` usano display e motori isolati.

## Icona

L'icona nuova è in `assets/icons/fx-kit.png`, con varianti per dock e menu.
Generata con imagegen integrato: pedaliera grafite, quattro footswitch con
accenti verde acqua, oro, corallo e grigio, onda luminosa a forma di infinito,
incisione FX, sfondo trasparente. Il prompt completo è in
`assets/icons/design.txt`.
