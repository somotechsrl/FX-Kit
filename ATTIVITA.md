# Registro delle attività — FX-Kit

Registro delle attività svolte dagli agenti (Claude Code, Codex) in questo
progetto. Regole in `PlatformIO/AGENTS.md`, sezione «Registro delle attività
per progetto». Voci più recenti in alto, in forma estesa; nessun segreto.

## Voci

### 2026-12-18 — Windows 11: verifica MSI 1.0.85 e accesso localuser ripristinato

Su richiesta di installare il pacchetto Windows 11 è stato verificato via QGA
che sulla VM `windows11` FX-Kit 1.0.85 era già installato e che l’MSI sul
Desktop coincide con `dist/fx-kit-bundle_1.0.85_windows11-x64.msi` (SHA256
`e08e4600…c94207`); nessuna reinstallazione. L’utente ha poi segnalato di non
riuscire più ad accedere come `localuser`, nemmeno con il collegamento RDP:
la password dell’account locale era scaduta il 15/12/2026 alle 21:24 (criterio
predefinito di 42 giorni, eventi 4625 con SubStatus 0xC0000071). Impostato
`PasswordNeverExpires` sull’account senza cambiare la password; prova RDP con
la credenziale salvata riuscita (evento 4624 alle 09:25:31). L’accesso
automatico usa la stessa password e dovrebbe tornare a funzionare al prossimo
avvio: non verificato con un riavvio.

### 2026-12-16 — Creazione del registro

Registro creato in applicazione della regola generale «Registro delle attività
per progetto» richiesta dall’utente per tutti i progetti sotto PlatformIO.
Nessuna attività precedente riportata: lo storico anteriore è nella cronologia
git e negli AGENTS.md.
