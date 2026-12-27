import json
from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
    b=pw.chromium.launch(channel='chromium',headless=True,args=['--use-angle=gl-egl','--ignore-gpu-blocklist'])
    p=b.new_page(viewport={'width':800,'height':640}); p.on('console',lambda m:print('console',m.type,m.text[:300])); p.on('pageerror',lambda e:print('pageerror',e))
    p.goto('http://127.0.0.1:47613/plugin-proof/index.html'); p.wait_for_function('window.done',timeout=20000)
    print(json.dumps(p.evaluate('R'))); p.screenshot(path='shots/plugin-proof.png'); b.close()
