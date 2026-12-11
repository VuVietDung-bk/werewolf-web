"""Library recovery/privacy through browser/network controls, never app calls."""

import argparse
import json
from pathlib import Path
import re
import traceback
import tempfile
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
WEB = 'http://127.0.0.1:4177'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--mode', choices=['postgres', 'redis'], required=True)
    args = parser.parse_args()
    out = ROOT / '.local/ux-evidence/rla' / args.mode / 'edges'
    out.mkdir(parents=True, exist_ok=True)
    checks = []
    errors = []
    writes = []
    sockets = []

    def passed(name):
        checks.append(name)
        print('PASS ' + name, flush=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=['--no-sandbox', '--disable-dev-shm-usage'])
        context = browser.new_context(
            viewport={'width': 1440, 'height': 900}, accept_downloads=True
        )
        h = context.new_page()
        h.set_default_timeout(15000)
        h.on('pageerror', lambda e: errors.append(str(e)))
        h.on(
            'websocket',
            lambda socket: sockets.append(socket.url) if '/api/' in socket.url else None,
        )
        h.on(
            'request',
            lambda req: (
                writes.append(req.post_data_json)
                if req.method == 'POST' and req.url.endswith('/api/role-library/sets')
                else None
            ),
        )
        try:
            # Real persistent Chromium profile: close the browser process, reopen
            # it, and read the saved library using its persisted server cookie.
            with tempfile.TemporaryDirectory(prefix='profile-', dir=out) as profile:
                persistent = p.chromium.launch_persistent_context(
                    profile, headless=True, args=['--no-sandbox', '--disable-dev-shm-usage']
                )
                try:
                    page = persistent.pages[0]
                    page.set_default_timeout(15000)
                    page.on('pageerror', lambda e: errors.append(str(e)))
                    page.goto(WEB + '/#library/template/core24')
                    page.get_by_role('button', name='Sao chép để chỉnh', exact=True).click()
                    page.get_by_label('Tên bộ role', exact=True).fill('Bộ giữ qua đóng mở')
                    page.get_by_role('button', name='Lưu bộ', exact=True).click()
                    dialog = page.get_by_role('dialog')
                    dialog.get_by_label('Tên hiển thị', exact=True).fill('Phiên bền RLA')
                    dialog.get_by_role('button', name='Tạo phiên và lưu bộ', exact=True).click()
                    expect(page.locator('.rla-status')).to_contain_text('Đã lưu')
                    address = page.url
                finally:
                    persistent.close()
                persistent = p.chromium.launch_persistent_context(
                    profile, headless=True, args=['--no-sandbox', '--disable-dev-shm-usage']
                )
                try:
                    page = persistent.pages[0]
                    page.set_default_timeout(15000)
                    page.on('pageerror', lambda e: errors.append(str(e)))
                    page.goto(address)
                    expect(page.locator('.rla-account')).to_have_text('Phiên bền RLA')
                    expect(page.locator('.role-library-row')).to_have_count(24)
                    expect(page.get_by_label('Tên bộ role', exact=True)).to_have_value(
                        'Bộ giữ qua đóng mở'
                    )
                    passed(
                        'closing-and-reopening-browser-keeps-personal-library-with-persistent-guest-cookie'
                    )
                    page.locator('.rla-action-menu summary').click()
                    page.get_by_role('button', name='Xuất file', exact=True).click()
                    dialog = page.get_by_role('dialog')
                    with page.expect_download() as download:
                        dialog.get_by_role('button', name='Tải JSON', exact=True).click()
                    portable = out / 'roles-core.json'
                    download.value.save_as(str(portable))
                    expect(dialog).not_to_be_visible()
                    page.locator('.sidebar').get_by_role(
                        'button', name='Bộ role', exact=True
                    ).click()
                    page.get_by_role('button', name='Nhập từ file', exact=True).click()
                    dialog = page.get_by_role('dialog')
                    dialog.get_by_label('Chọn tệp JSON hoặc ZIP', exact=True).set_input_files(
                        str(portable)
                    )
                    dialog.get_by_role('button', name='Kiểm tra và xem trước', exact=True).click()
                    expect(dialog).to_contain_text('24 role · 0 icon riêng')
                    dialog.get_by_label('Tên bộ nhập', exact=True).fill('Bộ JSON kiểm thử')
                    dialog.get_by_role('button', name='Lưu thành bộ mới', exact=True).click()
                    expect(page.get_by_label('Tên bộ role', exact=True)).to_have_value(
                        'Bộ JSON kiểm thử'
                    )
                    expect(page.locator('.role-library-row')).to_have_count(24)
                    passed('builtin-only-JSON-export-preview-import-commits-real-library-set')
                finally:
                    persistent.close()
            h.goto(WEB + '/#library/templates')
            h.get_by_role('button', name='Xem mẫu Ma Sói cơ bản24', exact=True).click()
            h.get_by_role('button', name='Sao chép để chỉnh', exact=True).click()
            h.get_by_label('Tên bộ role', exact=True).fill('Bộ mạng RLA')
            h.reload()
            expect(h.get_by_label('Tên bộ role', exact=True)).to_have_value('Bộ mạng RLA')
            passed('anonymous-pre-room-draft-survives-auth-401-on-reload')

            # The server commits, then the browser loses the reply. Retry after reload.
            def lose_ack(route):
                route.fetch()
                route.abort()

            h.route(re.compile(r'.*/api/role-library/sets$'), lose_ack)
            h.get_by_role('button', name='Lưu bộ', exact=True).click()
            d = h.get_by_role('dialog')
            d.get_by_label('Tên hiển thị', exact=True).fill('Mạng RLA')
            d.get_by_role('button', name='Tạo phiên và lưu bộ', exact=True).click()
            expect(d.get_by_role('alert')).to_contain_text('Không kết nối')
            h.unroute(re.compile(r'.*/api/role-library/sets$'), lose_ack)
            h.reload()
            expect(h.get_by_label('Tên bộ role', exact=True)).to_have_value('Bộ mạng RLA')
            h.get_by_role('button', name='Lưu bộ', exact=True).click()
            expect(h.locator('.rla-status')).to_contain_text('Đã lưu')
            assert (
                len(writes) == 2
                and writes[0]['client_request_id'] == writes[1]['client_request_id']
            ), writes
            saved = h.url
            h.locator('.sidebar').get_by_role('button', name='Bộ role', exact=True).click()
            h.get_by_role('button', name='Bộ của tôi', exact=True).click()
            expect(h.locator('.rla-set-row')).to_have_count(1)
            h.get_by_role('button', name='Mở bộ Bộ mạng RLA', exact=True).click()
            passed('lost-save-ACK-reload-retries-same-request-ID-and-creates-one-set')
            context.set_offline(True)
            h.get_by_label('Mô tả bộ', exact=True).fill('Nháp offline được giữ')
            h.get_by_role('button', name='Lưu bộ', exact=True).click()
            expect(h.get_by_role('alert')).to_contain_text('Không kết nối')
            context.set_offline(False)
            h.reload()
            expect(h.get_by_label('Mô tả bộ', exact=True)).to_have_value('Nháp offline được giữ')
            h.get_by_role('button', name='Lưu bộ', exact=True).click()
            expect(h.locator('.rla-status')).to_contain_text('Đã lưu')
            passed('offline-save-keeps-editor-draft-and-reconciles-after-reload')
            h.route('**/assets/v2/role-guardian-v2-128.png', lambda route: route.abort())
            h.reload()
            row = h.locator('.role-library-row').filter(
                has=h.get_by_role('button', name='Chi tiết Bảo vệ', exact=True)
            )
            row.scroll_into_view_if_needed()
            expect(row.locator('img')).to_have_attribute(
                'src', '/assets/v1/role-generic-v1-128.png'
            )
            row.get_by_role('button', name='Chi tiết Bảo vệ', exact=True).click()
            expect(h.get_by_role('dialog')).to_contain_text('bảo vệ cùng người')
            h.keyboard.press('Escape')
            passed('missing-v2-art-falls-back-with-readable-original-role-rules')
            h.locator('.sidebar').get_by_role('button', name='Bộ role', exact=True).click()
            h.get_by_role('button', name='Nhập từ file', exact=True).click()
            d = h.get_by_role('dialog')
            d.get_by_label('Chọn tệp JSON hoặc ZIP', exact=True).set_input_files(
                {
                    'name': 'bad.json',
                    'mimeType': 'application/json',
                    'buffer': b'{"format":"werewolf.roles","schema_version":99}',
                }
            )
            d.get_by_role('button', name='Kiểm tra và xem trước', exact=True).click()
            expect(d.get_by_role('alert')).to_contain_text('không hợp lệ')
            d.get_by_role('button', name='Đóng', exact=True).click()
            h.get_by_role('button', name='Nhập từ file', exact=True).click()
            d = h.get_by_role('dialog')
            archive = ROOT / '.local/ux-evidence/rla' / args.mode / 'roles.zip'
            assert archive.exists()
            d.get_by_label('Chọn tệp JSON hoặc ZIP', exact=True).set_input_files(str(archive))
            d.get_by_role('button', name='Kiểm tra và xem trước', exact=True).click()
            expect(d).to_contain_text('24 role · 1 icon riêng')
            d.get_by_role('button', name='Đóng', exact=True).click()
            h.reload()
            h.get_by_role('button', name='Nhập từ file', exact=True).click()
            d = h.get_by_role('dialog')
            expect(d).to_contain_text('24 role · 1 icon riêng')
            d.get_by_role('button', name='Đóng', exact=True).click()
            h.get_by_role('button', name='Bộ của tôi', exact=True).click()
            expect(h.locator('.rla-set-row')).to_have_count(1)
            passed(
                'invalid-file-does-not-save-and-valid-preview-resumes-after-reload-without-commit'
            )
            # The import commits and removes its stage, but its ACK is lost.
            h.get_by_role('button', name='Nhập từ file', exact=True).click()
            d = h.get_by_role('dialog')
            expect(d).to_contain_text('24 role · 1 icon riêng')
            d.get_by_label('Tên bộ nhập', exact=True).fill('Nhập mất ACK')
            import_writes = []

            def lost_import(route):
                if route.request.method == 'POST':
                    import_writes.append(route.request.post_data_json)
                    route.fetch()
                    route.abort()
                else:
                    route.continue_()

            h.route(re.compile(r'.*/api/role-library/imports/[0-9a-f-]+/commit$'), lost_import)
            d.get_by_role('button', name='Lưu thành bộ mới', exact=True).click()
            expect(d.get_by_role('alert')).to_contain_text('Không kết nối')
            h.unroute(re.compile(r'.*/api/role-library/imports/[0-9a-f-]+/commit$'), lost_import)
            h.reload()
            h.get_by_role('button', name='Nhập từ file', exact=True).click()
            expect(h.get_by_label('Tên bộ role', exact=True)).to_have_value('Nhập mất ACK')
            h.locator('.sidebar').get_by_role('button', name='Bộ role', exact=True).click()
            h.get_by_role('button', name='Bộ của tôi', exact=True).click()
            expect(h.locator('.rla-set-row')).to_have_count(2)
            assert len(import_writes) == 1
            passed(
                'lost-import-commit-ACK-reload-recovers-receipt-after-stage-deletion-without-another-import'
            )
            h.goto(saved)
            expect(h.locator('.role-library-row')).to_have_count(24)
            held = []

            def hold_save(route):
                if route.request.method == 'PUT':
                    held.append((route, route.fetch()))
                else:
                    route.continue_()

            h.route(re.compile(r'.*/api/role-library/sets/[0-9a-f-]+$'), hold_save)
            h.get_by_label('Mô tả bộ', exact=True).fill(
                'Nội dung không được hiện lại sau đăng xuất'
            )
            h.get_by_role('button', name='Lưu bộ', exact=True).click()
            for _ in range(100):
                if held:
                    break
                h.wait_for_timeout(50)
            assert held, 'Save did not reach server'
            other = context.new_page()
            other.set_default_timeout(15000)
            other.goto(WEB + '/#home')
            other.locator('.sidebar').get_by_role(
                'button', name='Tài khoản: Mạng RLA', exact=True
            ).click()
            other.get_by_role('button', name='Đăng xuất…', exact=True).click()
            other.get_by_role('button', name='Đăng xuất phiên khách', exact=True).click()
            expect(h.locator('.rla-account')).to_have_text('Chưa có phiên')
            for route, response in held:
                route.fulfill(response=response)
            h.unroute(re.compile(r'.*/api/role-library/sets/[0-9a-f-]+$'), hold_save)
            expect(h.locator('.role-library-row')).to_have_count(0)
            expect(h.get_by_role('alert')).to_contain_text('Phiên')
            expect(
                h.get_by_text('Nội dung không được hiện lại sau đăng xuất', exact=True)
            ).to_have_count(0)
            assert not sockets, sockets
            passed('logout-in-another-tab-clears-private-library-and-library-opens-no-WebSocket')
            assert not errors, errors
        except Exception:
            h.screenshot(path=str(out / 'failure.png'))
            traceback.print_exc()
            raise
        finally:
            (out / 'checks.json').write_text(
                json.dumps(
                    {'checks': checks, 'page_errors': errors, 'sockets': sockets},
                    ensure_ascii=False,
                    indent=2,
                )
            )
            browser.close()
    print('PASS RLA recovery UI ' + str(len(checks)) + ' groups (' + args.mode + ')')


if __name__ == '__main__':
    main()
