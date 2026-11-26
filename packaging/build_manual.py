#!/usr/bin/env python3
"""Create the Italian offline user guide as a vector PDF with embedded fonts."""
import json,sys
from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,PageBreak,Image,KeepTogether
from reportlab.graphics.shapes import Drawing,Rect,Line,String,Polygon

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'packaging'))
from standalone_layout import Standalone
VERSION=(ROOT/'VERSION').read_text().strip();APPS=json.loads((ROOT/'apps.json').read_text())
OUT=ROOT/'docs/manuale-fx-kit.pdf'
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
def body(text):story.append(p(text))
def sub(text):story.append(p(text,'sub'))
def code(text):story.append(p(escape(text),'code'))
def section(number,title,lead):
    story.extend([PageBreak(),p(f'GUIDA OPERATIVA / {number:02d}','eyebrow'),p(title,'title'),p(lead)])
def box(title,text,color=TEAL):
    table=Table([[p('<b>'+title+'</b><br/>'+text)]],colWidths=[WIDTH])
    table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),PALE),('BOX',(0,0),(-1,-1),.7,color),('LEFTPADDING',(0,0),(-1,-1),10),('RIGHTPADDING',(0,0),(-1,-1),10),('TOPPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),6)]))
    story.extend([table,Spacer(1,8)])
def table(headers,rows,widths):
    data=[[p('<b>'+h+'</b>','small') for h in headers]]+[[p(str(c),'small') for c in row] for row in rows]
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
    canvas.setFont('BodyBold',9);canvas.setFillColor(colors.white);canvas.drawString(18*mm,h-9*mm,'FX-Kit  /  Manuale d’uso')
    canvas.setFont('Body',8);canvas.drawRightString(w-18*mm,h-9*mm,'Controller unificato offline')
    canvas.setStrokeColor(colors.HexColor('#cfdcdf'));canvas.line(18*mm,15*mm,w-18*mm,15*mm)
    canvas.setFillColor(GRAY);canvas.setFont('Body',7);canvas.drawString(18*mm,10*mm,f'FX-Kit {VERSION} · Italiano · 24 novembre 2026')
    canvas.drawRightString(w-18*mm,10*mm,str(doc.page));canvas.restoreState()

story.extend([Spacer(1,8*mm),Image(str(ROOT/'assets/icons/fx-kit-256.png'),width=40*mm,height=40*mm),p('FX-Kit','title'),p('Zoom, Pocket Master, Guitarix, ToneLib GFX e Carla.','sub')])
body('Quattro loop indipendenti, batteria, master e mixer condividono una sola interfaccia GTK. Il controller comunica via USB MIDI con le pedaliere e con i motori software locali. Audio e MIDI rimangono sul PC.')
sub('Avvio')
code('sudo apt install ./fx-kit_'+VERSION+'_amd64.deb')
body('Apri FX-Kit dal menu oppure esegui fx-kit. Il pacchetto contiene motore container e runtime Linux: non occorre installare Docker o Wine. Collega Chocolate, MIDImix e la pedaliera desiderata.')
sub('Dispositivo effetti')
table(['SCELTA','COMPORTAMENTO'],[('Zoom','Legge patch, catena effetti e On/Off tramite USB MIDI.'),('Pocket Master','Stesso pannello e stessi comandi, con i nomi delle 100 patch e dei nove moduli.'),('Guitarix','Motore locale senza GUI, controller condiviso e editor originale opzionale.'),('ToneLib GFX','Motore Linux con selezioni dal pannello e controlli nell’editor nativo.'),('Carla','Rack stereo locale. Aggiungi e configura i plugin nell’editor nativo; B seleziona il plugin e C lo attiva o disattiva.')],[40*mm,134*mm])
body('La tendina conserva la scelta. Pocket Master usa il suo ingresso audio USB, adattato da 44,1 a 48 kHz; PLAY nel mixer sceglie un solo ingresso; disattivandolo nessun ingresso entra nel kit. Con Ardour, Zoom usa PLAY in Ingressi. Guitarix, Carla e ToneLib GFX elaborano la stessa sorgente prima dei loop. Il cambio attende il completamento della comunicazione in corso e scarta i comandi pendenti del dispositivo precedente. Il clic su una scheda apre i parametri disponibili, con limiti validati e conferma dei valori. Il controller non invia comandi di salvataggio dei preset alle pedaliere.')
box('Editor nativi inclusi','Apri editor apre ToneLib Zoom, SonicMaster, Guitarix, Carla o ToneLib GFX in una finestra dedicata. Le selezioni restano nel nostro pannello. Per i parametri non descritti dal modello e per ToneLib GFX si usa l’interfaccia originale. Wine e Guitar Lab sono esclusi.')
section(1,'Suonare con Chocolate','D breve avanti, lungo indietro; anche il titolo di ciascun pannello lo seleziona. Il pulsante con il nome del pannello attivo ha sfondo giallo e testo scuro. I pulsanti operativi fuori dal contesto selezionato sono disabilitati.')
table(['CONTESTO','A','B','C'],[('Loop','REC/PLAY','DUB; lungo Undo','Stop/Restart; lungo Clear'),('Master','Play','Pause','Stop con Fade'),('Batteria','Start','Stop','Pause'),('Effetti','Patch successiva; lungo precedente','Effetto successivo, in rotazione','On/Off'),('Ingressi','Sorgente successiva; lungo precedente','PLAY On/Off','—')],[28*mm,48*mm,49*mm,49*mm])
body('Una pressione lunga dura 0,8 secondi. Nei loop Undo e Clear sostituiscono il comando breve. A sul primo loop vuoto registra; la pressione successiva conclude la registrazione e avvia il loop. I loop mantengono durate indipendenti.')
sub('Master')
body('Play e Pause agiscono sui loop. Stop rispetta il Fade impostato nel pannello batteria. Il circolo del master segue posizione e durata della registrazione più lunga; senza registrazioni usa l’avanzamento della batteria.')
sub('Scene e scalette')
body('Nel Master Loop Control trovi la tendina delle scene e, sotto, Modifica, Richiama, Salva, Elimina. Salva aggiorna direttamente la scena caricata; se manca il nome apre il popup. Modifica apre il popup con nome, Nuova, Duplica e Salva scena. Richiama la scena, modifica la Batteria e salva con lo stesso nome per aggiornare quella scena senza cambiare le altre o i riferimenti delle scalette; un nome diverso crea una nuova scena. Salva scena conserva le sessioni SooperLooper con le tracce WAV, batteria con il proprio BPM, ingresso audio ed effetti controllabili. Il mixer Ardour resta indipendente dalle scene: volumi e MUTE non vengono salvati o ripristinati, anche caricando scene precedenti. Concludi REC, DUB e sfumature prima di salvare; ferma il Master prima di caricare. Modifica apre il popup: trascina per riordinare, imposta Intro e Ripetizioni per ogni voce, assegna un nome e premi Salva scaletta. Richiama riapre una scaletta salvata. Duplica scena crea una copia indipendente della configurazione e delle tracce. Nel Master puoi richiamare e cancellare le scene dalla libreria; nel pannello Scalette puoi richiamare o cancellare le sequenze. La cancellazione richiede conferma: una scena viene rimossa anche dalle scalette che la usano; cancellare una scaletta conserva le scene.')
body('Avvia scaletta esegue dalla voce selezionata e passa automaticamente alla successiva dopo le ripetizioni impostate. Una ripetizione comprende il loop registrato più lungo e chiude su una frase intera di batteria; intro e pause non consumano ripetizioni. Ogni scena conserva BPM diversi. Prima di Play scegli Loop On/Off: On ripete tutta la scaletta senza riavviare l’audio, Off termina dopo l’ultima scena. Le intro abilitate vengono eseguite soltanto al primo giro: dal secondo si passa direttamente al groove di ogni scena. L’opzione resta salvata nella scaletta. Le tracce mantengono la velocità originale. Le scene e la batteria vengono preparate prima della partenza; il clock audio cambia le tracce già pronte senza interrompere il flusso. I tempi propri dei cambi effetto sulla pedaliera riguardano il segnale dal vivo. A avvia la scaletta, B mette in pausa o riprende, C sfuma e ferma batteria e tutte le tracce con il Fade corrente, senza avanzare o riavviare la sequenza; D cambia contesto. Il pannello indica scaletta, scena e ripetizione correnti. I dati sono in state/performances. Carla conserva il progetto completo; le pedaliere e Guitarix richiedono i modelli originali del preset, con i parametri supportati. Per ToneLib GFX salva prima i parametri nell’editor nativo: la scena conserva preset e On/Off.')
sub('Batteria e Sync')
body('Scegli kit, genere, groove, BPM, battute, intro e fill. Sync collega il trasporto dei loop alla batteria: i loop già in Play si riallineano sul primo beat dopo l’intro; quelli in pausa restano in pausa. Con Sync disattivato i trasporti sono indipendenti. La batteria viene miscelata dopo i loop e non entra nella registrazione. L’avvio attende il collegamento di entrambi i canali audio prima di far partire l’intro, preservando il primo click.')
body('Barra inferiore: Tuner con icona a diapason, icona di attività della batteria, contatore battuta/beat a tutta altezza, beat numerati con mezze suddivisioni luminose e connessioni allineate. Il contatore mostra battuta corrente/totale. Routings apre una finestra indipendente, ridimensionabile e massimizzabile con tre colonne: Sorgenti, Interno app, Esterno. Mostra solo i flussi che coinvolgono il kit; i canali stereo sono raggruppati e le linee ortogonali, con angoli smussati, si diramano verso le destinazioni. I filtri distinguono audio e MIDI e isolano i collegamenti del blocco selezionato. Il popup accordatore legge il segnale pulito dell’unico ingresso PLAY prima degli effetti e del MUTE di Ardour; mostra nota, frequenza e scarto in cent, con riferimento A4 a 440 Hz. Chiudendo il popup termina l’acquisizione. Senza PLAY non entra alcun segnale.')
section(2,'Mixer, collegamenti e dati','PLAY sceglie un solo ingresso del kit per tutti i dispositivi. Senza PLAY nessun ingresso entra nel kit, anche con Pocket Master. Non è presente una seconda tendina audio.')
sub('Ingressi')
body('Seleziona il pannello Ingressi. A breve evidenzia la sorgente successiva, A lungo la precedente, anche negli altri banchi. Lo scorrimento non cambia l’audio; B attiva o disattiva PLAY sulla sorgente evidenziata. D continua a cambiare pannello.')
body('Con Ardour attivo: otto canali in due righe da quattro. Ogni canale presenta nome evidenziato, MUTE e PLAY, volume e VU orizzontali. PLAY seleziona l’ingresso audio del kit. MUTE silenzia la traccia in Ardour. PLAY ascolta l’ingresso prima del MUTE, che resta attivo in Ardour. Il mute automatico del segnale diretto è distinto dal MUTE richiesto dall’utente. Le informazioni complete sono nel pulsante i. I ritorni del kit e le sue uscite sono esclusi dagli ingressi, per evitare feedback.')
sub('Senza Ardour')
body('Ingressi mostra pulsanti centrati, a selezione esclusiva, per le sorgenti audio disponibili. La scelta resta conservata e non viene sostituita se una sorgente si scollega. Anche l’USB di Pocket Master richiede una selezione esplicita; senza ingresso selezionato il kit non riceve audio. L’uscita segue il dispositivo predefinito del PC. JACK resta il motore interno: si riusa il server attivo, oppure si avvia quello interno con un ponte verso PipeWire (anche attraverso il servizio Pulse compatibile) o ALSA. Ardour non viene avviato automaticamente.')
sub('Sessione Carla')
body('Apri editor permette di aggiungere plugin e modificarne i parametri nel rack stereo. Il pannello comune mostra i plugin, B seleziona il successivo e C conferma On/Off sul motore. La sessione singola non usa A per le patch. Il progetto viene salvato automaticamente in state/native/carla/session.carxp nella cartella dati del kit e ripristinato all’avvio. Nascondere l’editor mantiene attivo il motore audio.')
body('Carla accede ai plugin LV2, LADSPA, VST2, VST3 e DSSI del PC tramite cartelle condivise in sola lettura. I plugin non vengono ricopiati nel pacchetto; il runtime include le librerie necessarie. In Carla usa Add Plugin, poi Refresh per aggiornare il catalogo.')
sub('Disposizione')
body('Batteria e Ingressi occupano la riga superiore. Il nome patch è evidenziato in alto a destra. L’icona è nell’intestazione. Gli indicatori di connessione FX e Chocolate sono nella barra di stato in basso, con dettagli cliccabili. La batteria raggruppa suono, ritmo/Sync, trasporto/Fade/volume e avanzamento. La finestra segue l’altezza dei contenuti; su schermi piccoli compare lo scorrimento. La catena effetti è centrata sulla linea di segnale; il master le è affiancato. Seguono quattro loop. A larghezze ridotte i componenti condivisi si dispongono su più righe. Gli esiti operativi di tutti i pannelli, comprese scene e scalette, sono nella barra di stato generale in fondo alla finestra, sempre visibile e con dimensioni stabili.')
sub('Dati personali e verifica')
body('Gli aggiornamenti conservano registrazioni, configurazioni e preset personali. L’identificatore interno tlzoom-kit rimane per riutilizzare i dati già esistenti. La scelta dispositivo è conservata separatamente.')
code('~/.local/share/fx-kit/tlzoom-kit/kit')
code('~/.config/fx-kit/device.json')
code('fx-kit self-test')
body('Il test verifica librerie, sorgenti, banchi batteria e dipendenze senza aprire l’hardware. Per i problemi USB controlla il pulsante di collegamento nell’intestazione e collega una sola unità del dispositivo selezionato.')
OUT.parent.mkdir(parents=True,exist_ok=True)
SimpleDocTemplate(str(OUT),pagesize=(210*mm,297*mm),leftMargin=18*mm,rightMargin=18*mm,topMargin=24*mm,bottomMargin=22*mm,title='FX-Kit '+VERSION,author='Somotech').build(story,onFirstPage=header,onLaterPages=header)
print(OUT)
