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
    canvas.setFont('Body',8);canvas.drawRightString(w-18*mm,h-9*mm,'Pacchetti autonomi offline')
    canvas.setStrokeColor(colors.HexColor('#cfdcdf'));canvas.line(18*mm,15*mm,w-18*mm,15*mm)
    canvas.setFillColor(GRAY);canvas.setFont('Body',7);canvas.drawString(18*mm,10*mm,f'FX-Kit {VERSION} · Italiano · 24 novembre 2026')
    canvas.drawRightString(w-18*mm,10*mm,str(doc.page));canvas.restoreState()

story.extend([Spacer(1,16*mm),p('SUONA. REGISTRA. SOVRAPPONI.','eyebrow'),p('FX-Kit','title'),p('Una guida pratica ai kit audio, ai looper condivisi e ai collegamenti con la tua DAW.','sub'),Spacer(1,8*mm)])
diagram([('INGRESSO','Strumento / sorgente'),('EFFETTI','Se previsti dal kit'),('LOOPER','4 indipendenti'),('USCITA','DAW / ascolto')],'La batteria si aggiunge dopo i looper: non viene registrata insieme allo strumento.')
table(['KIT','INTERFACCIA','LOOPER'],[(info['name'],info['editor_title'] or 'Solo looper + batteria','4 · griglia 2×2' if app=='triple-looper-kit' else '4 · affiancati') for app,info in APPS.items()],[38*mm,94*mm,42*mm])
box('La stessa esperienza in tutte le app','REC/PLAY, DUB libero, Undo del DUB, Stop/Restart, Clear, volume e anello di avanzamento sono componenti condivisi. Chocolate mantiene gli stessi quattro comandi fisici.')
body('Questa guida descrive il funzionamento corrente. I pacchetti autonomi comprendono il proprio runtime e si installano senza scaricare editor o immagini container. Ardour o un’altra DAW restano applicazioni del computer.')

section(1,'Primi cinque minuti','Installa il kit che vuoi usare, collega i controller e scegli una sorgente audio. Tutti i pacchetti sono per Linux desktop amd64.')
sub('1. Installa un solo file .deb')
quad=Standalone('triple-looper-kit','Quad Looper',VERSION)
code('sudo apt install ./'+quad.filename)
body('Il file include motore container privato, librerie e contenuto dell’app. Per l’installazione offline il sistema deve già disporre dei normali componenti desktop richiesti dal pacchetto, come systemd e xdg-utils. Non occorre installare Docker o Wine separatamente.')
sub('2. Avvia l’icona “(autonomo)”')
body('Il menu applicazioni mostra per esempio <b>Quad Looper (autonomo)</b>. Se è installato anche il pacchetto completo FX-Kit, le icone autonome si distinguono dal selettore generale. Puoi installare più pacchetti, ma avvia un solo kit di performance alla volta: condividono controller e collegamenti audio.')
code('/usr/bin/fx-kit-quad-looper')
sub('3. Prepara l’audio')
body('Verifica che l’app e la DAW vedano lo stesso sistema JACK. La configurazione dei kit usa 48.000 Hz e buffer di 256 campioni; evita server o frequenze diversi tra sorgente e destinazione. Per i kit basati su Ardour, prepara la traccia di ritorno <b>FX-Kit</b> e seleziona la sorgente nel pannello MIDImix.')
sub('4. Registra un giro')
body('Con Sync On, premi A / REC/PLAY: ascolta l’intro, poi registra sul primo beat. Premi di nuovo A per chiudere il loop. Con D scegli il loop successivo; quelli già registrati restano indipendenti. Per sovrapporre senza una nuova partenza usa B / DUB.')
box('Impostazioni e registrazioni','Sono conservate per utente in ~/.local/share/fx-kit/&lt;app&gt;/kit e ~/.config/&lt;app&gt;. Il kit Quad conserva l’identificatore tecnico triple-looper-kit per mantenere compatibili i dati precedenti. Aggiornare un pacchetto non equivale a cancellare i loop.')

section(2,'Leggere la finestra','La disposizione e i colori dei controlli sono gli stessi in tutti i kit.')
image=ROOT/'.cache-build/quad-looper-native.png'
if image.exists():
    from PIL import Image as PILImage
    with PILImage.open(image) as im:iw,ih=im.size
    story.extend([Image(str(image),width=WIDTH,height=WIDTH*ih/iw),Spacer(1,5)])
