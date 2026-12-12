"""Exercise the sole Chocolate controls and complete effect cards on disposable audio.

Run through packaging/validate_audio_runtime.py --browser (private JACK/IPC).
"""
import json, os, shlex, subprocess, time
from pathlib import Path
from urllib.request import Request, urlopen
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
session=json.loads(Path(os.environ['FX_KIT_QA_SESSION']).read_text())
def api(path, payload=None):
    request=Request(session['origin']+'/api/'+path,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={'Authorization':'Bearer '+session['token'],'Content-Type':'application/json'})
    with urlopen(request,timeout=8) as response:return json.load(response)
deadline=time.monotonic()+35
while time.monotonic()<deadline:
    data=api('state')
    if data.get('ready') and data['effects']['state'].get('connected'):break
    time.sleep(.1)
else:raise AssertionError('Disposable engine did not become ready: '+str({key:data.get(key) for key in ('ready','engine','effects','status','loops')}))
api('command',dict(kind='drum-settings',settings=dict(quantized=False,intro=0,stop_fade_seconds=0)))
env={k:v for k,v in os.environ.items() if k not in ('LD_LIBRARY_PATH','GTK_PATH','GI_TYPELIB_PATH','GSETTINGS_SCHEMA_DIR')}
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='/usr/bin/google-chrome',headless=True,
        args=['--no-sandbox','--disable-dev-shm-usage'],env=env)
    page=browser.new_page(viewport=dict(width=1500,height=1000))
    errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
    edits=[];page.on('request',lambda r: edits.append(r.post_data) if r.url.endswith('/api/command') else None)
    page.goto(session['origin']+'/?lang=it#'+session['token'])
    page.wait_for_selector('#chocolate-legend button');page.wait_for_timeout(300)
    bar=page.locator('#chocolate-legend')
    def gesture(letter,held=False):return bar.locator(f'[data-pedal="{letter.lower()}-{"long" if held else "short"}"]')
    def select(context):
        page.locator(f'.context-title[data-context="{context}"]' if context in ('drums','editor',0)
            else '.loop .context-title').nth(0 if context in ('drums','editor',0) else context-1).click()
        page.wait_for_function('(context)=>state.selected===context',arg=context)
    def wait(expression):page.wait_for_function('() => '+expression,timeout=25000)
    for context,following,preceding in [('drums','Master Loop Control','Loop 4'),
            (0,'Effetto','Batteria'),('editor','Loop 1','Master Loop Control'),
            (1,'Loop 2','Effetto'),(4,'Batteria','Loop 3')]:
        select(context)
        assert gesture('D').locator('span').inner_text()==following
        assert gesture('D',True).locator('span').inner_text()==preceding
        assert bar.locator('button').count()==8
        assert page.locator('main [data-pedal], main .transport, main .loop-options button:not(.post)').count()==0
    gesture('D').click();wait('state.selected === "drums"')
    gesture('D',True).focus();page.keyboard.press('Enter');wait('state.selected === 4')
    endpoint=next(e for e in api('routing')['endpoints'] if e['role']=='output' and len(e['ports'])==2)
    for reverse in (True,False):
        api('command',dict(kind='output-order',ports=endpoint['ports'],reversed=reverse))
        assert next(e for e in api('routing')['endpoints'] if e['ports']==endpoint['ports'])['channels_reversed']==reverse
    print('PASS: per-output stereo channel order and restoration')
    print('PASS: context titles, destination names, D mouse/keyboard navigation; no duplicate main controls')
    select('drums');gesture('A').click()
    deadline=time.monotonic()+4
    while time.monotonic()<deadline:
        ports=api('routing')['ports']
        outputs=sorted(name for name,info in ports.items() if name.startswith('TLZoom_Drums:') and info['audio'] and info['output'])
        if len(outputs)==2:break
        time.sleep(.05)
    assert len(outputs)==2
    for channel,source in enumerate(outputs,1):
        subprocess.run([*shlex.split(os.environ.get('FX_KIT_BUILD_ENGINE','sudo -n docker')),
            'exec',os.environ['FX_KIT_QA_CONTAINER'],'env','JACK_DEFAULT_SERVER=fx-web-qa',
            'jack_connect',source,f'FXKit_Output:input_{channel}'],check=True)
    wait('state.drums.activity === "playing"')
    gesture('B').click();wait('state.drums.activity === "stopped"')
    select(1);gesture('A',True).click();wait('state.loops[0].wait_loop === false')
    assert gesture('A',True).get_attribute('aria-pressed')=='false'
    gesture('A').click();wait('state.loops[0].state === 2');page.wait_for_timeout(450)
    assert page.locator('#loops .cycle').first.evaluate('n=>getComputedStyle(n,"::after").animationName')=='record-spin'
    gesture('A').click();wait('state.loops[0].state === 4')
    gesture('B').click();wait('state.loops[0].state === 5');page.wait_for_timeout(200)
    gesture('B').click();wait('state.loops[0].state === 4 && state.loops[0].can_undo_dub')
    gesture('B',True).click();wait('state.loops[0].can_undo_dub === false')
    gesture('C').click();wait('state.loops[0].state === 14')
    gesture('C',True).click();page.locator('#modal').wait_for(state='visible')
    page.locator('#modal-body button').last.click();wait('state.loops[0].state === 0')
    print('PASS: real drum Start/Stop, loop mode, REC/PLAY, DUB, Undo, Stop and confirmed Clear from the bar')
    select('editor');gesture('C').click()
    page.wait_for_timeout(400)
    assert page.locator('#effect-chain .toggle').count()>0
    select(1)
    before=page.evaluate('state.effects.state.effects[0]')
    page.locator('#effect-chain .toggle').first.click()
    page.wait_for_function('(before)=>state.effects.state.effects.find(e=>e.slot===before.slot)?.enabled!==before.enabled',arg=before)
    page.locator('#effect-chain .toggle').first.focus();page.keyboard.press('Enter')
    page.wait_for_function('(before)=>state.effects.state.effects.find(e=>e.slot===before.slot)?.enabled===before.enabled',arg=before)
    print('PASS: PRE On/Off mouse and keyboard commands with device readback from a loop context')
    page.evaluate('''() => {
        const dialog=document.querySelector('#modal');
        window.emptyParametersDialog=false;
        const observer=new MutationObserver(() => {
            if (!dialog.open) return;
            window.emptyParametersDialog=!dialog.querySelector('.parameter-grid');
            observer.disconnect();
        });
        observer.observe(dialog,{attributeFilter:['open']});
    }''')
    page.locator('#effect-chain .effect-name').first.click()
    page.wait_for_selector('.parameter-grid .dial-knob')
    assert not page.evaluate('window.emptyParametersDialog')
    assert page.locator('#modal').evaluate('n=>n.matches(":modal")')
    knob=page.locator('.parameter-grid .dial-knob:not(:disabled)').first
    ident=knob.locator('..').get_attribute('data-parameter')
    before=float(knob.get_attribute('aria-valuenow'))
    knob.focus();page.keyboard.press('ArrowDown' if before==float(knob.get_attribute('aria-valuemax')) else 'ArrowUp')
    requested=float(knob.get_attribute('aria-valuenow'))
    assert requested!=before
    try:
        page.wait_for_function("([id,value])=>state.effects.state.parameter_editor?.parameters.some(p=>String(p.id)===id&&Math.abs(p.value-value)<.0001)",arg=[ident,requested],timeout=8000)
    except Exception:
        print('PARAMETER FAILURE',ident,requested,page.evaluate('({effects:state.effects,status:state.status,notice:document.querySelector("#status").textContent})'),errors,edits[-6:])
        raise
    for width in (1500,390,320):
        page.set_viewport_size(dict(width=width,height=1000))
        assert page.locator('.parameter-grid').evaluate('n=>n.scrollWidth<=n.clientWidth')
        page.screenshot(path=str(ROOT/f'.cache-build/live-parameters-{width}.png'))
    page.locator('#modal [data-dialog-part="modal-close"]').click()
    page.set_viewport_size(dict(width=1500,height=1000))
    print('PASS: modal rotary controls, immediate device readback, desktop/mobile layout')
    for width in (1500,720,390,320):
        page.set_viewport_size(dict(width=width,height=1000))
        alignment=page.evaluate('''() => {
          parameterDialog({name:'Allineamento controlli',patch:state.effects.state.patch_number,slot:0,effect_id:'fixture',parameters:[
            {id:'gain',name:'Gain',min:0,max:100,step:1,value:20},
            {id:'model',name:'Modello con etichetta estesa su più righe',min:0,max:2,step:1,value:1,options:[{value:0,label:'A'},{value:1,label:'B'},{value:2,label:'C'}]},
            {id:'tone',name:'Tone',min:0,max:1,step:.01,value:.5},
            {id:'cab',name:'Cabinet',min:0,max:2,step:1,value:0,options:[{value:0,label:'1x12'},{value:1,label:'2x12'},{value:2,label:'4x12'}]},
            {id:'enabled',name:'Enabled',min:0,max:1,step:1,value:1}
          ]});
          const rows=[...document.querySelectorAll('.parameter-control')].map(n=>{
            const field=n.getBoundingClientRect(),control=n.querySelector('input,select')?.getBoundingClientRect();
            const style=getComputedStyle(n),dial=n.querySelector('.dial-knob')?.getBoundingClientRect();
            return {row:field.y,width:field.width,cardHeight:field.height,border:style.borderStyle,dialWidth:dial?.width,y:control?.y,height:control?.height,hasSelect:!!n.querySelector('select')};
          });
          const result={rows,selects:document.querySelectorAll('.parameter-control select').length};
          closeDialog();return result;
        }''')
        assert alignment['selects']==2,(width,alignment)
        assert len({round(r['width'],1) for r in alignment['rows']})==1,(width,alignment)
        assert len({round(r['cardHeight'],1) for r in alignment['rows']})==1,(width,alignment)
        assert all(r['border']=='solid' for r in alignment['rows'])
        assert all(40<=r['dialWidth']<=45 for r in alignment['rows'] if r.get('dialWidth'))
        for row in alignment['rows']:
            if row.get('y') is None:continue
            peers=[r for r in alignment['rows'] if abs(r['row']-row['row'])<1 and r.get('y') is not None]
            assert all(abs(r['y']-row['y'])<.5 and abs(r['height']-row['height'])<.5 for r in peers),(width,alignment)
    page.set_viewport_size(dict(width=1500,height=1000))
    print('PASS: dropdowns and numeric fields share aligned rows, including multiline labels on desktop/mobile')
    colors=page.evaluate('''() => {
      const fixture=document.createElement('div');fixture.style.cssText='position:fixed;left:-10000px;width:320px';document.body.append(fixture);
      const effects=[{slot:0,id:'on',name:'Enabled',enabled:true},{slot:1,id:'off',name:'Disabled',enabled:false}];
      const collect=()=>[...fixture.querySelectorAll('.effect-state,.toggle')].map(n=>getComputedStyle(n).backgroundColor);
      renderEffects(fixture,{effects},'pre');const indicators=collect();
      renderEffects(fixture,{effects},'1');const buttons=collect();fixture.remove();
      return {indicators,buttons};
    }''')
    assert colors['indicators']==colors['buttons'] and colors['indicators'][0]!=colors['indicators'][1],colors
    print('PASS: shared muted On/Off backgrounds on PRE and POST controls')
    pan=page.locator('#loops .pan-dial .dial-knob').first
    pan.focus();page.keyboard.press('End');wait('Math.abs(state.loops[0].pan-100)<.01')
    page.keyboard.press('Home');wait('Math.abs(state.loops[0].pan+100)<.01')
    box=pan.bounding_box()
    page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2)
    page.mouse.down();page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2-88)
    page.mouse.up();wait('state.loops[0].pan===0')
    pan.focus();page.keyboard.press('PageUp');wait('Math.abs(state.loops[0].pan-10)<.01')
    print('PASS: live stereo pan left/right, magnetic centre and keyboard adjustment')
    assert page.evaluate('''() => {
      const dial=panKnob(1);
      return [31.000003284,-44.999988,0].every(value=>{
        dial.sync(value);
        return dial.box.querySelector('.pan-label').textContent===(value===0?'C':value<0?'L':'R') && Number(dial.knob.getAttribute('aria-valuenow'))===value;
      });
    }''')
    api('command',dict(kind='scene',action='save',name='La mia scena'))
    wait('!state.scenes_busy && state.scenes.some(s => s.name === "La mia scena")')
    page.locator('#scene-name').fill('La mia scena')
    page.evaluate('() => { window.showSaveFilePicker=async options => {\n      window.proposedFilename=options.suggestedName;\n      return { createWritable: async () => ({ write: async blob => {window.savedArchiveBytes=blob.size}, close: async () => {} }) };\n    }}')
    page.locator('[data-scene="export"]').click()
    page.wait_for_function('() => window.savedArchiveBytes > 0')
    assert page.evaluate('window.proposedFilename')=='La mia scena.fxloop'
    api('command',dict(kind='loop-pan',loop=1,pan=-70))
    wait('Math.abs(state.loops[0].pan+70)<.01')
    api('command',dict(kind='scene',action='load',name='La mia scena'))
    wait('!state.scenes_busy && Math.abs(state.loops[0].pan-10)<.01')
    print('PASS: stereo pan restored from the native scene session')
    print('PASS: export asks for a destination and proposes the scene filename')
    for width,height in [(1500,1000),(1270,900),(1180,900),(1100,900),(981,900),(720,1000),(600,900),(390,844),(320,780)]:
        page.set_viewport_size(dict(width=width,height=height));page.wait_for_timeout(150)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'),width
        waiting=page.evaluate('''() => {
          const view=loopViews[1], rect=n=>JSON.stringify(n.getBoundingClientRect().toJSON());
          const before=[rect(view.card),rect(view.ring),rect(document.querySelector('.status-bar'))];
          renderLoopState(view,{ready:true,state:0,record_waiting:true},2);
          localNoticeUntil=0;updateDialog({...state,status:'Loop 2 · attesa Sync'});
          const result={stable:before.every((r,i)=>r===[rect(view.card),rect(view.ring),rect(document.querySelector('.status-bar'))][i]),
            kind:view.ring.dataset.kind,label:view.ring.getAttribute('aria-label'),
            animation:getComputedStyle(view.ring).animationName,notice:document.querySelector('#status').textContent,
            other:loopViews[0].card.classList.contains('record-waiting')};
          renderLoopState(view,view.data,2);updateDialog(state);return result;
        }''')
        assert waiting==dict(stable=True,kind='rec-wait',label='Ciclo loop 2 · REC: attesa Sync',
            animation='record-wait-pulse',notice='Loop 2 · attesa Sync',other=False),(width,waiting)
        recording=page.evaluate('''() => {
          const view=loopViews[1], rect=n=>JSON.stringify(n.getBoundingClientRect().toJSON());
          const before=[rect(view.card),rect(view.ring)];
          renderLoopState(view,{ready:true,state:2},2);
          const result={stable:before[0]===rect(view.card)&&before[1]===rect(view.ring),
            kind:view.ring.dataset.kind,animation:getComputedStyle(view.ring,'::after').animationName};
          renderLoopState(view,view.data,2);return result;
        }''')
        assert recording==dict(stable=True,kind='rec',animation='record-spin'),(width,recording)
        assert page.locator('.app-header .status-tools').count()==1
        assert page.locator('.status-bar .status-tools, .status-separator').count()==0
        assert page.locator('.chocolate-heading h2').inner_text()=='Chocolate'
        assert page.locator('.app-header').evaluate('n=>getComputedStyle(n).borderStyle')=='solid'
        boxes=bar.locator('button').evaluate_all('(nodes)=>nodes.map(n=>{const r=n.getBoundingClientRect();return [r.x,r.y,r.right,r.bottom]})')
        footer=page.locator('.status-bar').bounding_box()
        workspace=page.locator('.workspace')
        viewport=workspace.bounding_box()
        assert viewport['y']+viewport['height']<=footer['y']+.5,(width,viewport,footer)
        assert page.locator('.dock-label').inner_text()=='Comandi fissi'
        workspace.evaluate('n=>n.scrollTop=n.scrollHeight')
        last=page.locator('#loops .loop').last.bounding_box()
        assert last['y']+last['height']<=footer['y']+.5,(width,last,footer)
        assert page.locator('.status-bar').bounding_box()==footer
        page.screenshot(path=str(ROOT/f'.cache-build/chocolate-dock-bottom-{width}.png'))
        workspace.evaluate('n=>n.scrollTop=0')
        assert all(x>=0 and right<=width and y>=footer['y'] and bottom<height for x,y,right,bottom in boxes),(width,boxes)
        assert bar.evaluate('n=>n.scrollWidth<=n.clientWidth && n.scrollHeight<=n.clientHeight'),(width,bar.evaluate('n=>[n.scrollWidth,n.clientWidth,n.scrollHeight,n.clientHeight]'))
        for letter in 'ABCD':
            short,long=gesture(letter).bounding_box(),gesture(letter,True).bounding_box()
            assert abs(short['x']-long['x'])<1 and long['y']>=short['y']+short['height'],(width,letter,short,long)
            group=bar.locator(f'.chocolate-pedal[data-letter="{letter}"]')
            assert group.evaluate('n=>getComputedStyle(n).borderStyle')=='solid'
            assert group.locator('button strong').all_text_contents()==['Breve','Lungo']
            badge=group.locator('.chocolate-letter').bounding_box()
            assert abs(badge['width']-badge['height'])<.1
            assert group.locator('.chocolate-letter').inner_text()==letter
        assert all(size<=13 for size in page.locator('.post').evaluate_all('(nodes)=>nodes.map(n=>parseFloat(getComputedStyle(n).fontSize))'))
        for controls in page.locator('.module-controls:not(.master-controls)').all():
            circle,post,volume=(controls.locator(selector).bounding_box() for selector in ('.cycle','.post','.volume-dial'))
            assert circle['x']+circle['width']<=post['x'] and post['x']+post['width']<=volume['x'],(width,circle,post,volume)
            if controls.locator('.pan-dial').count():
                panbox=controls.locator('.pan-dial').bounding_box()
                assert post['x']+post['width']<=panbox['x'] and panbox['x']+panbox['width']<=volume['x'],(width,post,panbox,volume)
            assert abs(circle['y']+circle['height']/2-(volume['y']+volume['height']/2))<1
        circle,fade=page.locator('#master-cycle').bounding_box(),page.locator('#fade').bounding_box()
        assert circle['x']+circle['width']<fade['x'] and abs(circle['y']+circle['height']/2-(fade['y']+fade['height']/2))<1,(width,circle,fade)
        knob_sizes=page.locator('.module-controls .dial-knob').evaluate_all('(nodes)=>nodes.map(n=>{const r=n.getBoundingClientRect();return [r.width,r.height]})')
        assert len({round(w,2) for w,h in knob_sizes})==1,(width,knob_sizes)
        assert all(abs(w-h)<.1 and w>=34 for w,h in knob_sizes),(width,knob_sizes)
        assert page.locator('.pan-label').count()==4
        assert all(text in ('C','L','R') for text in page.locator('.pan-dial').all_text_contents())
        assert page.locator('.pan-dial').evaluate_all('''nodes=>nodes.every(n=>{
          const dial=n.querySelector('.dial-knob').getBoundingClientRect(),label=n.querySelector('.pan-label').getBoundingClientRect();
          return Math.abs(dial.x+dial.width/2-label.x-label.width/2)<.5 && Math.abs(dial.y+dial.height/2-label.y-label.height/2)<.5;
        })''')
        assert page.locator('.loop .module-controls').evaluate_all('''nodes=>nodes.every(n=>{
          const box=n.closest('.loop').getBoundingClientRect();
          return [...n.children].filter(child=>child.getClientRects().length).every(child=>{const r=child.getBoundingClientRect();return r.left>=box.left && r.right<=box.right;});
        })'''),width
        cards=page.locator('#loops .loop')
        assert cards.count()==4
        assert cards.locator('.context-title').all_text_contents()==[f'Loop {i}' for i in range(1,5)]
        if width>980:
            assert len({round(card.bounding_box()['y']) for card in cards.all()})==1
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
        actions=page.locator('#scene-actions button')
        assert actions.all_text_contents()==['Nuovo','Carica','Salva','Elimina','Importa','Esporta']
        assert page.locator('#scene-import').is_hidden()
        rectangles=actions.evaluate_all('(nodes)=>nodes.map(n=>{const r=n.getBoundingClientRect();return [r.x,r.y,r.width,r.height,n.scrollWidth,n.clientWidth]})')
        assert len({r[3] for r in rectangles})==1,(width,rectangles)
        assert all(r[0]>=0 and r[0]+r[2]<=width and r[4]<=r[5] for r in rectangles),(width,rectangles)
        for text in ['', 'Comando inviato', 'Errore: '+('dettagli lunghi '*150)]:
            page.locator('#status').evaluate('(n,text)=>n.textContent=text',text)
            current=page.locator('.status-bar').bounding_box()
            if not text:baseline=current
            assert current==baseline,(width,current,baseline)
            status=page.locator('#status').bounding_box()
            assert status['y']>=current['y'] and status['y']+status['height']<=current['y']+current['height'],(width,status,current)
            assert page.locator('.chocolate-footer #status').count()==1
        alignment = page.evaluate('''() => {
          const status=document.querySelector('#status'), connection=document.querySelector('#chocolate-connection');
          const textBottom=node=>{ const range=document.createRange(); range.selectNodeContents(node); return range.getBoundingClientRect().bottom; };
          status.textContent='Progetto salvato';
          const offset=textBottom(status)-textBottom(connection);
          status.textContent='Errore: '+ 'dettagli lunghi '.repeat(150);
          status.scrollTop=status.scrollHeight;
          return {offset,scrollable:status.scrollHeight>status.clientHeight && status.scrollTop>0};
        }''')
        assert abs(alignment['offset'])<.5 and alignment['scrollable'],(width,alignment)
        checks=page.evaluate('''() => {
          const panel=document.querySelector('#effects-panel'),chain=document.querySelector('#effect-chain');
          const box=()=>[panel.getBoundingClientRect().height,document.querySelector('#loops').getBoundingClientRect().y];
          const baseline=box(), results=[];
          for (const effects of [[],Array.from({length:12},(_,i)=>({slot:i,id:i,name:'Un nome effetto molto lungo su più righe '+i,enabled:true}))]) {
            renderEffects(chain,{effects,connected:false},'pre','Errore: '+'molti dettagli '.repeat(100));
            const first=chain.querySelector('.effect-card');
            results.push({geometry:box(),fits:!first||first.offsetTop+first.offsetHeight<=chain.clientHeight,
              nameFits:!first||first.querySelector('.effect-name').getBoundingClientRect().bottom<=first.querySelector('.toggle').getBoundingClientRect().top});
          }
          return {baseline,results};
        }''')
        assert all(r['geometry']==checks['baseline'] and r['fits'] and r['nameFits'] for r in checks['results']),(width,checks)
        page.screenshot(path=str(ROOT/f'.cache-build/chocolate-bar-{width}.png'),full_page=True)
        print('PASS viewport',width,'all eight gestures visible, stable status, complete first effect row and scrollable further rows')
    page.locator('[data-help="master"]').click()
    page.wait_for_selector('#modal[open]')
    assert page.locator('#modal').evaluate('n=>n.matches(":modal")')
    page.locator('#modal [data-dialog-part="modal-close"]').click()
    assert page.locator('.chocolate-bar #chocolate-connection').count()==1
    print('PASS: framed header tools, titled Chocolate frame, bottom-right connection, no separator lines and complete popup status')
    assert not errors,errors
    browser.close()
