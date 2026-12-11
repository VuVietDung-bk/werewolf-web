"""Exercise the home design prototype through Chromium; block HTTP/HTTPS."""
import json
from pathlib import Path
import re
import traceback
from urllib.parse import parse_qs, urlparse, urlencode

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
URL = (ROOT / 'wireframes.html').as_uri()
OUT = ROOT.parents[1] / '.local/ux-evidence/latest/prototype-home'


def main():
    checks, errors, network = [], [], []
    failure = None
    (OUT / 'screenshots').mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=['--no-sandbox', '--disable-dev-shm-usage'])
        context = browser.new_context(viewport={'width': 1440, 'height': 900})

        def block(route):
            network.append(route.request.url)
            route.abort()

        context.route(re.compile(r'^https?://'), block)
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.set_default_timeout(5000)

        def load(scene='guest', width=1440, height=900):
            page.set_viewport_size({'width': width, 'height': height})
            page.goto(f'{URL}?scene={scene}')
            page.locator('#main h1').wait_for()
            page.wait_for_timeout(80)

        def shot(name):
            page.screenshot(path=str(OUT / 'screenshots' / f'{name}.png'))

        def outcome(value):
            page.get_by_label('Kết quả gửi mô phỏng', exact=True).select_option(value)

        try:
            scenes = ['guest', 'empty', 'active-host', 'active-player', 'paused', 'history',
                      'many-history', 'loading', 'offline', 'expired']
            for width, height in [(1440, 900), (1024, 768), (390, 844), (320, 740)]:
                for scene in scenes:
                    load(scene, width, height)
                    metrics = page.evaluate('''() => ({width:innerWidth,height:innerHeight,
                      pageWidth:document.documentElement.scrollWidth,
                      pageHeight:document.documentElement.scrollHeight,
                      main:document.querySelector('#main').getBoundingClientRect().toJSON()})''')
                    assert metrics['pageWidth'] <= width, (scene, metrics)
                    assert metrics['pageHeight'] <= height, (scene, metrics)
                    if scene in ('active-host', 'active-player', 'paused'):
                        button = page.get_by_role('button', name='Tiếp tục', exact=True)
                        box = button.bounding_box()
                        assert box and box['y'] >= 0 and box['y'] + box['height'] <= height, (scene, box)
                        assert not page.get_by_role('button', name='Tạo phòng', exact=True).count()
                        assert not page.locator('form').count()
                    if scene == 'loading':
                        assert page.locator('form').count() == 0
                        assert 'Bạn chưa có phòng nào' not in page.locator('#main').inner_text()
                    if scene in ('guest', 'active-host') or (width in (1440, 390) and scene in ('empty', 'history', 'offline')):
                        shot(f'{scene}-{width}')
                checks.append({'case': f'layout-{width}', 'result': 'pass', 'scenes': len(scenes)})

            load()
            page.get_by_role('button', name='Vào phòng', exact=True).click()
            assert page.locator('#entry-name').get_attribute('aria-invalid') == 'true'
            assert page.locator('#entry-name').evaluate('(e)=>e===document.activeElement')
            page.get_by_label('Tên hiển thị', exact=True).fill('Mai')
            page.get_by_label('Mã phòng', exact=True).fill('abcd-123')
            page.get_by_role('button', name='Vào phòng', exact=True).click()
            assert page.locator('#entry-consent-error').inner_text()
            assert page.locator('#entry-consent').evaluate('(e)=>e===document.activeElement')
            page.get_by_role('checkbox').check()
            outcome('full')
            page.get_by_role('button', name='Vào phòng', exact=True).click()
            page.locator('#entry-server-error').get_by_text('Phòng đã hết ghế.', exact=False).wait_for()
            assert page.get_by_label('Mã phòng', exact=True).input_value() == 'ABCD-123'
            assert page.get_by_role('checkbox').is_checked()
            assert page.locator('#entry-name').get_attribute('readonly') is not None
            assert page.get_by_role('button', name='Tài khoản: Mai', exact=True).count() > 0
            shot('guest-join-error')
            checks.append({'case': 'join-validation-consent-legacy-code-retained-guest', 'result': 'pass'})

            outcome('success')
            page.get_by_role('button', name='Vào phòng', exact=True).click()
            page.wait_for_url(re.compile(r'.*/ux-1/wireframes\.html.*'))
            parsed = parse_qs(urlparse(page.url).query)
            assert parsed['actor'] == ['player'] and parsed['stage'] == ['lobby']
            checks.append({'case': 'join-success-uses-existing-room-prototype', 'result': 'pass'})

            for code in ['missing', 'closed', 'rate', 'network']:
                load('empty')
                page.get_by_role('button', name='Vào bằng mã', exact=True).click()
                page.get_by_label('Mã phòng', exact=True).fill('ABCD123456789012')
                page.get_by_role('checkbox').check()
                outcome(code)
                page.get_by_role('button', name='Vào phòng', exact=True).click()
                page.wait_for_function("document.querySelector('#join-server-error').textContent.length > 0")
                assert page.get_by_label('Mã phòng', exact=True).input_value() == 'ABCD123456789012'
                assert page.locator('#dialog').evaluate('(d)=>d.open')
            checks.append({'case': 'room-errors-and-max-length-code-keep-form', 'result': 'pass'})

            load('empty', 390, 844)
            page.get_by_role('button', name='Tạo phòng', exact=True).click()
            page.get_by_label('Tên phòng', exact=True).fill('Phòng thử bố cục')
            page.get_by_label('Số ghế người chơi', exact=True).fill('31')
            page.get_by_role('button', name='Tạo phòng', exact=True).last.click()
            assert page.locator('#create-seats-error').inner_text()
            page.get_by_label('Số ghế người chơi', exact=True).fill('2')
            outcome('network')
            page.get_by_role('button', name='Tạo phòng', exact=True).last.click()
            page.locator('#create-server-error').get_by_text('Chưa kết nối được.', exact=False).wait_for()
            shot('create-dialog-390')
            for _ in range(12):
                page.keyboard.press('Tab')
                assert page.locator(':focus').evaluate('(e)=>!!e.closest("dialog")')
            page.keyboard.press('Escape')
            assert not page.locator('#dialog').evaluate('(d)=>d.open')
            assert page.get_by_role('button', name='Tạo phòng', exact=True).evaluate('(e)=>e===document.activeElement')
            page.get_by_role('button', name='Tạo phòng', exact=True).click()
            assert page.get_by_label('Tên phòng', exact=True).input_value()== 'Phòng thử bố cục'
            assert page.get_by_label('Số ghế người chơi', exact=True).input_value() == '2'
            checks.append({'case': 'create-bounds-draft-focus-escape-mobile', 'result': 'pass'})

            load('guest')
            page.get_by_role('button', name='Tạo phòng', exact=True).click()
            dialog = page.get_by_role('dialog')
            dialog.get_by_label('Tên hiển thị', exact=True).fill('Quản trò thử')
            dialog.get_by_label('Tên phòng', exact=True).fill('Phòng của nhóm bạn')
            dialog.get_by_label('Số ghế người chơi', exact=True).fill('30')
            dialog.get_by_role('button', name='Tạo phòng', exact=True).click()
            page.wait_for_url(re.compile(r'.*/ux-1/wireframes\.html.*'))
            parsed = parse_qs(urlparse(page.url).query)
            assert parsed['actor'] == ['host'] and parsed['stage'] == ['lobby']
            assert parsed['room'] == ['Phòng của nhóm bạn']
            assert page.locator('.room-label').inner_text() == 'Phòng của nhóm bạn'
            page.locator('#room-menu').click()
            assert page.locator('#dialog-title').inner_text() == 'Phòng của nhóm bạn'
            assert 'MOCKROOM1234' in page.locator('#copy-code').inner_text()
            checks.append({'case': 'guest-create-room-max-seats-opens-host-lobby', 'result': 'pass'})

            load('active-host')
            page.get_by_role('button', name='Tài khoản: Linh', exact=True).click()
            page.get_by_role('button', name='Đăng xuất…', exact=True).click()
            assert page.locator('dialog[open]').count() == 1
            assert 'Quyền quản trò' in page.get_by_role('dialog').inner_text()
            assert page.get_by_role('button', name='Giữ phiên', exact=True).evaluate('(e)=>e===document.activeElement')
            shot('logout-warning')
            page.keyboard.press('Escape')
            assert page.get_by_role('button', name='Tiếp tục', exact=True).is_visible()
            page.get_by_role('button', name='Tài khoản: Linh', exact=True).click()
            page.get_by_role('button', name='Đăng xuất…', exact=True).click()
            page.get_by_role('button', name='Đăng xuất phiên khách', exact=True).click()
            assert page.get_by_label('Tên hiển thị', exact=True).is_visible()
            assert page.get_by_role('button', name='Tiếp tục', exact=True).count() == 0
            checks.append({'case': 'guest-logout-single-warning-and-safe-default', 'result': 'pass'})

            load('many-history', 320, 740)
            page.get_by_role('button', name='Lịch sử', exact=True).click()
            assert page.locator('[data-room-series]').count() == 24
            page.get_by_label('Tìm phòng', exact=True).fill('gio lam')
            assert page.locator('[data-room-series]').count() == 1
            assert page.locator('#history-count').inner_text() == '1 phòng'
            page.get_by_label('Tìm phòng', exact=True).fill('khong co ten nay')
            assert page.get_by_text('Không có phòng phù hợp.', exact=False).is_visible()
            checks.append({'case': 'history-many-independent-scroll-and-unaccented-search', 'result': 'pass'})

            load('history')
            page.get_by_role('button', name='Xem lịch sử Phòng của Linh', exact=True).click()
            assert page.get_by_role('dialog').get_by_role('button', name='Xem nhật ký', exact=False).count() == 3
            shot('history-rounds-dialog')
            page.get_by_role('button', name='Xem nhật ký ván 2', exact=True).click()
            page.wait_for_url(re.compile(r'.*/ux-1/wireframes\.html.*'))
            assert urlparse(page.url).fragment == 'management/history'
            assert parse_qs(urlparse(page.url).query)['stage'] == ['finished']
            assert parse_qs(urlparse(page.url).query)['room'] == ['Phòng của Linh']
            assert parse_qs(urlparse(page.url).query)['game'] == ['2']
            assert page.locator('.room-label').inner_text() == 'Phòng của Linh'
            checks.append({'case': 'grouped-rounds-open-transcript-layout', 'result': 'pass'})

            load('active-player', 320, 740)
            page.get_by_role('button', name='Xem mã phòng', exact=True).click()
            assert page.get_by_role('textbox', name='Mã phòng', exact=True).input_value() == 'WOLFMOON1234'
            page.get_by_role('button', name='Sao chép mã phòng', exact=True).click()
            page.wait_for_function("document.querySelector('#copy-feedback').textContent.length>0")
            page.keyboard.press('Escape')
            checks.append({'case': 'code-copy-or-manual-fallback-mobile', 'result': 'pass'})

            load('offline')
            assert page.get_by_role('button', name='Tiếp tục', exact=True).count() == 0
            page.get_by_role('button', name='Thử lại', exact=True).click()
            assert page.get_by_role('button', name='Tiếp tục', exact=True).is_visible()
            checks.append({'case': 'load-error-is-not-empty-and-retry-recovers', 'result': 'pass'})

            load('empty')
            page.get_by_role('button', name='Vào bằng mã', exact=True).click()
            page.get_by_label('Mã phòng', exact=True).fill('WOLFMOON1234')
            page.get_by_role('checkbox').check()
            outcome('conflict')
            page.get_by_role('button', name='Vào phòng', exact=True).click()
            page.get_by_role('button', name='Tiếp tục', exact=True).wait_for()
            assert page.locator('dialog[open]').count() == 0
            assert page.get_by_role('button', name='Tạo phòng', exact=True).count() == 0
            checks.append({'case': 'conflict-restores-current-room-no-second-room', 'result': 'pass'})

            load('active-host')
            page.get_by_role('button', name='Tiếp tục', exact=True).click()
            page.wait_for_url(re.compile(r'.*/ux-1/wireframes\.html.*'))
            assert parse_qs(urlparse(page.url).query)['actor'] == ['host']
            assert parse_qs(urlparse(page.url).query)['room'] == ['Phòng của Linh']
            assert page.locator('.room-label').inner_text() == 'Phòng của Linh'
            page.locator('#room-menu').click()
            assert page.locator('#dialog-title').inner_text() == 'Phòng của Linh'
            assert 'WOLFMOON1234' in page.locator('#copy-code').inner_text()
            page.keyboard.press('Escape')
            shot('transition-existing-room')
            checks.append({'case': 'resume-opens-existing-room-design', 'result': 'pass'})
            load('empty', 390, 844)
            page.get_by_role('button', name='Tạo phòng', exact=True).click()
            name = 'W' * 20
            assert len(name) == 20
            field = page.get_by_label('Tên phòng', exact=True)
            field.fill('')
            assert page.locator('#create-room-count').inner_text() == '0/20'
            field.fill(name)
            assert field.get_attribute('maxlength') == '40'
            assert page.locator('#create-room-count').inner_text() == '20/20'
            field.press('End')
            field.type('x')
            assert field.input_value() == name
            shot('room-name-counter-390')
            page.get_by_role('button', name='Tạo phòng', exact=True).last.click()
            page.wait_for_url(re.compile(r'.*/ux-1/wireframes\.html.*'))
            assert parse_qs(urlparse(page.url).query)['room'] == [name]
            assert page.locator('.room-label').inner_text() == name
            checks.append({'case': 'create-room-name-visible-counter-and-20-character-cap', 'result': 'pass'})

            room_url = (ROOT.parent / 'ux-1' / 'wireframes.html').as_uri()
            for width, height in [(1440, 900), (1024, 768), (390, 844), (320, 740)]:
                page.set_viewport_size({'width': width, 'height': height})
                page.goto(room_url + '?' + urlencode({'room': name, 'code': 'NAME12345678', 'actor': 'host', 'stage': 'lobby'}))
                label = page.locator('.room-label')
                assert label.inner_text() == name and label.is_visible()
                assert page.locator('#room-menu').get_attribute('title') == name
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                assert page.evaluate('document.documentElement.scrollHeight<=innerHeight')
                assert label.evaluate('(e)=>getComputedStyle(e).textOverflow') == 'ellipsis'
                if width == 320:
                    assert label.evaluate('(e)=>e.scrollWidth>e.clientWidth')
                if width == 320:
                    shot('room-name-header-320')
                page.locator('#room-menu').click()
                assert page.locator('#dialog-title').inner_text() == name
                assert page.locator('#dialog').evaluate('(e)=>e.scrollWidth<=e.clientWidth')
                if width == 390:
                    shot('room-name-menu-390')
                page.keyboard.press('Escape')
            checks.append({'case': 'room-name-ellipsis-mobile-visible-full-menu-four-viewports', 'result': 'pass'})

            page.get_by_role('button', name='Quản lý', exact=True).click()
            assert page.locator('#center h2').inner_text() == name
            page.locator('#room-settings').click()
            field = page.get_by_label('Tên phòng', exact=True)
            assert field.input_value() == name
            assert page.locator('#room-name-count').inner_text() == '20/20'
            field.fill('   ')
            page.get_by_role('button', name='Lưu', exact=True).click()
            assert page.locator('#room-name-error').inner_text()
            assert field.evaluate('(e)=>e===document.activeElement')
            changed = '<b>Mai & bạn</b>'
            field.fill(changed)
            assert page.locator('#room-name-count').inner_text() == str(len(changed))+'/20'
            page.get_by_role('button', name='Lưu', exact=True).click()
            assert page.locator('.room-label').inner_text() == changed
            assert page.locator('.room-label b').count() == 0
            assert page.locator('#center h2').inner_text() == changed
            assert page.locator('#center h2 b').count() == 0
            page.reload()
            assert page.locator('.room-label').inner_text() == changed
            page.locator('#room-menu').click()
            assert page.locator('#dialog-title').inner_text() == changed
            checks.append({'case': 'room-rename-validation-consistency-reload-and-escaped-text', 'result': 'pass'})
            assert not errors, errors
            assert not network, network
        except Exception:
            failure = traceback.format_exc()
            page.screenshot(path=str(OUT / 'screenshots' / 'check-failure.png'))
        finally:
            version = browser.version
            browser.close()

    result = {'result': 'fail' if failure else 'pass', 'browser': version,
              'checks': checks, 'page_errors': errors, 'http_attempts': network,
              'prototype_only': True, 'production_implementation_accepted': False}
    if failure:
        result['failure'] = failure
    (OUT / 'browser-results.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'result': result['result'], 'checks': len(checks), 'page_errors': errors, 'http_attempts': network}))
    if failure:
        raise RuntimeError(failure)


if __name__ == '__main__':
    main()
