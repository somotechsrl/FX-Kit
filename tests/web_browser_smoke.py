"""Browser QA against the disposable web_runtime_probe session.

Install Playwright in a test virtualenv, copy the probe's private session
metadata to .cache-build/web-qa-session.json, then run this script.
Uses the workstation Chromium installation; no runtime app dependency.
"""
import json,os,time
from pathlib import Path
from playwright.sync_api import sync_playwright
root=Path(__file__).resolve().parents[1]
session=json.loads((root/'.cache-build/web-qa-session.json').read_text())
env={k:v for k,v in os.environ.items() if k not in ('LD_LIBRARY_PATH','GTK_PATH','GI_TYPELIB_PATH','GSETTINGS_SCHEMA_DIR')}
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path='/usr/bin/google-chrome',headless=True,args=['--no-sandbox','--disable-dev-shm-usage'],env=env)
 page=browser.new_page(viewport={'width':1500,'height':1000},device_scale_factor=1)
 errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.on('console',lambda msg:errors.append(msg.text) if msg.type=='error' else None)
 page.goto(session['origin']+'/#'+session['token']);page.wait_for_selector('.loop');page.wait_for_timeout(1200)
 for width,height in [(1500,1000),(1100,900),(720,1000),(390,844),(320,780)]:
  page.set_viewport_size({'width':width,'height':height});page.wait_for_timeout(250)
  dims=page.evaluate('({width:innerWidth,scroll:document.documentElement.scrollWidth})')
  print('viewport',width,dims)
  assert dims['scroll']<=width,dims
  circles=page.locator('.help').evaluate_all('(nodes)=>nodes.map(n=>{const r=n.getBoundingClientRect();return [r.width,r.height]})')
  assert all(abs(w-h)<.1 for w,h in circles),circles
  for msg in ['', 'Comando inviato', 'Errore: '+('test lungo '*100)]:
   page.locator('#status').evaluate('(n,text)=>n.textContent=text',msg)
   current=page.locator('.status-bar').bounding_box()
   if not msg:baseline=current
   assert current==baseline,(current,baseline)
  page.screenshot(path=str(root/f'.cache-build/web-{width}.png'),full_page=True)
 page.set_viewport_size({'width':1500,'height':1000})
 page.get_by_role('button',name='Routings',exact=True).click();page.wait_for_timeout(500)
 print('routing rows',page.locator('tbody tr').count())
 page.get_by_role('button',name='Chiudi finestra').click()
 page.get_by_role('button',name='Tuner',exact=True).click();page.wait_for_timeout(500)
 assert page.locator('#tuner-note').is_visible()
 page.get_by_role('button',name='Chiudi finestra').click()
 # The same parameter definition must reopen after each request, even when
 # no value changed; the shared revision distinguishes fresh replies.
 for _ in range(2):
  page.locator('.effect-card .effect-name').first.click()
  page.wait_for_selector('.parameter-grid input, .parameter-grid select')
  for message in ['', 'Errore: '+('dettagli '*100)]:
   page.locator('#status').evaluate('(n,text)=>n.textContent=text',message)
   current=page.locator('.status-bar').bounding_box()
   if not message:baseline=current
   assert current==baseline
  page.get_by_role('button',name='Chiudi finestra').click()
 print('errors',errors)
 assert not errors,errors
 browser.close()
