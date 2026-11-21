"""UX5.1–2: real role catalog/editor workflows and authorization on disposable PostgreSQL."""
import io
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

import httpx
from PIL import Image
import psycopg
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
API = 'http://127.0.0.1:8026'
WEB = 'http://127.0.0.1:4176'


def main():
    parsed = urlsplit(os.environ.get('DATABASE_URL', ''))
    if parsed.hostname not in ('127.0.0.1', 'localhost') or parsed.port != 55432 or parsed.path != '/ma_soi_ux2':
        raise SystemExit('Use disposable ma_soi_ux2 at localhost:55432 only')
    actors = [httpx.Client(base_url=API, trust_env=False, timeout=20) for _ in range(4)]
    host, player, other, outsider = actors
    ids, checks, errors = [], [], []
    rid = None
    out = ROOT / 'docs/ux-5'; (out / 'screenshots').mkdir(parents=True, exist_ok=True)
    def post(actor, path, **body):
        response = actor.post(path, json=body, headers={'Origin': WEB})
        assert response.status_code in (200, 201), (path, response.status_code, response.text[:300])
        return response.json()
    def passed(case):
        checks.append({'case': case, 'result': 'pass'})
        print('UX5 passed: ' + case, flush=True)
    try:
        for index, actor in enumerate(actors):
            ids.append(post(actor, '/api/auth/guest', display_name=f'Người thử Role {index}')['id'])
        room = post(host, '/api/rooms', name='Thư viện 33 role · UX5', seat_limit=2)
        rid = room['id']; base = '/api/rooms/' + rid
        for actor in (player, other): post(actor, '/api/rooms/join', code=room['code'], accept_postgame_transcript=True)
        long_name = ('Tiên Tri Đêm ' + 'tên rất dài ' * 6)[:80]
        long_description = ('Điều kiện chi tiết, không ép số mục tiêu. 🐺\n' * 90)[:3850] + '\nDÒNG CUỐI MÔ TẢ <img src=x onerror=alert(1)>'
        roles = []
        for index in range(33):
            roles.append(post(host, base + '/roles', name=long_name if index == 0 else f'Vai {index:02d}',
                description=long_description if index == 0 else f'Mô tả công khai của role {index}.',
                faction_label=['Làng', 'Sói', 'Trung lập'][index % 3], seer_result=['Thiện', 'Ác', 'Không rõ'][index % 3],
                quantity=1 if index < 2 else 0, role_kind='active' if index % 2 == 0 else 'passive',
                request_phases=['night'] if index % 2 == 0 else []))
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path='/root/.cache/ms-playwright/chromium-1091/chrome-linux/chrome', args=['--no-sandbox', '--disable-dev-shm-usage'])
            def page_for(actor, route):
                context = browser.new_context(viewport={'width': 1440, 'height': 900})
                context.add_cookies([{'name': 'ma_soi_session', 'value': actor.cookies['ma_soi_session'], 'url': WEB, 'httpOnly': True}])
                context.add_init_script("localStorage.setItem('ma-soi-active-room'," + json.dumps(rid) + ')')
                page = context.new_page(); page.set_default_timeout(15000)
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.goto(WEB + '/' + route)
                return page
            page = page_for(host, '#role/edit')
            rows = page.locator('.role-library-row'); expect(rows).to_have_count(33)
            assert page.locator('.role-detail-description').count() == 0
            assert page.locator('.room-view').evaluate('(e)=>e.scrollHeight>e.clientHeight')
            assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
            page.screenshot(path=str(out / 'screenshots/catalog-desktop.png'))
            passed('33-roles-compact-list-independent-scroll-and-no-page-overflow')
            filters = page.get_by_role('search', name='Lọc danh mục role')
            filters.get_by_label('Tìm role').fill('tien tri dem'); expect(rows).to_have_count(1)
            filters.get_by_label('Phe', exact=True).select_option('Sói'); expect(rows).to_have_count(0)
            page.get_by_role('button', name='Xóa bộ lọc').click()
            filters.get_by_label('Phe', exact=True).select_option('Làng')
            filters.get_by_label('Loại', exact=True).select_option('active'); expect(rows).to_have_count(6)
            page.get_by_role('button', name='Xóa bộ lọc').click(); expect(rows).to_have_count(33)
            passed('accent-insensitive-name-search-combined-faction-kind-and-clear')
            details_trigger = page.get_by_role('button', name='Chi tiết ' + long_name, exact=True)
            details_trigger.click(); drawer = page.locator('.role-detail-dialog')
            expect(drawer).to_be_visible(); expect(drawer.get_by_text(long_description, exact=True)).to_be_visible()
            assert drawer.locator('.role-detail-description').text_content() == long_description
            assert not drawer.locator('.role-detail-description img').count()
            expect(drawer.get_by_text('Tiên tri soi ra', exact=True)).to_be_visible()
            drawer.get_by_role('button', name='Đóng', exact=True).focus(); page.keyboard.press('Tab')
            expect(drawer.get_by_role('button', name='Đóng chi tiết role')).to_be_focused()
            page.keyboard.press('Escape'); expect(drawer).not_to_be_visible(); expect(details_trigger).to_be_focused()
            passed('full-description-drawer-literal-html-seer-result-focus-trap-and-escape')
            first = rows.filter(has=page.get_by_role('button', name='Chi tiết ' + long_name, exact=True))
            first.get_by_role('spinbutton').fill('2'); first.get_by_role('button', name='Lưu số bản', exact=True).click()
            expect(page.get_by_text('Tổng số bản: 3/2', exact=True)).to_be_visible()
            passed('quantity-updates-at-row-without-opening-editor')
            page.get_by_role('button', name='Sửa ' + long_name, exact=True).click(); modal = page.locator('.role-dialog')
            expect(modal).to_be_visible(); expect(page.locator('#role-name')).to_be_focused()
            bounds_before = modal.bounding_box(); description_before = page.locator('#role-description').bounding_box()
            page.get_by_label('Loại role', exact=True).select_option('passive')
            page.get_by_label('Loại role', exact=True).select_option('active')
            assert abs(modal.bounding_box()['height'] - bounds_before['height']) < 2
            assert abs(page.locator('#role-description').bounding_box()['height'] - description_before['height']) < 2
            page.locator('#role-description').fill('Nháp mô tả được giữ qua đóng và tải lại 🐺')
            modal.get_by_role('button', name='Đóng hộp thoại').click()
            expect(page.locator('.role-editor-draft')).to_contain_text(long_name)
            page.evaluate("location.hash='#chat/general'"); page.locator('#chat-text').wait_for()
            page.evaluate("location.hash='#role/edit'"); page.locator('.role-editor-draft').wait_for()
            page.reload(); page.locator('.role-editor-draft').get_by_role('button', name=long_name, exact=True).click()
            expect(page.locator('#role-description')).to_have_value('Nháp mô tả được giữ qua đóng và tải lại 🐺')
            passed('fixed-dialog-and-description-size-active-passive-draft-survives-tab-and-reload')
            # While this form is an old draft, update quantity from another session.
            response = host.patch(base + '/roles/' + roles[0]['id'] + '/quantity', json={'quantity': 3}, headers={'Origin': WEB}); assert response.status_code == 200
            expect(page.get_by_text('Tổng số bản: 4/2', exact=True)).to_be_attached()
            modal.get_by_role('button', name='Lưu role', exact=True).click(); expect(modal).not_to_be_visible()
            saved = next(role for role in host.get(base + '/role-catalog').json()['roles'] if role['id'] == roles[0]['id'])
            assert saved['quantity'] == 3 and saved['description'].startswith('Nháp mô tả')
            expect(page.locator('.role-editor-draft')).to_have_count(0)
            passed('saving-restored-editor-keeps-current-row-quantity-and-clears-draft')
            page.get_by_role('button', name='+ Thêm role', exact=True).click()
            modal.get_by_role('button', name='Lưu role', exact=True).click()
            expect(page.locator('#role-name')).to_have_attribute('aria-invalid', 'true')
            expect(page.locator('#role-name')).to_be_focused()
            expect(page.locator('#role-description-error')).to_be_attached()
            page.locator('#role-name').fill('Vai 01'); page.locator('#role-description').fill('Mô tả mới')
            page.get_by_label('Tiên tri soi ra', exact=True).fill('Thiện')
            modal.get_by_role('button', name='Lưu role', exact=True).click()
            expect(page.locator('#role-name-error')).to_contain_text('đã có')
            page.locator('#role-name').fill('Nháp tạo mới')
            modal.get_by_role('button', name='Hủy nháp', exact=True).click()
            expect(page.locator('.role-editor-draft')).to_have_count(0)
            page.get_by_role('button', name='+ Thêm role', exact=True).click()
            expect(page.locator('#role-name')).to_have_value('')
            passed('required-and-duplicate-errors-at-fields-cancel-discards-new-draft')
            upload = modal.locator('input[type=file]')
            upload.set_input_files({'name': 'bad.svg', 'mimeType': 'image/svg+xml', 'buffer': b'<svg/>'})
            expect(modal.get_by_role('alert')).to_contain_text('1 MiB')
            upload.set_input_files({'name': 'too-big.png', 'mimeType': 'image/png', 'buffer': b'x' * (1024 * 1024 + 1)})
            expect(modal.get_by_role('alert')).to_contain_text('1 MiB')
            image = io.BytesIO(); Image.new('RGB', (513, 10), 'red').save(image, format='PNG')
            upload.set_input_files({'name': 'too-wide.png', 'mimeType': 'image/png', 'buffer': image.getvalue()})
            expect(modal.get_by_role('alert')).to_contain_text('512')
            image = io.BytesIO(); Image.new('RGBA', (32, 32), '#aa4422').save(image, format='PNG')
            upload.set_input_files({'name': 'custom.png', 'mimeType': 'image/png', 'buffer': image.getvalue()})
            expect(modal.locator('.role-icon-uploaded')).to_be_visible()
            expect(modal.locator('.role-editor-preview img')).to_have_attribute('src', re.compile('/icons/'))
            page.locator('#role-name').fill('Role upload UX5'); page.locator('#role-description').fill('Role thử upload và retry')
            page.get_by_label('Tiên tri soi ra', exact=True).fill('Không rõ')
            passed('upload-rejects-svg-over-1MiB-over-512px-and-previews-accepted-icon')
            page.route('**/roles', lambda route: route.fulfill(status=503, content_type='application/json', body='{"detail":"Tạm mất kết nối, hãy thử lại."}') if route.request.method == 'POST' else route.continue_())
            modal.get_by_role('button', name='Lưu role', exact=True).click()
            expect(modal.get_by_role('alert')).to_contain_text('Tạm mất kết nối')
            expect(page.locator('#role-name')).to_have_value('Role upload UX5')
            page.unroute('**/roles'); modal.get_by_role('button', name='Lưu role', exact=True).click()
            expect(modal).not_to_be_visible(); expect(rows).to_have_count(34)
            upload_role = next(role for role in host.get(base + '/role-catalog').json()['roles'] if role['name'] == 'Role upload UX5')
            assert upload_role['icon_key'] == 'upload' and upload_role['icon_id']
            passed('failed-save-keeps-form-upload-and-draft-retry-saves-once')
            # A draft for a different role must not carry into a new role form.
            page.get_by_role('button', name='+ Thêm role', exact=True).click()
            expect(page.locator('#role-description')).to_have_value('')
            page.locator('#role-name').fill('Nháp sẽ xóa khi đăng xuất')
            modal.get_by_role('button', name='Đóng hộp thoại').click()
            expect(page.locator('.role-editor-draft').get_by_role('button', name='Role mới', exact=True)).to_be_visible()
            for width in (390, 320):
                page.set_viewport_size({'width': width, 'height': 844})
                assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
                filters.get_by_label('Tìm role').fill('tien tri'); expect(rows).to_have_count(1)
                page.screenshot(path=str(out / f'screenshots/catalog-{width}.png'))
                rows.get_by_role('button', name='Sửa ' + long_name, exact=True).click(); expect(modal).to_be_visible()
                assert not modal.evaluate('(e)=>e.scrollWidth>e.clientWidth')
                page.get_by_label('Loại role', exact=True).select_option('passive')
                page.get_by_label('Loại role', exact=True).select_option('active')
                assert page.locator('#role-description').evaluate('(e)=>e.offsetHeight') == 180
                expect(modal.get_by_role('button', name='Lưu role', exact=True)).to_be_in_viewport()
                page.screenshot(path=str(out / f'screenshots/editor-{width}.png'))
                modal.get_by_role('button', name='Hủy nháp', exact=True).click()
                page.get_by_role('button', name='Xóa bộ lọc').click()
            passed('320-and-390-mobile-no-horizontal-overflow-fixed-textarea-footer-in-viewport')
            page.set_viewport_size({'width': 1440, 'height': 900})
            page.route('**/assets/v1/role-*.png', lambda route: route.abort())
            page.reload(); expect(page.locator('.role-icon-fallback').first).to_be_visible()
            page.unroute('**/assets/v1/role-*.png')
            passed('missing-pixel-art-falls-back-to-readable-symbol')
            pp = page_for(player, '#role/catalog'); expect(pp.locator('.role-library-row')).to_have_count(34)
            assert pp.get_by_role('button', name='+ Thêm role', exact=True).count() == 0
            assert pp.locator('.role-quantity').count() == 0 and pp.locator('.host-assignments').count() == 0
            pp.get_by_role('button', name='Chi tiết Role upload UX5', exact=True).click()
            expect(pp.locator('.role-detail-description')).to_have_text('Role thử upload và retry')
            assert not pp.locator('.role-detail-dialog').get_by_role('button', name='Sửa role', exact=True).count()
            assert player.get(base + '/roles/assignments').status_code == 403
            assert outsider.get(base + '/role-catalog').status_code == 403
            assert player.patch(base + '/roles/' + roles[0]['id'] + '/quantity', json={'quantity': 1}, headers={'Origin': WEB}).status_code == 403
            passed('players-see-all-details-icons-without-editor-and-server-rejects-host-api-outsiders')
            # Fit pool for the two players, then verify playing snapshot remains readable without any assignments leak.
            response = host.patch(base + '/roles/' + roles[0]['id'] + '/quantity', json={'quantity': 1}, headers={'Origin': WEB}); assert response.status_code == 200
            response = host.patch(base + '/settings', json={'name': room['name'], 'seat_limit': 2, 'registration_open': False}, headers={'Origin': WEB}); assert response.status_code == 200
            post(host, base + '/roles/distribute-random'); post(host, base + '/game/start')
            pp.reload(); expect(pp.locator('.role-library-row')).to_have_count(34)
            expect(pp.locator('.role-notice').filter(has_text='đã khóa')).to_be_visible()
            assert pp.locator('.host-assignments').count() == 0
            assert player.get(base + '/roles/assignments').status_code == 403
            assert player.get(base + '/roles/my-assignment').json()['user_id'] == ids[1]
            page.goto(WEB + '/#role/catalog'); expect(page.locator('.role-library-row')).to_have_count(34)
            assert not page.locator('.role-library-actions').count()
            response = host.put(base + '/roles/' + roles[0]['id'], json={key: val for key, val in roles[0].items() if key != 'id'}, headers={'Origin': WEB}); assert response.status_code == 409
            passed('playing-snapshot-catalog-readonly-all-roles-visible-assignment-stays-scoped')
            assert page.evaluate("Object.keys(sessionStorage).some(key=>key.startsWith('ma-soi-draft-v1:'))")
            page.goto(WEB + '/#home'); page.get_by_role('button', name='Đăng xuất', exact=True).click()
            expect(page.get_by_role('button', name='Đăng xuất', exact=True)).to_have_count(0)
            assert not page.evaluate("Object.keys(sessionStorage).some(key=>key.startsWith('ma-soi-draft-v1:'))")
            passed('new-and-existing-role-drafts-stay-separate-and-logout-clears-role-session-drafts')
            assert not errors, errors
            browser.close()
        (out / 'library-editor-results.json').write_text(json.dumps({'scope': 'UX5.1–2 Chromium desktop/320/390, real HTTP and PostgreSQL14; 34-role catalog', 'checks': checks, 'page_errors': errors}, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps({'ux5_checks_passed': len(checks), 'page_errors': errors}), flush=True)
    finally:
        if rid:
            with psycopg.connect(os.environ['DATABASE_URL'].replace('postgresql+psycopg://', 'postgresql://')) as db:
                db.execute('DELETE FROM rooms WHERE id=%s', (rid,))
                for uid in ids: db.execute('DELETE FROM users WHERE id=%s', (uid,))
        for actor in actors: actor.close()


if __name__ == '__main__': main()
