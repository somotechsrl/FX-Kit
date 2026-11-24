# FX-Kit

Un'unica applicazione GTK per una performance con quattro loop indipendenti,
master, batteria, mixer MIDImix e controller effetti. La tendina Dispositivo
sceglie **Zoom**, **Pocket Master** oppure **Nessuno** (pannello **NO FX**).
La scelta viene conservata per l'avvio successivo.

Gli effetti sono letti e controllati direttamente via USB MIDI: elenco patch,
catena nell'ordine reale, selezione dell'effetto e On/Off con conferma del
dispositivo. Il pannello non modifica i parametri e non salva preset nella
memoria della pedaliera. SonicMaster si può usare come editor esterno nativo
per Pocket Master. Non è incluso nel bundle. ToneLib GFX, il vecchio editor
ToneLib Zoom, Guitar Lab, Wine e i componenti i386 non sono inclusi.

L'audio rimane locale: JACK, SooperLooper e GStreamer; nessun Web Audio.
Il selettore dispositivo riguarda il controllo effetti MIDI. La sorgente audio
si sceglie nel mixer: SOLO seleziona l'ingresso da registrare. La batteria viene
miscelata dopo i loop, senza essere registrata. Il ritorno FX-Kit e le uscite
dei loop sono esclusi dagli ingressi per evitare feedback.

## Chocolate

D cambia contesto; il titolo di ciascun pannello seleziona lo stesso contesto.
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
due righe da quattro: descrizione evidenziata, SOLO, volume e VU orizzontali.
Il controller effetti ha una catena centrata, linea di segnale e selettori
compatti, con master affiancato. Seguono quattro loop con i comandi in una
sola riga. A larghezze ridotte i componenti condivisi si dispongono su più righe.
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
24.04 pulito e non richiede editor proprietari o Wine.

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