body('<b>In alto:</b> batteria, Sync e ingressi/MIDImix. <b>Primo riquadro:</b> Master Loop Control (contesto 0). <b>Sotto i loop:</b> la legenda Chocolate. <b>Nel riquadro:</b> i pannelli dei looper; il selezionato ha una freccia e un bordo evidenziato.')
body('Ogni pannello mostra stato, posizione/durata, anello del ciclo, livelli IN/OUT e volume del singolo loop in dB. Il pulsante ↶ annulla l’ultimo DUB. In Quad la griglia è 2×2; su finestre strette si dispone in una colonna. I pulsanti A/B/C/D restano su una sola riga; negli altri kit i pannelli vanno a capo secondo lo spazio disponibile. Start/Play è verde, Pause giallo, Stop rosso e Switch grigio nei trasporti Master e batteria.')

section(3,'Chocolate: quattro tasti','Le pressioni brevi di B e C vengono eseguite al rilascio. La pressione lunga dura circa 0,8 secondi e invia soltanto l’azione lunga.')
rows=[('A','#60323b','REC/PLAY','Avvia una registrazione oppure chiude quella in corso. Con Sync On prepara l’intro e parte sul primo beat; con Sync Off registra liberamente.'),('B','#5a4725','Breve: DUB · lungo: Undo','DUB sovrappone subito, anche fuori battuta, senza intro né reset degli altri loop. Un secondo B breve chiude il DUB. B lungo annulla l’ultima sovrapposizione, anche ancora attiva.'),('C','#23524b','Breve: Stop/Restart · lungo: Clear','Stop ferma soltanto il loop selezionato. Restart riparte solo su quel loop, senza riavviare batteria o intro. Clear cancella soltanto il selezionato; tutto il resto continua.'),('D','#35434e','Seleziona il loop','Scorre Master (0), loop 1–3, Batteria, MIDImix ed Effetto dove presente; evidenzia sempre il contesto selezionato. Cambiare selezione non cancella gli altri loop.')]
for key,color,title,description in rows:
    cell=Paragraph(key,styles['white'])
    item=Table([[cell,p('<b>'+title+'</b><br/>'+description)]],colWidths=[18*mm,156*mm])
    item.setStyle(TableStyle([('BACKGROUND',(0,0),(0,0),colors.HexColor(color)),('BACKGROUND',(1,0),(1,0),PALE),('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),10),('RIGHTPADDING',(0,0),(-1,-1),9),('TOPPADDING',(0,0),(-1,-1),10),('BOTTOMPADDING',(0,0),(-1,-1),7)]))
    story.extend([item,Spacer(1,8)])
body('<b>Master Loop Control (0):</b> stesso formato dei tre loop, con circolino sul clock audio. A Play avvia o riprende dalla pausa; B Pause mette in pausa/riprende tutto; C Stop sfuma batteria e tutti i loop con il Fade impostato; D Switch cambia contesto. In Batteria A Start avvia/riprende, B Stop ferma, C Pause mette in pausa/riprende soltanto la batteria; D cambia contesto. In TlZoom il contesto Effetto usa A breve per patch giù, A lungo per patch su, B per scorrere gli effetti in rotazione e C per On/Off; D cambia contesto. La selezione è visibile sopra l’editor. MIDImix e gli altri editor restano da assegnare.')
box('Undo non è Clear','Undo protegge la registrazione di base e agisce sull’ultimo DUB tracciato nella sessione corrente del motore. Dopo aver chiuso e riaperto il kit, l’audio rimane ma la cronologia Undo non viene ricostruita. Un loop in pausa resta fermo anche dopo Undo.',AMBER)
body('Per B/C il destinatario è il loop selezionato quando premi il tasto. Se tieni premuto e cambi selezione con D, l’azione lunga resta legata al destinatario iniziale.')

section(4,'Batteria, intro e Sync','Sync coordina le partenze; DUB resta disponibile per sovrapposizioni libere.')
diagram([('PREPARAZIONE','I Play attendono|conferma di pausa'),('INTRO','Conteggio impostato|prima del groove'),('PRIMO BEAT','Batteria + REC|ripartenza dei Play')],'I loop che erano già in pausa restano in pausa. La nuova registrazione non parte durante il conteggio.')
sub('Durate indipendenti')
body('Un loop può durare due battute e un altro quattro: il primo compie due giri mentre il secondo ne compie uno. Con Sync On la chiusura della registrazione è quantizzata; la durata audio sorgente non viene arrotondata per il display. Evita di interpretare il refresh grafico dell’anello come un clock audio: il sincronismo usa la timeline del player e gli eventi MIDI del motore.')
sub('I controlli della batteria')
table(['CONTROLLO','USO'],[('Batteria / Genere / Groove','Scegli il kit sonoro e il pattern; usa Avvia per applicare la nuova selezione in riproduzione.'),('BPM / Battute','Tempo e lunghezza della frase della batteria.'),('Fill / Intro','Intervallo del fill e conteggio introduttivo: Off, una o due battute.'),('Quantizzazione','On coordina REC e ripartenze; Off lascia i trasporti liberi dalla batteria.'),('Fade Stop/Clear','Sfumatura da 0 a 10 secondi; 0 rende lo stop immediato.'),('Volume / Avanzamento','Volume della sola batteria e posizione nella frase; i volumi dei loop sono separati.')],[48*mm,126*mm])
box('Se sospetti uno sfasamento','Verifica il tempo con cui il loop è stato inciso e il tempo attuale, la frequenza del server JACK e l’unicità del percorso di ascolto. Cambiare BPM non equivale a fare time-stretch dei loop già registrati. Una sovrapposizione DUB può essere volutamente fuori battuta. Il test software isolato non misura tutta la latenza della tua catena fisica.')

section(5,'Collegamento con Ardour','Il ritorno convenzionale si chiama FX-Kit. L’integrazione automatica riconosce i client Ardour e le loro porte JACK.')
diagram([('SORGENTE','Interfaccia / ingressi|traccia scelta'),('KIT','Effetti se previsti|looper in parallelo'),('ARDOUR','Traccia stereo FX-Kit|master / ascolto')],'La batteria entra direttamente nel ritorno finale, dopo i looper. Non collegare FX-Kit nuovamente agli ingressi del kit.')
sub('Procedura')
body('<b>1.</b> In Ardour usa il backend JACK e lo stesso server/frequenza del kit.<br/><b>2.</b> Crea o rendi disponibile una traccia stereo chiamata <b>FX-Kit</b>, con i due ingressi audio e un’uscita verso il master.<br/><b>3.</b> Collega lo strumento a una traccia di ingresso distinta. Per le app che leggono da Ardour, scegli quella sorgente mediante <b>SOLO nel pannello del kit</b>.<br/><b>4.</b> Verifica IN, OUT e livello della traccia di ritorno. Scegli un solo percorso di monitoraggio per evitare raddoppi o ritardi apparenti.')
box('Che cosa seleziona SOLO','La selezione del pannello identifica le sorgenti collegate agli ingressi della traccia Ardour scelta. Non va considerata automaticamente il segnale post-effetti o post-fader di quella traccia, né il pulsante Solo nativo di Ardour. Per una sorgente processata specifica, rendi esplicito il routing JACK desiderato.',AMBER)
sub('MIDImix')
body('La barra mostra i canali del banco corrente, livelli, MUTE e SOLO degli ingressi disponibili. Le frecce di banco aggiornano le corrispondenze. L’integrazione è pensata per Ardour; il kit prepara le configurazioni previste quando la DAW è chiusa, senza riavviarla durante la performance.')
sub('Tre looper, un solo monitor diretto')
body('Gli ingressi sono condivisi in parallelo. Il segnale diretto passa una sola volta; gli altri motori aggiungono soltanto i propri loop. Il volume di un pannello modifica quel loop, non il volume della batteria o la sorgente diretta.')

section(6,'Altre DAW e porte JACK','Con altre DAW il collegamento audio è possibile tramite le porte esposte, mentre le automazioni Ardour e il pannello MIDImix non si trasferiscono automaticamente.')
body('Usa il pannello connessioni JACK della tua DAW o un gestore compatibile. Individua le porte di ingresso/uscita del kit, collega una sorgente ai common_in_1/2 e porta i common_out_1/2 a un ritorno stereo. Collega anche l’uscita della batteria al ritorno. Nei kit con editor gli altri due looper replicano il percorso del primo.')
table(['APP','CLIENT LOOPER','BATTERIA'],[(info['name'],('TripleLooper_1 … _3' if app=='triple-looper-kit' else json.loads((ROOT/'apps'/app/'config/kit.json').read_text())['jack_client']+' e _2 … _3'),info['drums_client']) for app,info in APPS.items()],[30*mm,78*mm,66*mm])
sub('Le quattro porte da riconoscere')
code('CLIENT:common_in_1    CLIENT:common_in_2\nCLIENT:common_out_1   CLIENT:common_out_2')
body('I suffissi 1/2 identificano sinistra/destra. In Quad devi inviare la sorgente ai quattro motori in parallelo e sommare le loro uscite al ritorno; evita connessioni tra uscita e ingresso dei looper. Alcuni collegamenti sono mantenuti dal routing automatico del kit: una modifica manuale può essere ripristinata.')
box('Ascolto senza doppioni','In assenza di Ardour alcuni kit mantengono anche un percorso di ascolto verso l’interfaccia o PipeWire. Un ritorno della DAW sommato allo stesso monitor diretto può creare raddoppi o un effetto di ritardo. Controlla il grafo effettivo e scegli un solo percorso di ascolto.',AMBER)
body('Gli eventi Chocolate controllano i looper del kit; il MIDI diretto all’editor hardware o software segue la configurazione specifica dell’app. OSC interno SooperLooper, MIDI e audio JACK sono interfacce diverse: non sono intercambiabili.')

section(7,'Quale kit scegliere','Le differenze riguardano editor e sorgente audio; i looper e la batteria rimangono condivisi.')
table(['KIT','INGRESSO / EDITOR','NOTE'],[
('TSMega','Tone Shifter Mega → ToneLib GFX','Ingresso fisico della Mega. Tre looper dopo gli effetti.'),
('Tonelib','Sorgente Ardour → ToneLib GFX','Tone Shifter per il controllo; selezione ingresso nel pannello.'),
('TlZoom','ToneLib Zoom + sorgente Ardour','Nella configurazione corrente il collegamento Zoom USB è di controllo; l’audio del looper viene dalla sorgente scelta.'),
('SonicMaster','Pocket Master + SonicMaster','Ingresso audio Pocket Master; il looper riceve la catena configurata per il kit.'),
('GLZoom','Guitar Lab + sorgente Ardour','Editor in Wine incluso solo nel pacchetto GLZoom. La comunicazione con il dispositivo dipende dal modello supportato.'),
('Guitarix','Sorgente Ardour → Guitarix','Editor nativo e librerie inclusi; rack affiancati, tre looper e configurazione separata da Guitarix standalone.'),
('Quad Looper','Sorgente Ardour → quattro motori','Nessun editor effetti intermedio; griglia 2×2 e quattro sessioni indipendenti.')],[30*mm,72*mm,72*mm])
sub('Pacchetti separati')
table(['ICONA','COMANDO'],[(info['name']+' (autonomo)',Standalone(app,info['name'],VERSION).package) for app,info in APPS.items()],[66*mm,108*mm])
body('Ogni pacchetto ha immagine, daemon, servizio e launcher propri. Sono installabili insieme al pacchetto completo senza sovrascriverne i file. I dati utente restano associati al nome dell’app: per questo è prevista una sola istanza di performance attiva alla volta.')

section(8,'Controlli rapidi e ripristino','Prima di cambiare un’impostazione, individua dove si interrompe il segnale.')
table(['SINTOMO','CONTROLLA'],[
('IN non si muove','Sorgente fisica o selezione SOLO, connessioni JACK, dispositivo e server/frequenza corretti.'),
('IN presente, OUT assente','Loop vuoto, stato Stop, volume del loop, monitor e destinazione di ritorno.'),
('OUT presente, nessun ascolto','Traccia FX-Kit, master e uscite hardware della DAW. Verifica MUTE e livelli.'),
('Eco / suono raddoppiato','Più percorsi di monitoraggio o ritorno collegato nuovamente alla sorgente.'),
('Undo disabilitato','Nessun DUB annullabile nella sessione corrente; la registrazione di base è protetta.'),
('B/C sembrano rispondere dopo il piede','Il comando breve avviene al rilascio per distinguerlo da quello lungo.'),
('Un altro kit non parte','Chiudi il kit di performance già attivo: controller e routing sono condivisi.'),
('Errore di runtime','Controlla il servizio del pacchetto autonomo e la relativa pagina di log.')],[50*mm,124*mm])
code('systemctl status fx-kit-quad-looper-engine.service\njournalctl -u fx-kit-quad-looper-engine.service -n 60')
sub('Dove trovare ciò che serve')
body('<b>Manuale installato:</b> /usr/share/doc/fx-kit-&lt;nome&gt;/manuale-fx-kit.pdf; anche nel menu contestuale dell’icona autonoma.<br/><b>Configurazioni e loop:</b> ~/.local/share/fx-kit/&lt;app&gt;/kit.<br/><b>Preferenze:</b> ~/.config/&lt;app&gt;.<br/><b>Log dell’app:</b> sottocartella log del kit utente.')
box('Chiusura e aggiornamenti','Chiudi il kit normalmente prima di aggiornare. Le sessioni dei loop vengono salvate; i dati dell’utente non sono file del pacchetto da cancellare. La cronologia Undo è invece temporanea.')
body('Sorgenti e script di build: <link href="https://github.com/somotechsrl/FX-Kit" color="#168e81">github.com/somotechsrl/FX-Kit</link>. I componenti inclusi conservano le proprie licenze. Il manuale descrive le interfacce software; non certifica tutte le combinazioni di dispositivi USB e DAW.')

OUT.parent.mkdir(parents=True,exist_ok=True)
doc=SimpleDocTemplate(str(OUT),pagesize=(210*mm,297*mm),rightMargin=18*mm,leftMargin=18*mm,topMargin=22*mm,bottomMargin=23*mm,title='FX-Kit · Manuale d’uso',author='Somotech',subject='Kit audio, Chocolate, SooperLooper, JACK e Ardour')
doc.build(story,onFirstPage=header,onLaterPages=header)
print(OUT)
