#!/usr/bin/env python3
"""Create the offline user guide, in Italian and English, as vector PDFs with embedded fonts.

The Italian text below is the source. English comes from packaging/manual_en.json,
keyed by the Italian text: a missing translation stops the build, so the two
manuals never drift apart."""
import json,sys
from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,PageBreak,Image
from reportlab.graphics.shapes import Drawing,Rect,Line,String,Polygon

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'packaging'))
VERSION=(ROOT/'VERSION').read_text().strip();APPS=json.loads((ROOT/'apps.json').read_text())
OUTPUTS={'it':ROOT/'docs/manuale-fx-kit.pdf','en':ROOT/'docs/fx-kit-manual-en.pdf'}
ENGLISH=json.loads((ROOT/'packaging/manual_en.json').read_text())
LANG='it';MISSING=[]
def T(text):
    """Translate one piece of manual text into the language being built."""
    if LANG=='it' or not any(c.isalpha() for c in text):return text
    if text not in ENGLISH:MISSING.append(text);return text
    return ENGLISH[text]
FONTS=Path('/usr/share/fonts/truetype/dejavu')
for name,file in (('Body','DejaVuSans.ttf'),('BodyBold','DejaVuSans-Bold.ttf'),('Mono','DejaVuSansMono.ttf')):
    pdfmetrics.registerFont(TTFont(name,str(FONTS/file)))
pdfmetrics.registerFontFamily('Body',normal='Body',bold='BodyBold',italic='Body',boldItalic='BodyBold')
NAVY=colors.HexColor('#193340');TEAL=colors.HexColor('#168e81');INK=colors.HexColor('#263845');GRAY=colors.HexColor('#637986')
PALE=colors.HexColor('#edf3f4');AMBER=colors.HexColor('#c79b39');RED=colors.HexColor('#cb6468')
WIDTH=174*mm
styles={
 'body':ParagraphStyle('Body',fontName='Body',fontSize=9.3,leading=14,textColor=INK,spaceAfter=7),
 'small':ParagraphStyle('Small',fontName='Body',fontSize=8,leading=11,textColor=GRAY,spaceAfter=5),
 'title':ParagraphStyle('Title',fontName='BodyBold',fontSize=24,leading=29,textColor=NAVY,spaceAfter=12),
 'sub':ParagraphStyle('Sub',fontName='BodyBold',fontSize=12,leading=17,textColor=TEAL,spaceBefore=9,spaceAfter=7),
 'eyebrow':ParagraphStyle('Eyebrow',fontName='BodyBold',fontSize=8,leading=12,textColor=TEAL,spaceAfter=6),
 'code':ParagraphStyle('Code',fontName='Mono',fontSize=8,leading=12,textColor=NAVY,backColor=PALE,borderPadding=7,spaceBefore=5,spaceAfter=12),
 'white':ParagraphStyle('White',fontName='BodyBold',fontSize=15,leading=20,textColor=colors.white),
}
story=[]
def p(text,style='body'):return Paragraph(text,styles[style])
def t(text,style='body'):return p(T(text),style)
def body(text):story.append(t(text))
def sub(text):story.append(t(text,'sub'))
def code(text):story.append(p(escape(text),'code'))
def section(number,title,lead):
    story.extend([PageBreak(),p(T('GUIDA OPERATIVA')+f' / {number:02d}','eyebrow'),t(title,'title'),t(lead)])
