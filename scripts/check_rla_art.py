"""Inspect the published icon registry, delivery images and local UX prototype."""

import json
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / '.local/ux-evidence/rla'
OUT.mkdir(parents=True, exist_ok=True)
registry = json.loads((ROOT / 'backend/app/data/role-icons.json').read_text())
rows = []
for key, item in registry.items():
    image = ROOT / 'frontend/public' / item['path'].lstrip('/')
    with Image.open(image) as picture:
        assert picture.size == (128, 128) and picture.mode == 'RGBA'
        assert picture.getextrema()[3][0] == 0
    assert image.stat().st_size < 64 * 1024
    if item['version'] == 2:
        source = ROOT / 'docs/art-source/v2' / f'role-{key}-source.png'
        with Image.open(source) as original:
            assert original.mode == 'RGBA' and original.getextrema()[3][0] == 0
    previews = ''.join(
        f'<img style="width:{size}px;height:{size}px" src="{image.as_uri()}">'
        for size in (24, 32, 48, 128)
    )
    rows.append(f'<div><b>{key}</b>{previews}</div>')
gallery = OUT / 'gallery.html'
gallery.write_text(
    '<style>body{background:#313338;color:white;font:14px system-ui;display:grid;grid-template-columns:1fr 1fr;gap:8px}body>div{display:flex;gap:12px;align-items:center;padding:8px;background:#232428}b{width:80px}img{object-fit:contain;image-rendering:pixelated}</style>'
    + ''.join(rows)
)
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, args=['--no-sandbox', '--disable-dev-shm-usage'])
    page = browser.new_page(viewport={'width': 1100, 'height': 1000})
    page.goto(gallery.as_uri())
    page.screenshot(path=str(OUT / 'icon-gallery.png'), full_page=True)
    page.evaluate(
        "document.body.style.background='#eee';document.querySelectorAll('body>div').forEach(e=>{e.style.background='#fff';e.style.color='#232428'})"
    )
    page.screenshot(path=str(OUT / 'icon-gallery-light.png'), full_page=True)
    checks = []
    for width, height in [(1440, 900), (1024, 768), (390, 844), (320, 740)]:
        page.set_viewport_size({'width': width, 'height': height})
        page.goto((ROOT / 'docs/role-library/wireframes.html').as_uri())
        for scene in ['templates', 'mine', 'editor', 'empty', 'error', 'create']:
            page.locator('#scene').select_option(scene)
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'), (width, scene)
            assert page.locator('main').evaluate(
                '(e)=>e.getBoundingClientRect().bottom<=innerHeight+1'
            )
            if scene == 'editor':
                page.get_by_role('button', name='Thêm role', exact=True).click()
                expect(page.get_by_role('dialog')).to_be_visible()
                assert page.locator('.footer').evaluate(
                    '(e)=>e.getBoundingClientRect().bottom<=innerHeight'
                )
                page.keyboard.press('Tab')
                page.keyboard.press('Escape')
                expect(page.get_by_role('dialog')).not_to_be_visible()
            checks.append([width, scene])
        page.screenshot(path=str(OUT / f'wireframe-{width}.png'))
    browser.close()
(OUT / 'art-prototype.json').write_text(
    json.dumps({'icons': len(registry), 'states': checks}, indent=2)
)
print(f'PASS {len(registry)} registry icons; {len(checks)} prototype states')
