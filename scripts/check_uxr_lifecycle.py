"""UXR lifecycle, role editing and home through actual browser UI only."""
import argparse
import json
from pathlib import Path
import re
import tempfile
import traceback
from playwright.sync_api import sync_playwright, expect, Error as PlaywrightError

ROOT=Path(__file__).resolve().parents[1]
WEB='http://127.0.0.1:4177'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--mode',choices=['postgres','redis'],default='postgres');args=parser.parse_args()
    out=ROOT/'.local/ux-evidence/latest'/args.mode;(out/'screenshots').mkdir(parents=True,exist_ok=True)
    checks=[];errors=[];contexts=[];failure=None;pages=[];held=[]
    def passed(name):checks.append({'case':name,'result':'pass'});print('PASS '+name,flush=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
        def new():
            context=browser.new_context(viewport={'width':1440,'height':900},accept_downloads=True)
            contexts.append(context);page=context.new_page();pages.append(page);page.set_default_timeout(15000)
            page.on('pageerror',lambda error:errors.append(str(error)));page.goto(WEB);expect(page.locator('.home-ui h1')).to_be_visible();return page
        def nav(page,tab,item=None):
            page.get_by_role('button',name=tab,exact=True).click()
            if item:page.locator('.room-sidebar').get_by_role('button',name=item,exact=True).click()
        def home(page):
            if page.locator('.home-ui').count():return
            page.locator('.room-name-menu').click();page.get_by_role('button',name='Về trang vào làng',exact=True).click();expect(page.locator('.home-ui')).to_be_visible()
        def join(page,name,code):
            page.get_by_label('Tên hiển thị',exact=True).fill(name);page.get_by_label('Mã phòng',exact=True).fill(code);page.get_by_role('checkbox').check();page.get_by_role('button',name='Vào phòng',exact=True).click();expect(page.locator('.room-topbar')).to_be_visible()
        def finish(page,label):
            nav(page,'Quản lý','Điều hành');page.get_by_role('button',name='Kết thúc trận…',exact=True).click();d=page.get_by_role('dialog',name='Kết thúc trận',exact=True)
            d.get_by_label('Bên thắng hoặc kết quả',exact=True).fill(label);d.get_by_label('Giải thích kết quả',exact=True).fill('Quản trò kết thúc ván kiểm tra UI.');d.get_by_role('button',name='Kết thúc và công bố',exact=True).click();expect(page.locator('.room-phase')).to_contain_text('kết thúc',ignore_case=True,timeout=14000)
        def start(page):
            page.get_by_role('button',name='Bắt đầu ngày 0',exact=True).click();page.get_by_role('dialog',name='Bắt đầu trận',exact=True).get_by_role('button',name='Bắt đầu Ngày 0',exact=True).click();expect(page.locator('.room-phase')).to_contain_text('Ngày 0')
        def close_registration(page):
            nav(page,'Quản lý','Thông tin phòng');page.get_by_role('button',name='Cài đặt phòng',exact=True).click();d=page.get_by_role('dialog',name='Cài đặt phòng',exact=True);d.get_by_label('Tiếp tục nhận người chơi',exact=True).uncheck();d.get_by_role('button',name='Lưu cài đặt',exact=True).click();expect(d).not_to_be_visible()
        def random_roles(page):
            nav(page,'Role','Phát role');page.get_by_role('button',name='Phát ngẫu nhiên',exact=False).click();page.get_by_role('button',name='Phát role ngẫu nhiên',exact=True).click();page.get_by_role('dialog',name='Bắt đầu phát role?',exact=True).get_by_role('button',name='Xác nhận phát role',exact=True).click();expect(page.get_by_role('button',name='Bắt đầu ngày 0',exact=True)).to_be_visible()
        try:
            h=new();h.get_by_role('button',name='Tạo phòng',exact=True).click();d=h.get_by_role('dialog',name='Tạo phòng',exact=True)
            d.get_by_label('Tên hiển thị',exact=True).fill('Chủ vòng đời UXR');d.get_by_label('Tên phòng',exact=True).fill('Vòng đời UXR');d.get_by_label('Số ghế người chơi',exact=True).fill('3');d.get_by_role('button',name='Tạo phòng',exact=True).click();expect(h.locator('.room-topbar')).to_be_visible()
            nav(h,'Quản lý','Thông tin phòng');code=h.locator('.invite-line strong').inner_text()
            a=new();b=new();join(a,'Mai vòng đời',code);join(b,'Nam vòng đời',code)
            nav(h,'Role','Bộ role');h.get_by_role('button',name='Nạp bộ role…',exact=True).click();h.get_by_role('dialog').get_by_role('button',name='Chọn Bộ khởi đầu4 role',exact=True).click();h.get_by_role('dialog').get_by_role('button',name='Xác nhận áp dụng',exact=True).click();expect(h.locator('.role-library-row')).to_have_count(4)
            h.get_by_role('button',name='Sửa Xạ thủ',exact=True).click();d=h.get_by_role('dialog',name='Sửa role',exact=True)
            original=d.get_by_label('Mô tả đầy đủ điều kiện, giới hạn và cách dùng',exact=True).input_value()
            for width,height in [(1440,900),(1024,768),(390,844),(320,740)]:
                h.set_viewport_size({'width':width,'height':height})
                for kind in ('passive','active'):
                    d.get_by_label('Loại role',exact=True).select_option(kind)
                    expect(d.locator('#role-description')).to_have_css('height','180px')
                expect(d.get_by_role('button',name='Lưu role',exact=True)).to_be_in_viewport()
                assert h.evaluate('document.documentElement.scrollWidth<=innerWidth')
                h.screenshot(path=str(out/f'screenshots/role-editor-rules-{width}.png'))
            d.get_by_label('Tiên tri soi ra',exact=True).fill('Trung lập UXR')
            d.get_by_label('Mô tả đầy đủ điều kiện, giới hạn và cách dùng',exact=True).fill(original+' Bản sửa UXR.')
            d.get_by_text('Icon role · chọn hoặc tải ảnh',exact=True).click()
            d.locator('input[type=file]').set_input_files({'name':'bad.svg','mimeType':'image/svg+xml','buffer':b'<svg/>'})
            expect(d.get_by_role('alert')).to_contain_text('PNG')
            d.locator('input[type=file]').set_input_files(str(ROOT/'frontend/public/assets/v1/role-hunter-v1-128.png'))
            expect(d.get_by_text('Đang dùng icon đã tải lên',exact=True)).to_be_visible()
            for _ in range(14):
                h.keyboard.press('Tab');assert h.evaluate("document.querySelector('dialog[open]').contains(document.activeElement)")
            h.keyboard.press('Escape');h.get_by_role('button',name='Sửa Xạ thủ',exact=True).click();d=h.get_by_role('dialog',name='Sửa role',exact=True)
            expect(d.get_by_label('Tiên tri soi ra',exact=True)).to_have_value('Trung lập UXR')
            d.get_by_role('button',name='Lưu role',exact=True).click();expect(d).not_to_be_visible();h.set_viewport_size({'width':1440,'height':900})
            for name in ['Dân làng','Xạ thủ']:
                row=h.locator('.role-library-row').filter(has=h.get_by_role('button',name='Chi tiết '+name,exact=True))
                row.get_by_label('Số bản '+name,exact=True).fill('1');row.get_by_role('button',name='Lưu số bản',exact=True).click();expect(row.get_by_role('button',name='Lưu số bản',exact=True)).to_be_disabled()
            passed('sample-loader-action-editor-180px-active-passive-collapsed-icon-upload-error-success-draft-focus-four-viewports')

            nav(a,'Role','Role của tôi');nav(b,'Chat');close_registration(h);random_roles(h)
            for page in (a,b):expect(page.locator('.room-phase')).to_contain_text('Đã phát role',timeout=14000)
            nav(b,'Role','Role của tôi')
            roles=[page.locator('.player-role-card h3').inner_text() for page in (a,b)];assert sorted(roles)==['Dân làng','Xạ thủ'],roles
            passed('random-role-distribution-updates-preopened-role-chat-and-header-without-reload')
            start(h)
            for page in (a,b):expect(page.locator('.room-phase')).to_contain_text('Ngày 0',timeout=14000)
            passive=next(page for page in (a,b) if page.locator('.player-role-card h3').inner_text()=='Dân làng')
            expect(passive.get_by_role('button',name='Yêu cầu dùng role…',exact=True)).to_be_disabled()
            # Open the second player's own DM before finish, then delay the room
            # response so the postgame channel snapshot arrives while its parent
            # room still says playing: the original duplicate-key race.
            nav(h,'Chat');h.locator('.room-sidebar').get_by_role('button',name='Nam vòng đời',exact=False).click();h.get_by_label('Nội dung tin nhắn',exact=True).fill('Tin riêng trước kết thúc UXR');h.get_by_role('button',name='Gửi tin',exact=True).click();expect(h.get_by_label('Nội dung tin nhắn',exact=True)).to_have_value('')
            nav(b,'Chat');b.locator('.room-sidebar').get_by_role('button',name='Quản trò',exact=False).click();expect(b.locator('.u3-message').filter(has_text='Tin riêng trước kết thúc UXR')).to_have_count(1)
            def hold_room(route):
                response=route.fetch();held.append((route,response))
            b.route(re.compile(r'.*/api/rooms/[0-9a-f-]{36}$'),hold_room)
            finish(h,'Ván ngẫu nhiên một UXR')
            expect(b.locator('.room-sidebar').get_by_role('button',name='Mai vòng đời',exact=False)).to_be_visible(timeout=14000)
            expect(b.locator('.room-phase')).to_contain_text('Ngày 0')
            labels=b.locator('.room-sidebar .room-entry-name').all_inner_texts()
            assert len(labels)==len(set(labels)),labels
            assert b.locator('.room-sidebar button.active').count()==1
            for route,response in held:route.fulfill(response=response)
            held.clear();b.unroute(re.compile(r'.*/api/rooms/[0-9a-f-]{36}$'),hold_room)
            expect(b.locator('.room-phase')).to_contain_text('kết thúc',ignore_case=True,timeout=14000)
            expect(b.locator('.u3-message').filter(has_text='Tin riêng trước kết thúc UXR')).to_have_count(1)
            shot=out/'screenshots/postgame-late-room-single-DM.png';b.screenshot(path=str(shot))
            passed('late-finish-room-response-postgame-DMs-have-unique-keys-one-active-entry-and-stay-in-own-conversation')

            nav(h,'Quản lý','Nhật ký')
            h.get_by_label('Loại sự kiện',exact=True).select_option('role')
            expect(h.locator('.transcript-item').filter(has_text='Tiên tri soi ra: Không rõ → Trung lập UXR')).not_to_have_count(0)
            expect(h.locator('.transcript-item').filter(has_text='Dân làng: 0 → 1 bản')).not_to_have_count(0)
            # Measure real rendered link contrast against the room background.
            link=h.get_by_role('link',name='Tải JSON',exact=True)
            normal=link.evaluate('(e)=>({color:getComputedStyle(e).color,decoration:getComputedStyle(e).textDecorationLine})')
            assert normal['color']=='rgb(189, 197, 255)' and 'underline' in normal['decoration'],normal
            link.focus();h.keyboard.press('Tab');h.keyboard.press('Shift+Tab');assert link.evaluate('(e)=>getComputedStyle(e).outlineStyle')!='none'
            link.hover();assert link.evaluate('(e)=>getComputedStyle(e).color')=='rgb(224, 228, 255)'
            for width,height in [(1440,900),(1024,768),(390,844),(320,740)]:
                h.set_viewport_size({'width':width,'height':height});expect(link).to_be_in_viewport();assert h.evaluate('document.documentElement.scrollWidth<=innerWidth')
                h.screenshot(path=str(out/f'screenshots/transcript-links-{width}.png'))
            h.set_viewport_size({'width':1440,'height':900})
            passed('role-edit-and-quantity-history-show-real-before-after-without-JSON-links-underlined-focus-hover-and-four-viewports')
            for game in (2,3):
                nav(h,'Quản lý','Kết quả & ván mới');h.get_by_role('button',name='Bắt đầu trận mới trong sảnh',exact=True).click();h.get_by_role('dialog',name='Bắt đầu ván mới',exact=True).get_by_role('button',name='Bắt đầu ván mới',exact=True).click();expect(h.locator('.room-phase')).to_contain_text('Sảnh chờ')
                for page in (a,b):
                    nav(page,'Quản lý','Kết quả & ván mới');page.get_by_role('button',name='Vào ván hiện tại',exact=True).click();expect(page.locator('.room-phase')).to_contain_text('Sảnh chờ')
                nav(h,'Quản lý','Thông tin phòng');assert h.locator('.invite-line strong').inner_text()==code
                if game==2:
                    # Kick is one final dialog. Cancel first, then perform it.
                    nav(h,'Quản lý','Thành viên');h.locator('.seat').filter(has_text='Nam vòng đời').get_by_role('button',name='Kick',exact=True).click()
                    d=h.get_by_role('dialog',name='Kick Nam vòng đời',exact=True);d.get_by_label('Lý do kick',exact=True).fill('Thử quản lý ghế UXR')
                    assert h.locator('dialog[open]').count()==1;d.get_by_role('button',name='Hủy',exact=True).click();expect(b.locator('.room-topbar')).to_be_visible()
                    h.locator('.seat').filter(has_text='Nam vòng đời').get_by_role('button',name='Kick',exact=True).click();d=h.get_by_role('dialog',name='Kick Nam vòng đời',exact=True);d.get_by_label('Lý do kick',exact=True).fill('Thử quản lý ghế UXR');d.get_by_role('button',name='Xác nhận kick',exact=True).click();expect(d).not_to_be_visible()
                    expect(b.locator('.home-ui')).to_be_visible(timeout=14000)
                    b.get_by_role('button',name='Vào bằng mã',exact=True).click();jd=b.get_by_role('dialog',name='Vào bằng mã',exact=True);jd.get_by_label('Mã phòng',exact=True).fill(code);jd.get_by_role('checkbox').check();jd.get_by_role('button',name='Vào phòng',exact=True).click();expect(b.locator('.room-topbar')).to_be_visible()
                    passed('kick-has-one-final-confirm-cancel-keeps-seat-kick-removes-access-and-open-lobby-can-rejoin')
                nav(a,'Role','Role của tôi');nav(b,'Quản lý','Thông tin phòng');close_registration(h)
                if game==2:
                    nav(h,'Role','Phát role');h.get_by_role('button',name='Chọn tối đa 3 role',exact=False).click();h.get_by_role('button',name='Chọn kho role',exact=True).click();pool=h.get_by_role('dialog',name='Chọn kho role',exact=True)
                    pool.get_by_label('Tìm role',exact=True).fill('dan');expect(pool.get_by_role('checkbox')).to_have_count(1);pool.get_by_label('Tìm role',exact=True).fill('')
                    pool.get_by_label('Lọc phe trong kho',exact=True).select_option(label='Làng');expect(pool.get_by_role('checkbox')).to_have_count(3);pool.get_by_label('Lọc phe trong kho',exact=True).select_option('')
                    for check in pool.get_by_role('checkbox').all():check.uncheck()
                    for name in ('Dân làng','Xạ thủ'):pool.get_by_label('Tham gia kho: '+name,exact=True).check()
                    pool.get_by_role('button',name='Áp dụng kho role',exact=True).click();h.get_by_role('button',name='Xáo lượt và bắt đầu chọn role',exact=True).click();h.get_by_role('dialog').get_by_role('button',name='Xác nhận phát role',exact=True).click()
                    nav(b,'Role','Role của tôi');counts=[]
                    for _turn in range(2):
                        current=None
                        for _ in range(150):
                            current=next((page for page in (a,b) if page.get_by_role('button',name='Chọn role này',exact=True).count()),None)
                            if current:break
                            h.wait_for_timeout(100)
                        assert current,'Draft has no active player';counts.append(current.get_by_role('button',name='Chọn role này',exact=True).count());current.get_by_role('button',name='Chọn role này',exact=True).first.click();expect(current.get_by_role('button',name='Chọn role này',exact=True)).to_have_count(0)
                    assert counts==[2,1],counts
                else:random_roles(h)
                for page in (a,b):expect(page.locator('.room-phase')).to_contain_text('Đã phát role',timeout=14000)
                start(h)
                if game==2:
                    nav(h,'Quản lý','Người chơi');h.locator('.board-player').filter(has_text='Nam vòng đời').get_by_role('button',name='Thao tác',exact=True).click()
                    identity=h.get_by_role('dialog',name='Nam vòng đời',exact=True);identity.get_by_role('button',name='Role và phe',exact=True).click()
                    identity.get_by_label('Role mới',exact=True).select_option(label='Tiên Tri · Làng')
                    identity.get_by_role('button',name='Đổi role',exact=True).click();confirm=h.get_by_role('dialog',name='Đổi role',exact=True)
                    assert h.locator('dialog[open]').count()==1;h.keyboard.press('Escape');expect(identity).to_be_visible()
                    identity.get_by_role('button',name='Đổi role',exact=True).click();h.get_by_role('dialog',name='Đổi role',exact=True).get_by_role('button',name='Xác nhận đổi role',exact=True).click()
                    expect(identity.locator('.host-player-drawer-header')).to_contain_text('Tiên Tri')
                    identity.get_by_label('Phe hiện tại',exact=True).fill('Trung lập');identity.get_by_role('button',name='Đổi phe',exact=True).click();h.get_by_role('dialog',name='Đổi phe',exact=True).get_by_role('button',name='Xác nhận đổi phe',exact=True).click()
                    expect(identity.locator('.host-player-drawer-header')).to_contain_text('Trung lập')
                    identity.get_by_label('Đội chat hiện tại',exact=True).fill('Điều tra');identity.get_by_role('button',name='Đổi đội chat',exact=True).click();h.get_by_role('dialog',name='Đổi đội chat',exact=True).get_by_role('button',name='Xác nhận đổi đội chat',exact=True).click()
                    expect(identity.get_by_text('Đội chat hiện tại:',exact=False).first).to_contain_text('Điều tra')
                    identity.get_by_role('button',name='Đóng người chơi',exact=True).click()
                    passed('role-faction-team-use-single-app-confirm-with-explicit-before-after-and-cancel-keeps-original')
                finish(h,f'Ván {game} UXR')
                for page in (a,b):expect(page.locator('.room-phase')).to_contain_text('kết thúc',ignore_case=True,timeout=14000)
            home(h);expect(h.locator('.room-row[data-room-series]')).to_have_count(1)
            h.get_by_role('button',name='Xem lịch sử Vòng đời UXR',exact=True).click();expect(h.get_by_role('dialog').get_by_role('button',name=re.compile('Xem nhật ký'))).to_have_count(3);assert [text.strip() for text in h.get_by_role('dialog').locator('.room-row h3').all_inner_texts()]==['Ván 3','Ván 2','Ván 1']
            h.get_by_role('button',name='Xem nhật ký ván 1',exact=True).click();expect(h.locator('.transcript-header')).to_contain_text('Ván ngẫu nhiên một UXR')
            passed('three-complete-random-draft-random-games-one-lobby-code-pool-search-faction-filter-and-exact-history-game')
            home(h);h.get_by_role('button',name='Lịch sử',exact=True).click();h.get_by_label('Tìm phòng',exact=True).fill('vong doi');h.get_by_role('button',name='Xem lịch sử Vòng đời UXR',exact=True).click();h.get_by_role('button',name='Xem nhật ký ván 2',exact=True).click();expect(h.locator('.transcript-header')).to_contain_text('Ván 2 UXR')
            h.go_back();expect(h.get_by_label('Tìm phòng',exact=True)).to_have_value('vong doi');expect(h.locator('[data-room-series]')).to_have_count(1)
            h.reload();expect(h.get_by_label('Tìm phòng',exact=True)).to_have_value('vong doi');expect(h.locator('[data-room-series]')).to_have_count(1)
            h.go_forward();expect(h.locator('.transcript-header')).to_contain_text('Ván 2 UXR');h.go_back();expect(h.get_by_label('Tìm phòng',exact=True)).to_have_value('vong doi')
            # Continue the leave/cancel checks from the latest game.
            h.get_by_role('button',name='Phòng của tôi',exact=True).click()
            passed('home-history-tab-search-and-room-context-survive-browser-back-reload-and-forward')

            nav(a,'Quản lý','Kết quả & ván mới');a.get_by_role('button',name='Rời trận',exact=True).click();expect(a.locator('.home-ui')).to_be_visible();a.get_by_role('button',name='Xem lịch sử Vòng đời UXR',exact=True).click();a.get_by_role('button',name='Xem nhật ký ván 3',exact=True).click();expect(a.locator('.transcript-header')).to_contain_text('Ván 3 UXR')
            home(h);h.get_by_role('button',name='Xem lịch sử Vòng đời UXR',exact=True).click();h.get_by_role('button',name='Xem nhật ký ván 3',exact=True).click();nav(h,'Quản lý','Kết quả & ván mới');h.get_by_role('button',name='Bắt đầu trận mới trong sảnh',exact=True).click();h.get_by_role('dialog',name='Bắt đầu ván mới',exact=True).get_by_role('button',name='Bắt đầu ván mới',exact=True).click();expect(h.locator('.room-phase')).to_contain_text('Sảnh chờ')
            nav(b,'Quản lý','Kết quả & ván mới');b.get_by_role('button',name='Vào ván hiện tại',exact=True).click();expect(b.locator('.room-phase')).to_contain_text('Sảnh chờ')
            nav(h,'Quản lý','Thông tin phòng');h.get_by_role('button',name='Đóng sảnh',exact=True).click();h.get_by_role('dialog',name='Đóng sảnh',exact=True).get_by_role('button',name='Đóng sảnh',exact=True).click();expect(h.locator('.home-ui')).to_be_visible();expect(b.locator('.home-ui')).to_be_visible(timeout=14000)
            assert h.get_by_role('button',name='Tiếp tục',exact=True).count()==0
            expect(h.locator('[data-room-series]')).to_have_count(1)
            passed('leave-finished-game-preserves-history-and-cancel-next-lobby-releases-members-with-one-old-history-row')
            # Both host and player explicitly log out; a same-name session is
            # deliberately a new identity and the UI never calls that recovery.
            for page,name in [(h,'Chủ vòng đời UXR'),(a,'Mai vòng đời')]:
                home(page);page.get_by_role('button',name='Tài khoản: '+name,exact=True).first.click();page.get_by_role('button',name='Đăng xuất…',exact=True).click();page.get_by_role('button',name='Đăng xuất phiên khách',exact=True).click();expect(page.get_by_label('Tên hiển thị',exact=True)).to_be_visible();page.reload();expect(page.get_by_label('Tên hiển thị',exact=True)).to_be_visible();assert page.locator('[data-room-series]').count()==0
                page.get_by_label('Tên hiển thị',exact=True).fill(name);page.get_by_label('Mã phòng',exact=True).fill('NOTFOUND12');page.get_by_role('checkbox').check();page.get_by_role('button',name='Vào phòng',exact=True).click();expect(page.locator('[data-server-error]')).not_to_be_empty();assert page.locator('[data-room-series]').count()==0
            passed('host-and-player-confirmed-logout-revokes-session-reload-and-same-name-do-not-claim-to-recover-history')
            assert not errors,errors
        except Exception:
            failure=traceback.format_exc();print(failure,flush=True)
            for index,page in enumerate(pages):
                if not page.is_closed():page.screenshot(path=str(out/f'screenshots/lifecycle-failure-{index}.png'))
        finally:
            for route,response in held:
                try:route.fulfill(response=response)
                except PlaywrightError:pass
            for context in contexts:context.close()
            browser.close()
    (out/'lifecycle.json').write_text(json.dumps({'result':'fail' if failure else 'pass','mode':args.mode,'checks':checks,'page_errors':errors,'failure':failure,'business_setup':'UI only; no API/SQL fixture writes; real room-response delay','viewport_only':True},ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'result':'fail' if failure else 'pass','checks':len(checks)}),flush=True)
    if failure:raise SystemExit(1)


if __name__=='__main__':main()
