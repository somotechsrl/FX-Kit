"""Check independent tool windows, nested modality and stable PRE layout against a disposable probe."""
import json,os,time
from pathlib import Path
from playwright.sync_api import sync_playwright
root=Path(__file__).resolve().parents[1];s=json.loads(Path(os.environ.get('FX_KIT_QA_SESSION',root/'.cache-build/web-qa-session.json')).read_text())
env={k:v for k,v in os.environ.items() if k not in ('LD_LIBRARY_PATH','GTK_PATH','GI_TYPELIB_PATH','GSETTINGS_SCHEMA_DIR')}
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path='/usr/bin/google-chrome',headless=True,args=['--no-sandbox','--disable-dev-shm-usage'],env=env)
 context=browser.new_context(viewport=dict(width=1500,height=1000))
 page=context.new_page();errors=[];context.on('page',lambda child:child.on('pageerror',lambda e: errors.append(str(e))))
 page.on('pageerror',lambda e: errors.append(str(e)))
 page.goto(s['origin']+'/?lang=it#'+s['token']);page.wait_for_selector('#chocolate-legend button');page.wait_for_timeout(500)
 def command(payload):
  return page.evaluate('''async ({origin,token,payload}) => {const r=await fetch(origin+'/api/command',{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:JSON.stringify(payload)});if(!r.ok)throw Error(await r.text());return r.json()}''',dict(origin=s['origin'],token=s['token'],payload=payload))
 with page.expect_popup() as popup:page.locator('#routing-open').click()
 routes=popup.value;routes.wait_for_selector('.routing-views');assert routes.locator('#modal').evaluate("n=>n.open&&!n.matches(':modal')")
 page.locator('.context-title[data-context="0"]').click();page.wait_for_function('() => state.selected === 0')
 assert routes.locator('.routing-frame').is_visible()
 routes.get_by_role('button',name='Matrice JACK',exact=True).click();routes.wait_for_selector('.routing-matrix')
 page.locator('.context-title[data-context="drums"]').click();page.wait_for_function('() => state.selected === "drums"')
 print('PASS: Routings and Main remain simultaneously usable, including the routing matrix')
 with page.expect_popup() as popup:page.locator('[data-help="master"]').click()
 help_window=popup.value;help_window.wait_for_selector('#modal[open]');assert help_window.locator('#modal').evaluate("n=>!n.matches(':modal')")
 help_window.locator('#modal-close').click();help_window.wait_for_event('close') if not help_window.is_closed() else None
 print('PASS: first-level information window is non-modal')
 with page.expect_popup() as popup:page.locator('#effect-chain .effect-name').first.click()
 params=popup.value;params.wait_for_selector('.parameter-grid');assert params.locator('#modal').evaluate("n=>!n.matches(':modal')")
 params.locator('#modal-close').click()
 print('PASS: first-level PRE parameters are non-modal')
 with page.expect_popup() as popup:page.locator('.loop .post').first.click()
 post=popup.value;post.wait_for_selector('#post-power')
 if not post.evaluate('state.post_fx["1"].enabled'):post.locator('#post-power').click()
 post.locator('#post-device').select_option('guitarix');post.wait_for_selector('#post-chain .effect-name',timeout=30000)
 post.locator('#post-chain .effect-name').first.click();post.wait_for_selector('dialog[id^="detail-dialog-"] .parameter-grid',timeout=30000)
 assert post.locator('dialog[id^="detail-dialog-"]').evaluate("n=>n.matches(':modal')")
 assert post.locator('#modal').evaluate('n=>n.open')
 post.locator('dialog[id^="detail-dialog-"] [data-dialog-part="modal-close"]').click()
 assert post.locator('#post-chain').is_visible() and post.evaluate('modalKind')=='post'
 post.locator('#modal-close').click()
 print('PASS: second-level parameters stay modal; closing them restores the POST FX parent')
 for driver in ['gfx','guitarix']:
  baseline=page.locator('#effects-panel').bounding_box();loop_top=page.locator('#loops').bounding_box()['y']
  page.locator('#device').select_option(driver)
  for attempt in range(300):
   assert page.locator('#effects-panel').bounding_box()==baseline,(driver,baseline,page.locator('#effects-panel').bounding_box())
   assert page.locator('#loops').bounding_box()['y']==loop_top
   if page.evaluate('(driver)=>state.effects.device===driver&&!state.effects.pending',driver):break
   page.wait_for_timeout(80)
  else:raise AssertionError('Driver switch timed out: '+driver)
 print('PASS: real PRE driver changes preserve panel height and loop position')
 for width,height in [(1500,1000),(1100,900),(720,1000),(390,844),(320,780)]:
  page.set_viewport_size(dict(width=width,height=height));page.wait_for_timeout(150)
  assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'),width
  checks=page.evaluate('''() => {const panel=document.querySelector('#effects-panel'), chain=document.querySelector('#effect-chain');const box=()=>{const r=panel.getBoundingClientRect();return [r.height,document.querySelector('#loops').getBoundingClientRect().y]};const baseline=box();const results=[];for(const effects of [[],Array.from({length:12},(_,i)=>({slot:i,id:i,name:'Un nome effetto molto lungo su più righe '+i,enabled:true}))]){renderEffects(chain,{effects,connected:false},'pre','Errore: '+ 'molti dettagli '.repeat(100));results.push(box())}return {baseline,results}}''')
  assert all(r==checks['baseline'] for r in checks['results']),(width,checks)
  page.screenshot(path=str(root/f'.cache-build/tool-windows-{width}.png'),full_page=True)
  print('PASS viewport',width,'stable PRE during empty, long error and twelve effects')
 routes.close()
 assert not errors,errors
 browser.close()
