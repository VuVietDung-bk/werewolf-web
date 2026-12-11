"""Role library acceptance through real browser controls (no app function calls)."""

import argparse
import json
import re
from pathlib import Path
import traceback
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
WEB = 'http://127.0.0.1:4177'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--mode', choices=['postgres', 'redis'], required=True)
    args = parser.parse_args()
    out = ROOT / '.local/ux-evidence/rla' / args.mode
    out.mkdir(parents=True, exist_ok=True)
    checks = []
    errors = []

    def passed(name):
        checks.append(name)
        print('PASS ' + name, flush=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=['--no-sandbox', '--disable-dev-shm-usage'])
        contexts = []

        def new():
            context = browser.new_context(
                viewport={'width': 1440, 'height': 900}, accept_downloads=True
            )
            contexts.append(context)
            page = context.new_page()
            page.set_default_timeout(15000)
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.goto(WEB)
            return page

        try:
            h = new()
            h.locator('.sidebar').get_by_role('button', name='Bộ role', exact=True).click()
            expect(
                h.get_by_role('button', name='Xem mẫu Ma Sói cơ bản24', exact=True)
            ).to_be_visible()
            h.get_by_role('button', name='Xem mẫu Ma Sói cơ bản24', exact=True).click()
            expect(h.locator('.role-library-row')).to_have_count(24)
            h.get_by_role('button', name='Chi tiết Thợ săn', exact=True).click()
            d = h.get_by_role('dialog')
            expect(d).to_contain_text('được liên hệ khi chết')
            h.keyboard.press('Escape')
            h.get_by_role('button', name='Sao chép để chỉnh', exact=True).click()
            expect(h.get_by_label('Tên bộ role', exact=True)).to_be_visible()
            h.get_by_label('Tên bộ role', exact=True).fill('Bộ thử RLA')
            h.get_by_role('button', name='Lưu bộ', exact=True).click()
            d = h.get_by_role('dialog')
            d.get_by_label('Tên hiển thị', exact=True).fill('Thủ thư RLA')
            d.get_by_role('button', name='Tạo phiên và lưu bộ', exact=True).click()
            expect(h.locator('.rla-status')).to_contain_text('Đã lưu')
            saved = h.url
            passed('guest-copies-24-role-template-and-saves-before-owning-a-room')
            h.get_by_role('button', name='Sửa Tiên Tri', exact=True).click()
            d = h.get_by_role('dialog')
            description = d.get_by_label(
                'Mô tả đầy đủ điều kiện, giới hạn và cách dùng', exact=True
            )
            description.fill(
                'Mỗi đêm hỏi quản trò về một người. Luật thử nghiệm riêng; không tự xử lý.'
            )
            d.get_by_role('button', name='Lưu role', exact=True).click()
            expect(h.locator('.rla-status')).to_contain_text('Chưa lưu')
            h.reload()
            expect(h.locator('.rla-status')).to_contain_text('Chưa lưu')
            h.get_by_role('button', name='Chi tiết Tiên Tri', exact=True).click()
            expect(h.get_by_role('dialog')).to_contain_text('Luật thử nghiệm riêng')
            h.keyboard.press('Escape')
            h.get_by_role('button', name='Lưu bộ', exact=True).click()
            expect(h.locator('.rla-status')).to_contain_text('Đã lưu')
            h.get_by_role('button', name='Sửa Dân làng', exact=True).click()
            d = h.get_by_role('dialog')
            d.locator('.role-icon-section summary').click()
            d.get_by_label('Tải icon từ máy', exact=False).set_input_files(
                str(ROOT / 'frontend/public/assets/v2/role-guardian-v2-128.png')
            )
            expect(d.locator('.role-icon-uploaded')).to_be_visible()
            d.get_by_role('button', name='Lưu role', exact=True).click()
            h.get_by_role('button', name='Lưu bộ', exact=True).click()
            expect(h.locator('.rla-status')).to_contain_text('Đã lưu')
            passed('shared-role-editor-keeps-reload-draft-description-and-personal-icon')
            for width, height in [(1440, 900), (1024, 768), (390, 844), (320, 740)]:
                h.set_viewport_size({'width': width, 'height': height})
                h.get_by_label('Tên bộ role', exact=True).fill('W' * 40)
                assert h.evaluate('document.documentElement.scrollWidth<=innerWidth'), width
                h.get_by_role('button', name='Sửa Tiên Tri', exact=True).click()
                d = h.get_by_role('dialog')
                expect(d).to_be_visible()
                assert d.locator('.role-modal-footer').evaluate(
                    '(e)=>e.getBoundingClientRect().bottom<=innerHeight+1'
                )
                h.keyboard.press('Escape')
                h.locator('.rla-action-menu summary').click()
                h.get_by_role('button', name='Bỏ nháp / tải lại…', exact=True).click()
                d = h.get_by_role('dialog')
                assert d.locator('footer').evaluate(
                    '(e)=>e.getBoundingClientRect().bottom<=innerHeight+1'
                )
                h.keyboard.press('Escape')
                expect(h.locator('.rla-action-menu summary')).to_be_focused()
                h.screenshot(path=str(out / f'library-{width}.png'))
            h.get_by_label('Tên bộ role', exact=True).fill('Bộ thử RLA')
            h.get_by_role('button', name='Lưu bộ', exact=True).click()
            expect(h.locator('.rla-status')).to_contain_text('Đã lưu')
            h.set_viewport_size({'width': 1440, 'height': 900})
            passed('library-and-editor-fit-four-viewports-and-escape-restores-controls')
            h.locator('.rla-action-menu summary').click()
            h.get_by_role('button', name='Xuất file', exact=True).click()
            d = h.get_by_role('dialog')
            expect(d.get_by_role('button', name='Tải JSON', exact=True)).to_be_disabled()
            with h.expect_download() as download:
                d.get_by_role('button', name='Tải ZIP đầy đủ', exact=True).click()
            archive = out / 'roles.zip'
            download.value.save_as(str(archive))
            assert archive.stat().st_size > 0
            b = new()
            b.locator('.sidebar').get_by_role('button', name='Bộ role', exact=True).click()
            b.get_by_role('button', name='Nhập từ file', exact=True).click()
            d = b.get_by_role('dialog')
            d.get_by_label('Tên hiển thị', exact=True).fill('Người nhập RLA')
            d.get_by_label('Chọn tệp JSON hoặc ZIP', exact=True).set_input_files(str(archive))
            d.get_by_role('button', name='Kiểm tra và xem trước', exact=True).click()
            expect(d).to_contain_text('24 role · 1 icon riêng')
            d.get_by_role('button', name='Lưu thành bộ mới', exact=True).click()
            expect(b.locator('.rla-status')).to_contain_text('Đã lưu')
            expect(b.locator('.role-library-row')).to_have_count(24)
            passed('zip-export-and-import-preview-commit-roundtrip-between-two-users')
            # Update only the explicitly selected saved set, with a real diff.
            b.locator('.sidebar').get_by_role('button', name='Bộ role', exact=True).click()
            b.get_by_role('button', name='Nhập từ file', exact=True).click()
            d = b.get_by_role('dialog')
            d.get_by_label('Chọn tệp JSON hoặc ZIP', exact=True).set_input_files(str(archive))
            d.get_by_role('button', name='Kiểm tra và xem trước', exact=True).click()
            expect(d).to_contain_text('24 role · 1 icon riêng')
            d.get_by_label('Tên bộ nhập', exact=True).fill('Bộ nhập cập nhật')
            d.get_by_role('button', name='Chọn bộ để thay thế…', exact=True).click()
            pick = b.get_by_role('dialog', name='Chọn bộ role', exact=True)
            pick.get_by_role('button', name='Bộ của tôi', exact=True).click()
            pick.get_by_role('button', name='Chọn Bộ thử RLA', exact=True).click()
            d = b.get_by_role('dialog', name='Nhập bộ role', exact=True)
            expect(d.get_by_role('region', name='So sánh cấu hình role')).to_be_visible()
            expect(
                d.get_by_role('button', name='Lưu phiên bản thay thế', exact=True)
            ).to_be_disabled()
            d.get_by_role(
                'checkbox', name='Tôi đã xem và đồng ý thay toàn bộ bộ đích.', exact=True
            ).check()
            d.get_by_role('button', name='Lưu phiên bản thay thế', exact=True).click()
            expect(b.get_by_label('Tên bộ role', exact=True)).to_have_value('Bộ nhập cập nhật')
            expect(b.locator('.rla-status')).to_contain_text('bản 2')
            passed(
                'import-replaces-only-explicitly-selected-owner-set-after-versioned-diff-confirmation'
            )
            # Two tabs edit the same base revision. Never overwrite implicitly.
            tab = contexts[0].new_page()
            tab.set_default_timeout(15000)
            tab.goto(saved)
            expect(tab.locator('.rla-status')).to_contain_text('Đã lưu')
            h.get_by_label('Mô tả bộ', exact=True).fill('Bản mới từ tab chính')
            h.get_by_role('button', name='Lưu bộ', exact=True).click()
            expect(h.locator('.rla-status')).to_contain_text('Đã lưu')
            tab.get_by_label('Mô tả bộ', exact=True).fill('Nháp cũ vẫn giữ')
            tab.get_by_role('button', name='Lưu bộ', exact=True).click()
            expect(tab.get_by_role('alert')).to_contain_text('đã thay đổi')
            expect(tab.get_by_label('Mô tả bộ', exact=True)).to_have_value('Nháp cũ vẫn giữ')
            tab.close()
            passed('two-tab-stale-revision-retains-the-local-draft')
            h.locator('.rla-action-menu summary').click()
            h.get_by_role('button', name='Tạo phòng với bộ này', exact=True).click()
            d = h.get_by_role('dialog', name='Tạo phòng', exact=True)
            expect(d).to_contain_text('Bộ thử RLA')
            d.get_by_label('Tên phòng', exact=True).fill('Thử thư viện')
            lost_commands = []

            def lost_command(route):
                if route.request.method == 'POST':
                    lost_commands.append(route.request.post_data_json)
                    route.fetch()
                    route.abort()
                else:
                    route.continue_()

            h.route(re.compile(r'.*/api/rooms$'), lost_command)
            d.get_by_role('button', name='Tạo phòng', exact=True).click()
            expect(h.locator('.room-topbar')).to_be_visible()
            h.unroute(re.compile(r'.*/api/rooms$'), lost_command)
            assert len(lost_commands) == 1
            h.get_by_role('button', name='Role', exact=True).click()
            h.locator('.room-sidebar').get_by_role('button', name='Bộ role', exact=True).click()
            expect(h.locator('.role-library-row')).to_have_count(24)
            h.get_by_role('button', name='Nạp bộ role…', exact=True).click()
            d = h.get_by_role('dialog')
            d.get_by_role('button', name='Chọn Bộ khởi đầu4 role', exact=True).click()
            d = h.get_by_role('dialog')
            expect(d).to_contain_text('Bỏ 24 định nghĩa cũ, thêm 4')
            other_host = contexts[0].new_page()
            other_host.set_default_timeout(15000)
            other_host.goto(WEB + '/#role/edit')
            expect(other_host.locator('.role-library-row')).to_have_count(24)
            row = other_host.locator('.role-library-row').filter(
                has=other_host.get_by_role('button', name='Chi tiết Dân làng', exact=True)
            )
            row.get_by_label('Số bản Dân làng', exact=True).fill('1')
            row.get_by_role('button', name='Lưu số bản', exact=True).click()
            expect(row.get_by_role('button', name='Lưu số bản', exact=True)).to_be_disabled()
            expect(d.get_by_role('alert')).to_contain_text('Bộ phòng đã thay đổi', timeout=14000)
            expect(d.get_by_role('button', name='Xác nhận áp dụng', exact=True)).to_be_disabled()
            d.get_by_role('button', name='Xem lại khác biệt', exact=True).click()
            expect(d.get_by_role('button', name='Xác nhận áp dụng', exact=True)).to_be_enabled()
            other_host.close()
            passed(
                'open-room-apply-confirm-pins-version-and-requires-review-after-another-tab-edits'
            )
            lost_commands.clear()
            h.route(re.compile(r'.*/api/rooms/[0-9a-f-]+/role-library/apply$'), lost_command)
            d.get_by_role('button', name='Xác nhận áp dụng', exact=True).click()
            expect(d.get_by_role('alert')).to_contain_text('Không kết nối')
            h.unroute(re.compile(r'.*/api/rooms/[0-9a-f-]+/role-library/apply$'), lost_command)
            h.reload()
            expect(h.locator('.role-library-row')).to_have_count(4)
            expect(h.get_by_role('status').filter(has_text='Đã sao chép bộ role')).to_be_visible()
            assert len(lost_commands) == 1
            h.get_by_role('button', name='Lưu bộ về thư viện…', exact=True).click()
            d = h.get_by_role('dialog')
            d.get_by_label('Tên bộ role', exact=True).fill('Bản sao từ sảnh')
            lost_commands.clear()
            h.route(re.compile(r'.*/api/rooms/[0-9a-f-]+/role-library/save$'), lost_command)
            d.get_by_role('button', name='Lưu thành bộ mới', exact=True).click()
            expect(d.get_by_role('alert')).to_contain_text('Không kết nối')
            h.unroute(re.compile(r'.*/api/rooms/[0-9a-f-]+/role-library/save$'), lost_command)
            h.reload()
            expect(h.get_by_role('status').filter(has_text='Đã lưu bộ cấu hình')).to_be_visible()
            assert len(lost_commands) == 1
            passed(
                'create-room-pinned-source-apply-and-save-room-config-recover-lost-ACK-without-duplicate-POST'
            )
            # Add is explicit: conflicting names never merge quantities.
            h.get_by_role('button', name='Nạp bộ role…', exact=True).click()
            d = h.get_by_role('dialog')
            d.get_by_role('button', name='Chọn Ma Sói cơ bản24', exact=True).click()
            d = h.get_by_role('dialog', name='Áp dụng bộ role vào phòng', exact=True)
            d.get_by_label('Cách nạp', exact=True).select_option('add')
            expect(d.get_by_role('alert')).to_contain_text('Tên trùng:')
            expect(d.get_by_role('button', name='Xác nhận áp dụng', exact=True)).to_be_disabled()
            d.get_by_role('button', name='Bỏ chọn tất cả', exact=True).click()
            d.get_by_label('Tìm role trong bộ nguồn', exact=True).fill('bao ve')
            d.get_by_label('Nạp Bảo vệ', exact=True).check()
            expect(d).to_contain_text('Giữ 4 định nghĩa và thêm 1')
            d.get_by_role('button', name='Xác nhận áp dụng', exact=True).click()
            expect(h.locator('.role-library-row')).to_have_count(5)
            passed(
                'add-selected-role-preserves-existing-config-and-name-collisions-never-merge-quantities'
            )
            # Reload the uploaded24-role source, then play three rounds with new art.
            h.get_by_role('button', name='Nạp bộ role…', exact=True).click()
            d = h.get_by_role('dialog')
            d.get_by_role('button', name='Bộ của tôi', exact=True).click()
            d.get_by_role('button', name='Chọn Bộ thử RLA', exact=True).click()
            h.get_by_role('dialog').get_by_role(
                'button', name='Xác nhận áp dụng', exact=True
            ).click()
            expect(h.locator('.role-library-row')).to_have_count(24)
            copied_icon = h.locator('.role-library-row img[src*="/icons/"]').first.get_attribute(
                'src'
            )
            assert copied_icon
            for role_name in ['Bảo vệ', 'Sói con']:
                row = h.locator('.role-library-row').filter(
                    has=h.get_by_role('button', name='Chi tiết ' + role_name, exact=True)
                )
                row.get_by_label('Số bản ' + role_name, exact=True).fill('1')
                row.get_by_role('button', name='Lưu số bản', exact=True).click()
                expect(row.get_by_role('button', name='Lưu số bản', exact=True)).to_be_disabled()

            def nav(page, tab, item=None):
                page.get_by_role('button', name=tab, exact=True).click()
                if item:
                    page.locator('.room-sidebar').get_by_role(
                        'button', name=item, exact=True
                    ).click()

            nav(h, 'Quản lý', 'Thông tin phòng')
            code = h.locator('.invite-line strong').inner_text()
            b.locator('.sidebar').get_by_role('button', name='Phòng của tôi', exact=False).click()
            b.get_by_role('button', name='Vào bằng mã', exact=True).click()
            d = b.get_by_role('dialog')
            d.get_by_label('Mã phòng', exact=True).fill(code)
            d.get_by_role('checkbox').check()
            d.get_by_role('button', name='Vào phòng', exact=True).click()
            expect(b.locator('.room-topbar')).to_be_visible()
            c = new()
            c.get_by_label('Tên hiển thị', exact=True).fill('Bạn chơi RLA')
            c.get_by_label('Mã phòng', exact=True).fill(code)
            c.get_by_role('checkbox').check()
            c.get_by_role('button', name='Vào phòng', exact=True).click()
            expect(c.locator('.room-topbar')).to_be_visible()
            for game in [1, 2, 3]:
                if game > 1:
                    nav(h, 'Quản lý', 'Kết quả & ván mới')
                    h.get_by_role('button', name='Bắt đầu trận mới trong sảnh', exact=True).click()
                    h.get_by_role('dialog').get_by_role(
                        'button', name='Bắt đầu ván mới', exact=True
                    ).click()
                    expect(h.locator('.room-phase')).to_contain_text('Sảnh chờ')
                    for player in [b, c]:
                        nav(player, 'Quản lý', 'Kết quả & ván mới')
                        player.get_by_role('button', name='Vào ván hiện tại', exact=True).click()
                        expect(player.locator('.room-phase')).to_contain_text('Sảnh chờ')
                    nav(h, 'Quản lý', 'Thông tin phòng')
                    assert h.locator('.invite-line strong').inner_text() == code
                nav(h, 'Quản lý', 'Thông tin phòng')
                h.get_by_role('button', name='Cài đặt phòng', exact=True).click()
                d = h.get_by_role('dialog')
                d.get_by_label('Tiếp tục nhận người chơi', exact=True).uncheck()
                d.get_by_role('button', name='Lưu cài đặt', exact=True).click()
                expect(d).not_to_be_visible()
                nav(h, 'Role', 'Phát role')
                if game == 2:
                    h.get_by_role('button', name='Chọn tối đa 3 role', exact=False).click()
                    h.get_by_role('button', name='Chọn kho role', exact=True).click()
                    d = h.get_by_role('dialog')
                    for check in d.get_by_role('checkbox').all():
                        check.uncheck()
                    for name in ['Bảo vệ', 'Sói con', 'Kẻ chán đời']:
                        d.get_by_label('Tham gia kho: ' + name, exact=True).check()
                    d.get_by_role('button', name='Áp dụng kho role', exact=True).click()
                    h.get_by_role(
                        'button', name='Xáo lượt và bắt đầu chọn role', exact=True
                    ).click()
                else:
                    h.get_by_role('button', name='Phát ngẫu nhiên', exact=False).click()
                    h.get_by_role('button', name='Phát role ngẫu nhiên', exact=True).click()
                h.get_by_role('dialog').get_by_role(
                    'button', name='Xác nhận phát role', exact=True
                ).click()
                if game == 2:
                    for player in [b, c]:
                        nav(player, 'Role', 'Role của tôi')
                    offered = []
                    for turn in [1, 2]:
                        current = None
                        for _ in range(150):
                            current = next(
                                (
                                    player
                                    for player in [b, c]
                                    if player.get_by_role(
                                        'button', name='Chọn role này', exact=True
                                    ).count()
                                ),
                                None,
                            )
                            if current:
                                break
                            h.wait_for_timeout(100)
                        assert current
                        offered.append(
                            current.get_by_role('button', name='Chọn role này', exact=True).count()
                        )
                        current.get_by_role(
                            'button', name='Random từ kho role hợp lệ', exact=True
                        ).click()
                        expect(
                            current.get_by_role('button', name='Chọn role này', exact=True)
                        ).to_have_count(0)
                    assert offered == [3, 2], offered
                expect(h.get_by_role('button', name='Bắt đầu ngày 0', exact=True)).to_be_visible()
                h.get_by_role('button', name='Bắt đầu ngày 0', exact=True).click()
                h.get_by_role('dialog').get_by_role(
                    'button', name='Bắt đầu Ngày 0', exact=True
                ).click()
                expect(h.locator('.room-phase')).to_contain_text('Ngày 0')
                for player in [b, c]:
                    expect(player.locator('.room-phase')).to_contain_text('Ngày 0', timeout=14000)
                nav(b, 'Chat')
                b.get_by_label('Nội dung tin nhắn', exact=True).fill(
                    f'Chơi từ bộ đã nhập · ván {game}'
                )
                b.get_by_role('button', name='Gửi tin', exact=True).click()
                nav(c, 'Chat')
                expect(
                    c.locator('.u3-message').filter(has_text=f'Chơi từ bộ đã nhập · ván {game}')
                ).to_have_count(1)
                if game == 2:
                    library_tab = contexts[1].new_page()
                    library_tab.set_default_timeout(15000)
                    library_sockets = []
                    library_tab.on(
                        'websocket',
                        lambda socket: (
                            library_sockets.append(socket.url) if '/api/' in socket.url else None
                        ),
                    )
                    library_tab.goto(WEB + '/#library/mine')
                    expect(library_tab.locator('.rla-set-row')).to_have_count(1)
                    library_tab.get_by_role(
                        'button', name='Mở bộ Bộ nhập cập nhật', exact=True
                    ).click()
                    library_tab.get_by_label('Mô tả bộ', exact=True).fill(
                        'Soạn bộ riêng trong lúc đang chơi.'
                    )
                    library_tab.get_by_role('button', name='Lưu bộ', exact=True).click()
                    expect(library_tab.locator('.rla-status')).to_contain_text('Đã lưu')
                    library_tab.locator('.rla-action-menu summary').click()
                    expect(
                        library_tab.get_by_role('button', name='Tạo phòng với bộ này', exact=True)
                    ).to_be_disabled()
                    assert not library_sockets, library_sockets
                    expect(b.locator('.room-phase')).to_contain_text('Ngày 0')
                    library_tab.close()
                    passed(
                        'active-player-saves-independent-library-without-creating-room-or-opening-game-socket'
                    )
                nav(h, 'Quản lý', 'Điều hành')
                h.get_by_role('button', name='Kết thúc trận…', exact=True).click()
                d = h.get_by_role('dialog')
                d.get_by_label('Bên thắng hoặc kết quả', exact=True).fill(f'RLA ván {game}')
                d.get_by_label('Giải thích kết quả', exact=True).fill(
                    'Quản trò kết thúc lượt kiểm tra thư viện.'
                )
                d.get_by_role('button', name='Kết thúc và công bố', exact=True).click()
                expect(h.locator('.room-phase')).to_contain_text('kết thúc', ignore_case=True)
                for player in [b, c]:
                    expect(player.locator('.room-phase')).to_contain_text(
                        'kết thúc', ignore_case=True, timeout=14000
                    )
                if game == 1:
                    source_tab = contexts[0].new_page()
                    source_tab.set_default_timeout(15000)
                    source_tab.goto(saved)
                    expect(source_tab.locator('.rla-status')).to_contain_text('Đã lưu')
                    source_tab.get_by_label('Tên bộ role', exact=True).fill('Nguồn đổi sau copy')
                    source_tab.get_by_role('button', name='Lưu bộ', exact=True).click()
                    expect(source_tab.locator('.rla-status')).to_contain_text('Đã lưu')
                    source_tab.locator('.rla-action-menu summary').click()
                    source_tab.get_by_role('button', name='Xóa bộ', exact=True).click()
                    source_tab.get_by_role('dialog').get_by_role(
                        'button', name='Xóa bộ đã lưu', exact=True
                    ).click()
                    expect(source_tab.locator('.rla-set-row')).to_have_count(1)
                    source_tab.close()
                    nav(h, 'Role', 'Danh mục')
                    expect(h.locator('.role-library-row')).to_have_count(24)
                    expect(h.locator('#role-panel-title')).to_have_text('Bộ thử RLA')
                    image_tab = contexts[0].new_page()
                    response = image_tab.goto(WEB + copied_icon)
                    assert response.status == 200
                    image_tab.close()
                    passed('editing-and-deleting-source-retains-24-role-snapshot-and-copied-icon')
            passed(
                'three-complete-library-games-random-draft-random-with-new-roles-and-same-lobby-code'
            )
            h.locator('.room-name-menu').click()
            h.get_by_role('button', name='Về trang vào làng', exact=True).click()
            h.get_by_role('button', name='Xem lịch sử Thử thư viện', exact=True).click()
            expect(
                h.get_by_role('dialog').get_by_role('button', name='Xem nhật ký', exact=False)
            ).to_have_count(3)
            passed('library-game-series-has-exactly-three-history-entries')
            assert not errors, errors
        except Exception:
            for i, context in enumerate(contexts):
                for j, page in enumerate(context.pages):
                    try:
                        page.screenshot(path=str(out / f'failure-{i}-{j}.png'))
                    except Exception:
                        pass
            traceback.print_exc()
            raise
        finally:
            (out / 'checks.json').write_text(
                json.dumps({'checks': checks, 'page_errors': errors}, ensure_ascii=False, indent=2)
            )
            browser.close()
    print(f'PASS RLA UI {len(checks)} groups ({args.mode})')


if __name__ == '__main__':
    main()