def box(title,text,color=TEAL):
    table=Table([[p('<b>'+T(title)+'</b><br/>'+T(text))]],colWidths=[WIDTH])
    table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),PALE),('BOX',(0,0),(-1,-1),.7,color),('LEFTPADDING',(0,0),(-1,-1),10),('RIGHTPADDING',(0,0),(-1,-1),10),('TOPPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),6)]))
    story.extend([table,Spacer(1,8)])
def table(headers,rows,widths):
    data=[[p('<b>'+T(h)+'</b>','small') for h in headers]]+[[t(str(c),'small') for c in row] for row in rows]
    item=Table(data,colWidths=widths,repeatRows=1,hAlign='LEFT')
    item.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#dce9ec')),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,PALE]),('LINEBELOW',(0,0),(-1,0),1,TEAL),('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7),('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),6)]))
    story.extend([item,Spacer(1,9)])
def diagram(labels,caption):
    d=Drawing(WIDTH,83);count=len(labels);gap=17;w=(WIDTH-gap*(count-1))/count
    for i,(title,detail) in enumerate(labels):
        x=i*(w+gap);d.add(Rect(x,25,w,51,rx=5,ry=5,fillColor=PALE,strokeColor=TEAL,strokeWidth=.8))
        d.add(String(x+8,57,title,fontName='BodyBold',fontSize=8.6,fillColor=NAVY))
        for j,line in enumerate(detail.split('|')):d.add(String(x+8,43-j*11,line,fontName='Body',fontSize=7.7,fillColor=INK))
        if i<count-1:
            a=x+w+3;b=x+w+gap-3;d.add(Line(a,50,b,50,strokeColor=TEAL,strokeWidth=1.4));d.add(Polygon([b-4,53,b,50,b-4,47],fillColor=TEAL,strokeColor=TEAL))
    story.extend([d,p(caption,'small'),Spacer(1,5)])
def header(canvas,doc):
    canvas.saveState();w,h=doc.pagesize
    canvas.setFillColor(NAVY);canvas.rect(0,h-14*mm,w,14*mm,stroke=0,fill=1)
    canvas.setFont('BodyBold',9);canvas.setFillColor(colors.white);canvas.drawString(18*mm,h-9*mm,'FX-Kit  /  '+T('Manuale d’uso'))
    canvas.setFont('Body',8);canvas.drawRightString(w-18*mm,h-9*mm,T('Controller unificato offline'))
    canvas.setStrokeColor(colors.HexColor('#cfdcdf'));canvas.line(18*mm,15*mm,w-18*mm,15*mm)
    canvas.setFillColor(GRAY);canvas.setFont('Body',7);canvas.drawString(18*mm,10*mm,f'FX-Kit {VERSION} · '+T('Italiano'))
    canvas.drawRightString(w-18*mm,10*mm,str(doc.page));canvas.restoreState()

IMAGES={'it':ROOT/'docs/guida/immagini','en':ROOT/'docs/guida/images-en'}
def content():
    story.extend([Spacer(1,8*mm),Image(str(ROOT/'assets/icons/fx-kit-256.png'),width=40*mm,height=40*mm),p('FX-Kit','title'),t('Zoom, Pocket Master, Guitarix, ToneLib GFX e Carla.','sub')])
    body('Quattro loop indipendenti, batteria, master e mixer condividono l’interfaccia. Il controller comunica via USB MIDI con le pedaliere e con i motori software locali. Audio e MIDI rimangono sul PC.')
    body('L’interfaccia compatta dispone POST FX tra ciclo e volume nei loop e nella batteria. Il Master mostra il cerchio in basso a sinistra e Fade in basso a destra. Chocolate presenta quattro gruppi incorniciati A, B, C e D, con una sola lettera in un badge circolare colorato, Breve sopra e Lungo sotto. I messaggi standard condividono con la connessione la riga inferiore del riquadro Chocolate: due righe stabili, scorrimento interno, nessuna sovrapposizione ai loop e nessuno spostamento dei controlli. La finestra desktop adatta l’altezza iniziale ai contenuti. Gli editor Xephyr usano una finestra protetta senza pulsante di chiusura: le richieste di chiusura la riducono a icona senza arrestare l’effetto.')
    sub('Avvio su Linux AMD64')
    code('sudo apt install ./fx-kit-bundle_'+VERSION+'_amd64.deb')
    body('Apri FX-Kit GUI oppure FX-Kit Web dal menu. I comandi sono fx-kit-gui e fx-kit-web; fx-kit conserva l’avvio originale. Il pacchetto unico installa il motore nativo con SooperLooper e Carla: non occorre installare Docker o Wine. GUI e browser possono controllare contemporaneamente lo stesso motore. Collega Chocolate e la pedaliera desiderata.')
    body('FX-Kit GUI apre una finestra desktop e FX-Kit Web apre il browser. Entrambi controllano lo stesso motore locale su 127.0.0.1:17890. Gli editor originali si aprono sul desktop. Chiudendo una finestra o una scheda il motore continua a suonare. Il pulsante Motore, prima di Routings, arresta o riavvia l’audio per entrambi i client. A motore fermo, i controlli audio sono disabilitati. Se all’avvio un loop non riesce ad agganciarsi a JACK, per esempio durante un rallentamento momentaneo dell’audio, il motore lo riavvia da solo con la sua sessione fino a tre volte e lo segnala nella barra di stato. Se all’accensione il server JACK è fermo, per esempio perché è stato arrestato da QjackCtl mentre il motore era spento, FX-Kit lo riavvia da solo con la configurazione standard di JACK (quella impostata con QjackCtl) e mostra l’avanzamento nella barra di stato.')
    sub('Avvio su Windows 11 x64')
    code('fx-kit-bundle_'+VERSION+'_windows11-x64.msi')
    body('Installa il bundle e apri <b>FX-Kit per Windows 11</b> dal menu Start. Il lanciatore apre l’interfaccia nel browser senza mostrare la console. Il bundle include JACK, SooperLooper e Carla. Dal menu Start puoi aprire <b>FX-Kit - Configura JACK</b> per scegliere il dispositivo audio e <b>FX-Kit - Plug-in audio</b> per preparare i progetti Carla. Gli effetti POST sono disponibili su Linux desktop.')
    sub('Dispositivo effetti')
    table(['SCELTA','COMPORTAMENTO'],[('Nessuno (bypass)','Primo della lista: l’ingresso raggiunge loop e monitor senza effetti PRE.'),('ToneLib Zoom','Legge patch, catena effetti e On/Off tramite USB MIDI. Salva patch memorizza la patch corrente al suo posto nella Zoom.'),('Pocket Master','Stesso pannello e stessi comandi, con i nomi delle 100 patch e dei nove moduli. Salva patch scrive solo le patch user P01–P50.'),('Guitarix','Motore locale senza GUI, controller condiviso e editor originale opzionale.'),('ToneLib GFX','Carla carica il VST3 installato. Apri editor apre la finestra del plug-in.'),('Carla','Rack stereo locale. Aggiungi e configura i plugin nell’editor nativo. B seleziona il plugin e C lo attiva o disattiva.')],[40*mm,134*mm])
    body('Ogni ingresso acceso nei Routings ha i propri effetti PRE e una scheda nel pannello Ingresso, intitolata con il nome dell’ingresso e rinominabile. Suona solo l’ingresso selezionato, gli altri restano muti; la scheda selezionata riceve anche i comandi del pannello e del Chocolate. On/Off spegne gli effetti di Guitarix, Carla e ToneLib GFX: l’ingresso passa diretto e il processore si ferma, conservando il dispositivo. ToneLib Zoom e Pocket Master si scelgono su qualsiasi ingresso, qualunque sia la sorgente audio; gli ingressi che li scelgono condividono lo stesso collegamento MIDI, tramite a2jmidid avviato da FX-Kit. Senza effetto attivo il pannello mostra l’ingresso con «Bypass». Un ingresso spento conserva le impostazioni e non usa né CPU né memoria. Una porta fisica appartiene a un solo ingresso acceso: accendere una coppia stereo spegne gli ingressi singoli che la usano. La tendina conserva la scelta per ingresso. Routings mantiene una sola destinazione di uscita. Le coppie stereo di uscita restano una singola scelta. Disattivando un ingresso o un’uscita si interrompe il relativo percorso audio. Guitarix, Carla e ToneLib GFX elaborano la stessa sorgente prima dei loop. Il cambio attende il completamento della comunicazione in corso e scarta i comandi pendenti del dispositivo precedente. Il clic su una scheda apre i parametri disponibili, con limiti validati e conferma dei valori. Il controller non invia comandi di salvataggio dei preset alle pedaliere.')
    box('Editor degli effetti','Apri editor apre Guitarix, Carla o la finestra del VST3 ToneLib GFX. Installa e attiva ToneLib GFX con il programma ufficiale. Gli editor ToneLib Zoom e SonicMaster si possono avviare come applicazioni separate.')
    section(1,'Suonare con Chocolate','D breve avanti, lungo indietro; anche il titolo di ciascun pannello lo seleziona. Il pannello attivo ha la cornice verde acqua e uno sfondo leggermente tinto dello stesso colore. I comandi Chocolate si trovano soltanto nella barra inferiore sempre visibile, con pulsanti distinti per pressione breve e lunga e il nome del contesto selezionato.')
    table(['CONTESTO','A','B','C'],[('Loop','REC/PLAY; lungo Clear','DUB; lungo Undo','Pause On/Off; lungo Stop con fade'),('Master','Play','Sync On/Off','Pause On/Off; lungo Stop con fade'),('Batteria','Start','Sync On/Off; lungo Fill','Pause On/Off; lungo Stop con fade'),('Ingresso','Ingresso successivo; lungo Patch successiva, a rotazione','Effetto successivo; lungo precedente','On/Off'),('Routings','Ingresso successivo; lungo precedente','PLAY On/Off','—')],[28*mm,48*mm,49*mm,49*mm])
    body('Una pressione lunga dura 0,8 secondi. Nei loop Undo e Clear sostituiscono il comando breve. A sul primo loop vuoto registra; la pressione successiva conclude la registrazione e avvia il loop. I loop mantengono durate indipendenti. Clear cancella il loop all’istante, senza sfumatura, e interrompe anche uno Stop con fade in corso.')
    sub('Master')
    body('Play agisce sui loop e riparte dalla battuta anche durante la pausa. Pause On/Off (C breve) sospende e riprende dallo stesso punto, all’istante; Stop con fade (C lungo) rispetta il Fade impostato in basso a destra nel Master Loop Control. Il circolo del master segue posizione e durata della registrazione più lunga; senza registrazioni usa l’avanzamento della batteria.')
    sub('Pan L/R e PFX')
    body('Ogni loop dispone di Pan L/R prima del volume. C conserva lo stereo originale; L e R spostano i due canali verso il lato scelto. Durante il trascinamento il knob scatta al centro quando gli si avvicina. Un doppio clic ripristina C; frecce e rotella sul knob selezionato permettono regolazioni fini. Il pan agisce sul suono riprodotto e viene conservato nelle sessioni e nelle scene. Il pulsante PFX apre gli effetti POST quando sono accesi; si accendono nei Routings o con il Chocolate.')
    sub('Parametri e finestre')
    body('Premi il nome di un effetto per aprire il modale con manopole, interruttori e selettori in tempo reale. Non serve Applica. Trascina le manopole, usa Maiusc per la regolazione fine oppure frecce, Pagina su/giù e valore numerico. Chiudi mantiene i valori già inviati. Carla usa gli stessi controlli; ToneLib GFX mantiene il proprio editor. Routings e gli editor desktop restano indipendenti; le altre sottofinestre sono modali. Quando ToneLib Zoom è aperto, FX-Kit rilascia il controllo MIDI del pedale per consentire la lettura dei preset. Chiudi l’editor per riprendere i controlli diretti. Tutte le manopole di FX-Kit si regolano anche con la rotella del mouse, senza cliccarle: basta il puntatore sopra; con Maiusc il passo è fine.')
    for filename,width,height in [('panoramica.jpg',174,95.12),('parametri.jpg',174,84)]:
        picture=Image(str(IMAGES[LANG]/filename));picture.drawWidth=width*mm;picture.drawHeight=picture.imageHeight/picture.imageWidth*picture.drawWidth
        story.extend([Spacer(1,3*mm),picture,Spacer(1,3*mm)])
    sub('Loop salvati')
    body('Nel Master Loop Control i comandi sono allineati a sinistra: Nuovo, Carica, Salva, Elimina, Importa, Esporta. Nuovo chiede conferma, azzera tutte le tracce correnti e svuota il nome. I loop salvati restano disponibili. Lo stesso nome sovrascrive quella voce; un nome diverso crea un nuovo salvataggio. Sono conservate fino a sei tracce WAV, le sessioni SooperLooper, le impostazioni della batteria e degli effetti PRE supportati. Concludi REC, DUB e sfumature prima di salvare e ferma il Master prima di caricare. Il caricamento verifica i WAV e conserva una copia di recupero. Esporta chiede cartella e nome, proponendo il nome della scena, e crea un archivio .fxloop della voce salvata selezionata, con audio e impostazioni. Importa aggiunge una voce alla libreria senza cambiare l’audio corrente e usa un suffisso numerico se il nome esiste già. Premi Carica per usarla. I dati sono in state/performances. Scalette e integrazione MIDImix sono state rimosse; i dati precedenti restano sul disco.')
    sub('Importare ed esportare')
    body('Esporta usa la voce già salvata: premi Salva prima di esportare nuove modifiche. Nella GUI si apre la finestra di salvataggio, con cartella selezionabile e nome proposto dal titolo della scena; puoi cambiarlo prima della conferma. Nei browser che lo supportano viene usato il selettore di destinazione del browser. Il file ha estensione .fxloop. Importa aggiunge la scena senza interrompere l’audio; scegli Carica per applicarla, dopo aver fermato il Master.')
    table(['CONTENUTO','ARCHIVIO .fxloop'],[('Audio e sessioni','Fino a sei loop WAV e relative sessioni SooperLooper, compresi i livelli dei singoli loop.'),('Batteria','Impostazioni del groove e del trasporto.'),('Effetti PRE','Per ogni ingresso: dispositivo, impostazioni supportate e progetto Carla.'),('Esclusioni','Routings, ingressi e uscite, livelli del mixer e rack POST FX.')],[40*mm,134*mm])
    body('L’archivio non è una copia completa dell’installazione. Plugin e risorse esterne dei progetti Carla devono essere presenti sul PC di destinazione. Le pedaliere richiedono modelli compatibili; per ToneLib GFX salva i parametri nell’editor nativo. Le scene precedenti a quattro loop restano compatibili: caricandole, Loop 5 e Loop 6 vengono svuotati. L’importazione non sovrascrive una voce esistente: aggiunge un suffisso numerico al nome.')
    sub('Audio dei loop')
    body('Il pannello Audio loop, a destra della barra Chocolate e separato dai suoi comandi, importa ed esporta solo l’audio di un loop, senza scene né impostazioni. Il selettore Loop segue il pannello selezionato e si può cambiare a mano; il formato scelto viene ricordato.')
    table(['COMANDO','COMPORTAMENTO'],[('Importa loop','WAV, FLAC, OGG Vorbis, Opus, MP3 o AIFF, convertiti alla frequenza di JACK. Con Sync attivo l’audio viene troncato a battute intere, come una registrazione REC Sync; se all’ultima battuta manca meno del 5% viene completata con silenzio. Senza Sync conserva la durata originale. Il loop deve essere fermo o vuoto e resta in pausa, pronto per REC/PLAY.'),('Esporta loop','Salva l’audio del loop in WAV o FLAC a 24 bit, OGG Vorbis, Opus, MP3 o AIFF. Concludi prima REC, DUB e sfumature.')],[40*mm,134*mm])
    sub('Continuità degli indicatori grafici')
    body('Circoli, VU meter e tempi continuano ad aggiornarsi anche se il gestore grafico X11 perde una conferma di visualizzazione. Il disegno usa il clock locale di GTK senza attendere quella conferma. Questa impostazione riguarda soltanto le finestre dell’app: audio, JACK, bridge e registrazioni restano indipendenti.')
    sub('Cambio dispositivo mentre suoni')
    body('Il cambio di Dispositivo chiude il motore effetti precedente e avvia quello scelto, per risparmiare memoria e CPU. Loop e batteria continuano a girare; JACK e i bridge zita non vengono riavviati. Restano attive soltanto le istanze degli effetti accesi: un ingresso spento o con PRE su Off e un POST FX spento non avviano alcun motore né stadio di volume.')
    sub('REC multitraccia: Loop')
    body('<b>REC/PLAY</b> registra un loop vuoto e chiude REC se è già in corso. Se esiste già una registrazione, con Sync attivo riavvia PLAY dall’inizio al prossimo inizio del giro sincronizzato (il loop più lungo in Play, altrimenti la frase della batteria); con Sync disattivato riparte immediatamente. Durante l’attesa il cerchio del loop è giallo, lampeggia e mostra il conto alla rovescia dei battiti che mancano alla ripartenza (<b>WAIT</b> finché la batteria non è pronta); l’attesa di un REC su loop vuoto resta rossa e mostra lo stesso conto alla rovescia (<b>REC</b> finché la batteria non è pronta). Per registrare una nuova base, cancella prima il loop con Clear.')
    body('Con Sync attivo e batteria già in riproduzione, REC su un loop vuoto attende sempre il prossimo inizio del giro sincronizzato, senza ripetere l’intro né fermare o riavviare le altre tracce. Il riferimento è il loop più lungo in Play (altrimenti la frase della batteria). Una seconda pressione di REC o Stop annulla l’attesa senza interrompere la base. Solo a batteria ferma REC avvia la batteria con l’intro normale. Con Sync Off il REC rimane libero. Dalla 4.0.0 non esiste più l’opzione Loop Restart per traccia.')
    sub('Batteria e Sync')
    body('Scegli kit, genere, groove, BPM, battute, intro e fill. Sync, nel Master Loop Control, collega il trasporto dei loop alla batteria: i loop già in Play si riallineano sul primo beat dopo l’intro; quelli in pausa restano in pausa. Con Sync disattivato i trasporti sono indipendenti. La batteria viene miscelata dopo i loop e non entra nella registrazione. L’avvio attende il collegamento di entrambi i canali audio prima di far partire l’intro, preservando il primo click.')
    body('La riga superiore contiene Batteria e Master Loop Control, con altezze uniformi e ridisposizione automatica. Batteria mostra Kit, Genere e Groove sulla prima riga; BPM, Battute, Intro e Fill sulla seconda. Batteria e SooperLooper mostrano il cerchio di esecuzione in basso a sinistra, POST FX al centro e volume a destra. Nel Master il cerchio è in basso a sinistra; Sync e Fade sono in basso a destra; il trasporto è nella barra Chocolate. Le selezioni di ingresso e uscita sono nell’albero di Routings, con spunta e verde per le porte attive. Effetti occupa una riga propria, sopra i sei loop, affiancati sulla stessa riga da 1200 px di larghezza. I comandi Chocolate degli effetti, dei loop, del Master e della batteria sono soltanto nella barra inferiore. Le schede effetti mostrano nome e pulsante On/Off, utilizzabile con mouse, tastiera e touch anche quando è selezionato un altro pannello, e scorrono per righe intere. Tempi nelle intestazioni; Undo e Cancella nella barra Chocolate. L’header contiene Motore, Routings, Tuner, lingua, contatore battuta/beat e connessione FX. La barra inferiore Chocolate raccoglie i comandi e gli esiti operativi, con lo stato di collegamento Chocolate in basso a destra. Il contatore mostra battuta corrente/totale. Routings apre una finestra indipendente, ridimensionabile e massimizzabile con i soli flussi audio da sinistra a destra: entrate a sinistra, uscite a destra, batteria compresa. I blocchi hanno ordine, posizione e dimensioni stabili: i cambi di connessione aggiornano soltanto i connettori e gli indicatori. Batteria è sotto Effetti nella stessa colonna. Le uscite mostrano soltanto il nome JACK. Mostra tutti gli ingressi fisici, anche inutilizzati, e soltanto collegamenti reali; i canali stereo sono raggruppati e le linee ortogonali, con angoli smussati, si diramano verso le destinazioni. Il popup accordatore legge il segnale pulito dell’ingresso selezionato prima degli effetti; mostra nota, frequenza e scarto in cent, con riferimento A4 a 440 Hz. Chiudendo il popup termina l’acquisizione. Senza PLAY non entra alcun segnale.')
    section(2,'Mixer, collegamenti e dati','PLAY accende un ingresso del kit con i propri effetti PRE; se ne possono accendere più di uno. Senza PLAY nessun ingresso entra nel kit, anche con Pocket Master. Non è presente una seconda tendina audio.')
    sub('Routings: entrate e uscite')
    body('Apri Routings dall’header. A breve evidenzia la sorgente successiva, A lungo la precedente, tra gli ingressi disponibili. Lo scorrimento non cambia l’audio; B attiva o disattiva PLAY sulla sorgente evidenziata. D continua a cambiare pannello.')
    body('Le entrate selezionabili sono porte di cattura JACK. Le uscite selezionabili sono porte fisiche, il ponte audio del PC e la traccia di ritorno FX-Kit di Ardour. Clic, touch o tastiera accendono gli ingressi, anche più di uno, e una sola uscita; spunta e verde identificano le porte attive. Accanto a ogni ingresso acceso c’è il suo nodo PRE con On/Off e M. La scelta dell’uscita sposta loop e batteria, mantenendo lo stereo. Le uscite di Ardour e degli effetti sono escluse. Solo la traccia FX-Kit riceve esclusivamente il ritorno del kit; le connessioni JACK delle altre tracce, inclusi gli ingressi USB, restano gestite dall’utente. Non serve il controllo OSC o l’integrazione MIDImix. La barra Chocolate inferiore segue il contesto selezionato e mostra tutte le azioni brevi e lunghe.')
    body('In Routings, L↔R scambia i canali di una singola uscita stereo. Serve ad allineare sinistra e destra nell’ascolto quando la destinazione li presenta invertiti. La scelta è conservata per quell’uscita, senza modificare il pan dei loop, le registrazioni o le altre destinazioni.')
    sub('Senza Ardour')
    body('Routings mostra nodi selezionabili anche per porte non collegate; gli ingressi si accendono in modo indipendente, l’uscita è una sola. La scelta resta conservata e non viene sostituita se una sorgente si scollega. Anche l’USB di Pocket Master richiede una selezione esplicita; senza ingresso selezionato il kit non riceve audio. La destinazione scelta resta conservata; se scompare, il kit attende il suo ritorno. Prima di una scelta esplicita viene mantenuta la destinazione precedente su Ardour o sul PC. JACK resta il motore interno: si riusa il server attivo, oppure si avvia quello interno con un ponte verso PipeWire (anche attraverso il servizio Pulse compatibile) o ALSA. Ardour non viene avviato automaticamente.')
    body('Ogni uscita di Routings dispone di VU stereo dopo il volume e di un livello indipendente, memorizzato per quella destinazione. Il minimo silenzia il mix finale del kit e 0 dB mantiene il livello originale. Il volume non cambia i WAV registrati. La selezione resta esclusiva e i nodi non si spostano al cambio di collegamento. Tutti i cerchi di esecuzione sono uguali, in basso a sinistra nei rispettivi pannelli. Anche Monitor, ogni loop e la Batteria hanno nel proprio box la manopola volume con indicatore di livello; per loop e batteria è la stessa del pannello principale. Il volume del Monitor, da silenzio a +6 dB, regola solo l’ascolto diretto degli ingressi e viene conservato.')
    body('La finestra Routings prende da sola le dimensioni della vista: nello Schema l’altezza delle box, nella Matrice JACK la misura delle celle standard, entro lo schermo; si riadatta solo quando il contenuto cambia. Nella Matrice JACK le coppie stereo sono unite in una sola riga o colonna: Separa divide una coppia nei suoi canali e Stereo la unisce di nuovo. La scelta resta memorizzata nella finestra. Si possono collegare anche le schede non ancora aperte: FX-Kit apre il loro ponte e completa il collegamento appena le porte sono pronte, di solito in un paio di secondi, e lo tiene aperto finché il collegamento resta.')
    sub('Schede audio e parametri JACK')
    body('FX-Kit rileva da solo le schede audio USB e le uscite HDMI con un monitor collegato, anche quando vengono collegate durante la sessione, e apre i relativi ponti JACK (zita-a2j e zita-j2a): gli ingressi sono sempre disponibili, le uscite si aprono quando le scegli in Routings. In Routings ogni scheda compare con il suo nome fisico breve. Non servono script o driver personalizzati.')
    body('I parametri del server JACK, cioè frequenza di campionamento, dimensione del buffer (frame per periodo) e driver, non si impostano in FX-Kit: vanno configurati con gli strumenti di JACK, ad esempio QjackCtl, e restano salvati nella configurazione di JACK. FX-Kit li legge e li mostra nell’intestazione; i ponti seguono la frequenza di JACK e ricampionano le schede che non la supportano. Su Windows FX-Kit avvia JACK in duplex sui dispositivi audio predefiniti di Windows e lo riavvia quando cambiano. Se una scheda appena collegata non è ancora pronta, JACK parte con la sola uscita e FX-Kit ritenta il duplex fino a tre volte. Il JACK per Windows apre una sola scheda di ingresso e una di uscita alla volta.')
    body('Ogni effetto PRE e ogni POST FX ha un volume dopo l’effetto, con indicatore di livello, nel pannello Ingresso e nei rispettivi blocchi di Routings; il volume POST FX agisce quando il POST FX è acceso. In Routings tutti i blocchi hanno la stessa dimensione e lo schema si adatta alla finestra, senza scorrimento.')
    sub('Sessione Carla')
    body('Il pannello mostra i plug-in del rack. B seleziona il successivo e C applica On/Off. FX-Kit salva il rack nella cartella dati e lo riapre all’avvio. Su Windows <b>Apri editor desktop</b> apre Carla Control per modificare i parametri del rack caricato. Usa <b>Carica progetto…</b> e <b>Salva progetto…</b> per scambiare i progetti .carxp.')
    body('I plug-in LV2 che caricano un file, come il modello di <b>Neural Amp Modeler</b>, mostrano nel pannello parametri il nome del parametro, l’elenco della libreria e <b>Importa</b>. Importa copia il file scelto nella libreria del kit (state/plugin-files) e lo carica subito; funziona anche dal browser. Il pannello mostra il file attivo anche se scelto dalla GUI nativa. Vale anche su Windows, dove il bundle LV2 di Neural Amp Modeler non ha una GUI nativa e il modello si sceglie solo da qui.')
    body('Su Linux il runtime usa le cartelle dei plug-in del PC montate in sola lettura. Su Windows installa i plug-in x64 dai produttori e usa Add New e Refresh nell’applicazione Carla completa per creare il rack. Un progetto .carxp richiama i plug-in per formato e identificatore. Per trasferirlo da Linux a Windows installa le versioni Windows corrispondenti e usa Routings per scegliere le porte audio del PC di destinazione.')
    sub('Disposizione')
    body('Batteria e Master occupano la riga superiore. Il nome patch è evidenziato in alto a destra. L’icona è nell’intestazione. L’header riquadrato contiene Motore, Routings, Tuner, lingua, contatore e connessione FX sotto il titolo FX-Kit. La barra inferiore riquadrata ha il titolo Chocolate, il contesto selezionato, tutti i comandi e lo stato di connessione Chocolate in basso a destra, senza linee di separazione. La batteria raggruppa suono, ritmo/Sync, cerchio di esecuzione, PFX e volume. Fade appartiene al Master; i comandi di trasporto sono nella barra Chocolate. La finestra segue l’altezza dei contenuti; su schermi piccoli compare lo scorrimento. Il Master è accanto alla Batteria; gli effetti occupano una riga propria. Seguono quattro schede Loop 1…4 sulla stessa riga desktop. A larghezze ridotte i componenti condivisi si dispongono su più righe. Gli esiti operativi di tutti i pannelli, compresi i loop salvati, sono nella barra di stato generale in fondo alla finestra, sempre visibile e con dimensioni stabili.')
    sub('Scegliere la pedaliera e Learn')
    body('Il selettore Pedaliera, nell’intestazione della barra inferiore, sceglie il dispositivo MIDI usato per A, B, C e D. Automatica usa il Chocolate con A–D = CC80–83. Con un altro dispositivo, per esempio MeloAudio Tone Shifter Mega (TSMEGA), apri Learn: premi Learn accanto alla lettera, poi il tasto sulla pedaliera entro 15 secondi. Sono riconosciuti Control Change, Program Change e note; un messaggio già assegnato a un’altra lettera viene spostato. Il Program Change non segnala il rilascio: per quei tasti è disponibile solo la pressione breve, mentre CC e note consentono anche quella lunga. La mappa è salvata per ogni dispositivo in device.json; Mappa predefinita torna a CC80–83. Il contesto e la legenda restano quelli del Chocolate. Per le pedaliere con più tasti che non segnalano il rilascio, come il Tone Shifter Mega con i Program Change, le righe A lungo … D lungo assegnano a un tasto libero la funzione lunga della lettera (per esempio Fill, Stop con fade o contesto precedente).')
    sub('Programmare il Chocolate')
    body('Programma e Ripristina sono nell’intestazione della barra Chocolate. Programma scrive nel Chocolate USB standard (SINCO, modalità U) il profilo FX-Kit: modo Custom CC, canale 1, A–D = CC80–83 momentanei. Prima di scrivere legge e salva le impostazioni attuali in state/chocolate; la prima copia resta come originale. Ogni campo viene verificato con una rilettura. Ripristina riscrive le impostazioni originali. Durante la programmazione i tasti sono ignorati; Chocolate Plus e Bluetooth non sono supportati.')
    sub('Dati personali e verifica')
    body('Gli aggiornamenti conservano registrazioni, configurazioni e preset personali. L’identificatore interno tlzoom-kit rimane per riutilizzare i dati già esistenti. La scelta dispositivo è conservata separatamente.')
    code('~/.local/share/fx-kit/tlzoom-kit/kit')
    code('~/.config/fx-kit/device.json')
    code('fx-kit self-test')
    body('Il test verifica librerie, sorgenti, banchi batteria e dipendenze senza aprire l’hardware. Per i problemi USB controlla lo stato FX nell’header e lo stato Chocolate nella barra inferiore e collega una sola unità del dispositivo selezionato.')

for LANG,OUT in OUTPUTS.items():
    story=[];content()
    if MISSING:
        raise SystemExit('Missing English text in packaging/manual_en.json:\n'+'\n'.join(dict.fromkeys(MISSING)))
    OUT.parent.mkdir(parents=True,exist_ok=True)
    SimpleDocTemplate(str(OUT),pagesize=(210*mm,297*mm),leftMargin=18*mm,rightMargin=18*mm,topMargin=24*mm,bottomMargin=22*mm,title='FX-Kit '+VERSION,author='Somotech',lang=LANG).build(story,onFirstPage=header,onLaterPages=header)
    print(OUT)
