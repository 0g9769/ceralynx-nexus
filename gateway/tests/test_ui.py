from __future__ import annotations
import http.server
import json
import pathlib
import socketserver
import threading
import re
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None  # UI browser acceptance is a separate optional self-hosted test, not backend suite

ROOT=pathlib.Path(__file__).resolve().parents[1]
class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):super().__init__(*args,directory=str(ROOT),**kwargs)
    def log_message(self,*args): pass
class Server(socketserver.ThreadingMixIn,http.server.HTTPServer):daemon_threads=True

def run():
    if sync_playwright is None:
        raise RuntimeError("UI acceptance requires installed free Playwright + Chromium on the test host; backend tests have no browser dependency")
    srv=Server(('127.0.0.1',0),Handler)
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    base=f'http://127.0.0.1:{srv.server_port}/index.html'
    html=(ROOT/'index.html').read_text()
    html=re.sub(r'<meta http-equiv="Content-Security-Policy"[^>]*>', '', html)
    html=html.replace('<link rel="stylesheet" href="./assets/nexus.css">','<style>'+ (ROOT/'assets/nexus.css').read_text() + '</style>')
    html=html.replace('<script defer src="./assets/seed.js"></script>','').replace('<script defer src="./assets/migration.js"></script>','').replace('<script defer src="./assets/app.js"></script>','')
    html=html.replace('</body>','<script>'+ (ROOT/'assets/seed.js').read_text() + '</script><script>'+ (ROOT/'assets/migration.js').read_text() + '</script><script>'+ (ROOT/'assets/app.js').read_text() + '</script></body>')
    report={}
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True,executable_path='/usr/bin/chromium',args=['--no-sandbox','--disable-dev-shm-usage'])
            for viewport,label in [({'width':1440,'height':920},'desktop'),({'width':393,'height':852},'pixel9a')]:
                page=browser.new_page(viewport=viewport,accept_downloads=True,reduced_motion='reduce')
                errors=[]
                page.on('pageerror',lambda err:errors.append(str(err)))
                page.evaluate("Object.defineProperty(window, 'localStorage', {configurable:true, value:{getItem:(k) => (window.__store||{})[k]||null, setItem:(k,v) => {window.__store ??= {};window.__store[k]=v;}}})")
                page.set_content(html,wait_until='load')
                page.get_by_role('heading',name='The entire operation. One command centre.').wait_for()
                assert page.locator('main .kpi').count()>=4
                assert page.get_by_text('50',exact=True).count()>=1
                page.screenshot(path=str(ROOT/f'evidence/nexus-v4-{label}-overview.png'),full_page=True)
                if label=='desktop':
                    # Verify navigation and real registry content.
                    page.locator('a.nav-link[href="#surfaces"]').click()
                    page.get_by_role('heading',name='Fewer surfaces. More capability.').wait_for()
                    assert page.locator('.surface-card').count()==18,page.locator('.surface-card').count()
                    page.screenshot(path=str(ROOT/'evidence/nexus-v4-consolidation.png'),full_page=True)
                    page.get_by_role('button',name='Import legacy Site / KEX data').click()
                    page.locator('#legacy-file').set_input_files(files={ 'name':'site-foundry.json', 'mimeType':'application/json', 'buffer':json.dumps({'schema_version':'kernel.site-foundry.inventory/v1','records':[{'id':'old-surface','name':'Legacy verified-sounding Site','platform':'ChatGPT Sites','evidence':'SCREENSHOT_OBSERVED','stage':'READY','ref':'not assessed','owner':'unknown'}]}).encode('utf-8') })
                    page.get_by_role('button',name='Validate & import read-only').click()
                    page.locator('.modal').wait_for(state='hidden')
                    assert page.get_by_text('1 retained archival import').count()>0
                    assert 'non-authoritative' in page.locator('main').inner_text()
                    page.locator('.archive-detail summary').first.click()
                    assert page.get_by_text('Legacy verified-sounding Site').count()>0
                    page.screenshot(path=str(ROOT/'evidence/nexus-v4-legacy-import.png'),full_page=True)
                    page.locator('.archive-detail summary').first.click()
                    page.get_by_role('button',name='Import legacy Site / KEX data').click()
                    page.locator('#legacy-file').set_input_files(files={'name':'site-foundry.json','mimeType':'application/json','buffer':json.dumps({'schema_version':'kernel.site-foundry.inventory/v1','records':[{'id':'old-surface','name':'Legacy verified-sounding Site','platform':'ChatGPT Sites','evidence':'SCREENSHOT_OBSERVED','stage':'READY','ref':'not assessed','owner':'unknown'}]}).encode('utf-8')})
                    page.get_by_role('button',name='Validate & import read-only').click()
                    page.locator('#form-error').get_by_text('Identical archive already imported').wait_for(timeout=2500)
                    page.locator('[data-action="close-modal"]').click()
                    page.locator('#surface-lane').select_option('tools')
                    assert page.locator('.surface-card').count()==1
                    page.locator('#surface-lane').select_option('all')
                    page.get_by_role('button',name='Integration plan ↗').first.click()
                    assert page.get_by_text('Retirement').count()>0 or page.get_by_text('Original retirement').count()>0
                    page.locator('[data-action="close-modal"]').click()
                    page.locator('a.nav-link[href="#toolforge"]').click()
                    page.locator('.tool-card').first.wait_for()
                    assert page.locator('.tool-card').count()==28
                    page.locator('#tool-search').fill('runner')
                    assert 0<page.locator('.tool-card').count()<28
                    page.locator('#tool-search').fill('')
                    page.locator('a.nav-link[href="#sources"]').click()
                    page.locator('#source-results').wait_for()
                    assert page.locator('#source-results tbody tr').count()==20
                    page.locator('#source-search').fill('GitHub run')
                    assert page.locator('#source-results tbody tr').count()==10
                    page.locator('a.nav-link[href="#missions"]').click()
                    page.locator('#mission-results').wait_for()
                    assert page.locator('#mission-results tbody tr').count()==8
                    page.get_by_role('button',name='+ Add mission').click()
                    page.locator('input[name="title"]').fill('Commercial accessibility acceptance')
                    page.locator('textarea[name="next"]').fill('Verify Pixel and desktop keyboard acceptance with signed receipts')
                    page.get_by_role('button',name='Create planned mission').click()
                    assert page.locator('#mission-results tbody tr').count()==9
                    # Reload must preserve local operator changes.
                    page.set_content(html,wait_until='load')
                    assert page.locator('#mission-results tbody tr').count()==9
                    page.keyboard.press('Control+k')
                    assert page.locator('#command-overlay').is_visible()
                    page.locator('#command-input').fill('release')
                    assert page.locator('.command-item').count()>=1
                    page.keyboard.press('Escape')
                    assert page.locator('#command-overlay').is_hidden()
                    page.locator('a.nav-link[href="#roadmap"]').click()
                    page.locator('.roadmap-item').first.wait_for()
                    assert page.locator('.roadmap-item').count()==50
                    page.get_by_role('button',name='Create mission ↗').first.click()
                    page.locator('textarea[name="notes"]').fill('Implement accessible keyboard navigation and produce browser acceptance evidence')
                    page.get_by_role('button',name='Create planned mission').click()
                    assert page.locator('.roadmap-item').count()==50
                    page.locator('a.nav-link[href="#assurance"]').click()
                    page.get_by_role('heading',name='Trust is a recorded decision.').wait_for()
                    assert 'No live lease authority' in page.locator('main').inner_text()
                    page.locator('a.nav-link[href="#activity"]').click()
                    page.get_by_role('heading',name='Every local decision has a trail.').wait_for()
                    assert page.get_by_text('mission.create',exact=True).count()>0
                    report[label]={'siteCandidates':18,'toolBlueprints':28,'observations':20,'starterJobs':8,'operatorJobCreated':True,'persistedAfterReload':True,'roadmapTranches':50,'commandPalette':True,'javascriptErrors':errors}
                else:
                    assert page.locator('#mobile-nav').is_visible()
                    assert page.locator('#sidebar').bounding_box()['x'] < -100
                    page.locator('#mobile-nav a[href="#fleet"]').click()
                    page.get_by_role('heading',name='The fleet, without guesswork.').wait_for()
                    assert page.locator('.device-card').count()==7
                    page.screenshot(path=str(ROOT/'evidence/nexus-v4-pixel-fleet.png'),full_page=True)
                    # Touch-first hamburger opens detailed navigation.
                    page.locator('#menu-toggle').click()
                    assert 'show-menu' in page.locator('#shell').get_attribute('class')
                    page.locator('#sidebar a.nav-link[href="#missions"]').click()
                    page.get_by_role('heading',name='Mission control').wait_for()
                    assert 'show-menu' not in page.locator('#shell').get_attribute('class')
                    # No horizontal screen-wide overflow.
                    body_width=page.evaluate('document.documentElement.scrollWidth')
                    assert body_width<=viewport['width']+2,(body_width,viewport)
                    report[label]={'mobileTabs':5,'deviceCards':7,'menuToggles':True,'horizontalOverflow':False,'javascriptErrors':errors}
                assert not errors,errors
                page.close()
            browser.close()
    finally:
        srv.shutdown()
    out=ROOT/'evidence/browser-acceptance.json'
    out.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
if __name__=='__main__':run()
