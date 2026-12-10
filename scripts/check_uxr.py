"""UXR browser regression. Business state is created only through visible UI.

Run against the disposable UXR API/Vite services. No API/SQL fixture writes,
application function calls or session injection. Persistent profiles live in /tmp.
"""
import argparse
import json
from pathlib import Path
import re
import tempfile
import traceback
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / '.local/ux-evidence/latest'
WEB = 'http://127.0.0.1:4177'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--mode', choices=['postgres', 'redis'], default='postgres')
    args = parser.parse_args()
    out = OUT / args.mode
    (out / 'screenshots').mkdir(parents=True, exist_ok=True)
    checks, errors, requests = [], [], []
    failure = None
    profiles = Path(tempfile.mkdtemp(prefix='ma-soi-uxr-browser-'))
    actors = {}
    code = None
    def save():
        (out / 'results.json').write_text(json.dumps({'result': 'fail' if failure else 'running', 'mode': args.mode,
          'checks': checks, 'page_errors': errors, 'failure': failure, 'business_setup': 'UI only; persistent browser profiles; no API/SQL writes',
          'viewport_only': True, 'load_500_accepted': False}, ensure_ascii=False, indent=2)+'\n')
        (out / 'requests.json').write_text(json.dumps(requests, ensure_ascii=False, indent=2)+'\n')
    def passed(case):
        checks.append({'case': case, 'result': 'pass'})
        print('PASS '+case, flush=True); save()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=['--no-sandbox', '--disable-dev-shm-usage'])
        def actor(key, persistent=False):
            if persistent:
                context = p.chromium.launch_persistent_context(str(profiles/key), headless=True,
                  args=['--no-sandbox', '--disable-dev-shm-usage'], viewport={'width':1440,'height':900})
                page = context.pages[0]
            else:
                context = browser.new_context(viewport={'width':1440,'height':900}); page = context.new_page()
            page.set_default_timeout(15000)
            page.on('pageerror', lambda error: errors.append({'actor':key,'error':str(error)}))
            page.on('request', lambda request: requests.append({'actor':key,'method':request.method,'path':request.url.split(WEB)[-1].split('?')[0]}) if '/api/' in request.url else None)
            page.goto(WEB); expect(page.locator('.home-ui h1')).to_be_visible()
            actors[key]=(context,page)
            return page
        def shot(page, name): page.screenshot(path=str(out/'screenshots'/f'{name}.png'))
        def nav(page, tab, item=None):
            page.get_by_role('button', name=tab, exact=True).click()
            if item: page.locator('.room-sidebar').get_by_role('button', name=item, exact=True).click()
        def go_home(page):
            page.locator('.room-name-menu').click()
            page.get_by_role('button', name='Về trang vào làng', exact=True).click()
            expect(page.locator('.home-ui')).to_be_visible()
        def join(page, name, room_code):
            page.get_by_label('Tên hiển thị', exact=True).fill(name)
            page.get_by_label('Mã phòng', exact=True).fill(room_code)
            page.get_by_role('checkbox').check()
            page.get_by_role('button', name='Vào phòng', exact=True).click()
            expect(page.locator('.room-topbar')).to_be_visible()
        def add_role(page, name, faction, team):
            page.get_by_role('button', name='+ Thêm role', exact=True).click()
            dialog = page.get_by_role('dialog', name='Thêm role mới', exact=True)
            dialog.get_by_label('Tên role', exact=True).fill(name)
            dialog.get_by_label('Mô tả đầy đủ điều kiện, giới hạn và cách dùng', exact=True).fill('Gửi đề nghị tự do, quản trò tự quyết định. Được dùng vào ngày và đêm.')
            dialog.get_by_label('Phe', exact=True).fill(faction)
            dialog.get_by_label('Tiên tri soi ra', exact=True).fill(faction)
            dialog.get_by_label('Đội chat (tùy chọn)', exact=True).fill(team)
            dialog.get_by_label('Loại role', exact=True).select_option('active')
            phase = dialog.get_by_role('group', name='Pha được gửi yêu cầu tự do', exact=True)
            phase.get_by_label('ngày', exact=True).check(); phase.get_by_label('đêm', exact=True).check()
            dialog.get_by_label('Được tự mở chat quản trò', exact=True).check()
            expect(dialog.locator('#role-description')).to_have_css('height','180px')
            assert not dialog.locator('.role-icon-picker').is_visible()
            dialog.get_by_role('button', name='Lưu role', exact=True).click()
            expect(dialog).not_to_be_visible()
        def choose_named(select, text):
            option=select.locator('option').filter(has_text=text)
            select.select_option(value=option.first.get_attribute('value'))
        def send(page,text,label='Gửi tin'):
            field=page.get_by_label('Nội dung tin nhắn',exact=True)
            field.fill(text);page.get_by_role('button',name=label,exact=True).click()
            expect(field).to_have_value('')
        def advance(host,label):
            nav(host,'Quản lý','Điều hành')
            host.get_by_role('button',name='Chuyển sang '+label,exact=True).click()
            host.get_by_role('dialog',name='Chuyển pha',exact=True).get_by_role('button',name='Chuyển sang '+label,exact=True).click()
            expect(host.locator('.room-phase')).to_contain_text(label)
        def player_drawer(host,name):
            nav(host,'Quản lý','Người chơi')
            host.locator('.board-player').filter(has_text=name).get_by_role('button',name='Thao tác',exact=True).click()
            drawer=host.get_by_role('dialog',name=name,exact=True)
            expect(drawer).to_be_visible()
            return drawer
        def slow(host,seconds):
            nav(host,'Quản lý','Cài đặt')
            host.get_by_role('button',name='Cài đặt chat',exact=True).click()
            d=host.get_by_role('dialog',name='Cài đặt chat',exact=True)
            d.get_by_label('Slow mode cho người chơi',exact=True).select_option(str(seconds))
            d.get_by_role('button',name='Lưu chính sách',exact=True).click()
            host.get_by_role('dialog',name='Đổi quyền chat',exact=True).get_by_role('button',name='Lưu quyền chat',exact=True).click()
            expect(d).to_be_visible()
            d.get_by_role('button',name='Đóng',exact=True).click()
        def finish(host,label):
            nav(host,'Quản lý','Điều hành')
            host.get_by_role('button',name='Kết thúc trận…',exact=True).click()
            d=host.get_by_role('dialog',name='Kết thúc trận',exact=True)
            d.get_by_label('Bên thắng hoặc kết quả',exact=True).fill(label)
            d.get_by_label('Giải thích kết quả',exact=True).fill('Kiểm tra UI, kết quả do quản trò quyết định.')
            d.get_by_role('button',name='Kết thúc và công bố',exact=True).click()
            expect(host.locator('.room-phase')).to_contain_text('Kết thúc',ignore_case=True,timeout=14000)
        try:
            h=actor('host', True)
            for width,height in [(1440,900),(1024,768),(390,844),(320,740)]:
                h.set_viewport_size({'width':width,'height':height})
                assert h.evaluate('document.documentElement.scrollWidth<=innerWidth')
                expect(h.get_by_role('button',name='Vào phòng',exact=True)).to_be_in_viewport()
                shot(h,f'guest-{width}')
            h.set_viewport_size({'width':1440,'height':900})
            h.get_by_role('button',name='Tạo phòng',exact=True).click()
            d=h.get_by_role('dialog',name='Tạo phòng',exact=True)
            d.get_by_label('Tên hiển thị',exact=True).fill('Chủ UXR')
            long_name='Phòng sương '+('Đ'*(120-len('Phòng sương ')))
            assert len(long_name)==120
            d.get_by_label('Tên phòng',exact=True).fill(long_name)
            expect(d.locator('.character-count')).to_have_text('120/120')
            d.get_by_label('Tên phòng',exact=True).press('End');d.get_by_label('Tên phòng',exact=True).type('x')
            expect(d.get_by_label('Tên phòng',exact=True)).to_have_value(long_name)
            d.get_by_label('Tên phòng',exact=True).fill('Phòng kiểm tra UXR')
            d.get_by_label('Số ghế người chơi',exact=True).fill('4')
            d.get_by_role('button',name='Tạo phòng',exact=True).click()
            expect(h.locator('.room-topbar')).to_be_visible()
            expect(h.locator('.room-label')).to_have_text('Phòng kiểm tra UXR')
            nav(h,'Quản lý','Thông tin phòng')
            code=h.locator('.invite-line strong').inner_text()
            assert len(code)==12
            passed('guest-host-create-room-name-cap-and-real-room-header')

            a=actor('a',True)
            a.get_by_label('Tên hiển thị',exact=True).fill('Mai UXR')
            a.get_by_label('Mã phòng',exact=True).fill('NOTFOUND12')
            a.get_by_role('checkbox').check()
            a.get_by_role('button',name='Vào phòng',exact=True).click()
            expect(a.locator('[data-server-error]')).not_to_be_empty()
            expect(a.get_by_label('Tên hiển thị',exact=True)).to_have_value('Mai UXR')
            expect(a.get_by_label('Tên hiển thị',exact=True)).to_have_attribute('readonly','')
            assert len([r for r in requests if r['actor']=='a' and r['method']=='POST' and r['path']=='/api/auth/guest'])==1
            a.get_by_label('Mã phòng',exact=True).fill(code)
            a.get_by_role('button',name='Vào phòng',exact=True).click()
            expect(a.locator('.room-topbar')).to_be_visible()
            assert len([r for r in requests if r['actor']=='a' and r['method']=='POST' and r['path']=='/api/auth/guest'])==1
            b=actor('b');join(b,'Nam UXR',code)
            c=actor('c');join(c,'An UXR',code)
            passed('failed-join-keeps-guest-identity-consent-and-retry-does-not-create-new-account')

            for page,key in [(h,'host'),(a,'a')]:
                go_home(page)
                for width,height in [(1440,900),(1024,768),(390,844),(320,740)]:
                    page.set_viewport_size({'width':width,'height':height})
                    expect(page.get_by_role('button',name='Tiếp tục',exact=True)).to_be_in_viewport()
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    assert page.locator('form').count()==0
                    shot(page,f'active-{key}-{width}')
                page.set_viewport_size({'width':1440,'height':900})
                page.get_by_role('button',name=re.compile('Tài khoản:')).first.click()
                page.get_by_role('button',name='Đăng xuất…',exact=True).click()
                expect(page.locator('dialog[open]')).to_have_count(1)
                expect(page.get_by_role('dialog')).to_contain_text('chưa có cách lấy lại bằng tên')
                expect(page.get_by_role('button',name='Giữ phiên',exact=True)).to_be_focused()
                if key=='host':expect(page.get_by_role('dialog')).to_contain_text('Quyền quản trò')
                shot(page,f'logout-warning-{key}')
                page.keyboard.press('Escape')
                expect(page.get_by_role('button',name='Tiếp tục',exact=True)).to_be_visible()
                actors[key][0].close()
                new=actor(key,True)
                expect(new.get_by_role('button',name='Tiếp tục',exact=True)).to_be_visible()
                new.get_by_role('button',name='Tiếp tục',exact=True).click()
                expect(new.locator('.room-topbar')).to_be_visible()
                if key=='host':h=new
                else:a=new
            passed('host-and-player-cancel-logout-and-reopen-real-persistent-browser-profile-keeps-room')

            nav(h,'Role','Bộ role')
            expect(h.get_by_role('button',name='Nạp bộ role mẫu',exact=True)).to_be_visible()
            add_role(h,'Tiên Tri UXR','Làng','')
            add_role(h,'Sói đầu đàn UXR','Sói','Sói')
            add_role(h,'Sói chiến binh UXR','Sói','Sói')
            passed('empty-role-library-exposes-samples-and-role-editor-prioritizes-rules-before-collapsed-icons')
            nav(h,'Quản lý','Thông tin phòng')
            h.get_by_role('button',name='Cài đặt phòng',exact=True).click()
            settings=h.get_by_role('dialog',name='Cài đặt phòng',exact=True)
            settings.get_by_label('Tiếp tục nhận người chơi',exact=True).uncheck()
            settings.get_by_role('button',name='Lưu cài đặt',exact=True).click()
            expect(settings).not_to_be_visible()
            nav(a,'Role','Role của tôi');nav(c,'Quản lý','Thông tin phòng')
            nav(h,'Role','Phát role')
            h.get_by_role('button',name='Chọn tối đa 3 role',exact=False).click()
            h.get_by_role('button',name='Chọn kho role',exact=True).click()
            pool=h.get_by_role('dialog',name='Chọn kho role',exact=True)
            for check in pool.get_by_role('checkbox').all():check.check()
            pool.get_by_role('button',name='Áp dụng kho role',exact=True).click()
            h.get_by_role('button',name='Xáo lượt và bắt đầu chọn role',exact=True).click()
            h.get_by_role('dialog').get_by_role('button',name='Xác nhận phát role',exact=True).click()
            for page in (a,b,c):expect(page.locator('.room-phase')).to_contain_text('Đang chọn role',timeout=14000)
            passed('draft-start-updates-preopened-role-chat-management-and-header-without-reload')
            for page in (a,b,c):nav(page,'Role','Role của tôi')
            seen_counts=[]
            for turn in range(3):
                picked=None
                for _ in range(150):
                    for page in (a,b,c):
                        if page.get_by_role('button',name='Chọn role này',exact=True).count():picked=page;break
                    if picked:break
                    h.wait_for_timeout(100)
                assert picked,'No active draft turn'
                seen_counts.append(picked.get_by_role('button',name='Chọn role này',exact=True).count())
                if turn==1:
                    expect(h.locator('.distribution-current-turn')).to_contain_text('LƯỢT 2',timeout=14000)
                    h.get_by_role('button',name='Chọn ngẫu nhiên hộ',exact=True).click()
                    random_dialog=h.get_by_role('dialog',name=re.compile('Random hộ '))
                    random_dialog.get_by_label('Lý do chọn hộ',exact=True).fill('Người chơi không thể chọn trong lượt thử UXR.')
                    random_dialog.get_by_role('button',name='Xác nhận Random hộ',exact=True).click();expect(random_dialog).not_to_be_visible()
                else:
                    picked.get_by_role('button',name='Chọn role này',exact=True).first.click()
                expect(picked.get_by_role('button',name='Chọn role này',exact=True)).to_have_count(0)
            assert seen_counts==[3,2,1],seen_counts
            passed('host-random-for-current-player-uses-confirmed-turn-and-pool-stays-three-two-one')
            for page in (a,b,c):expect(page.locator('.room-phase')).to_contain_text('Đã phát role',timeout=14000)
            expect(h.get_by_role('button',name='Bắt đầu ngày 0',exact=True)).to_be_visible()
            h.get_by_role('button',name='Bắt đầu ngày 0',exact=True).click()
            h.get_by_role('dialog',name='Bắt đầu trận',exact=True).get_by_role('button',name='Bắt đầu Ngày 0',exact=True).click()
            for page in (a,b,c):expect(page.locator('.room-phase')).to_contain_text('Ngày 0',timeout=14000)
            passed('draft-turns-three-two-one-and-assigned-day0-statuses-stay-consistent')

            a.get_by_role('button',name='Yêu cầu dùng role…',exact=True).click()
            req=a.get_by_role('dialog',name='Yêu cầu dùng role',exact=True)
            req.get_by_label('Nội dung gửi quản trò',exact=True).fill('Tôi muốn tác động Nam UXR, không phải bản thân Mai.')
            req.get_by_role('button',name='Gửi yêu cầu',exact=True).click()
            expect(req).not_to_be_visible()
            nav(h,'Quản lý','Yêu cầu role')
            h.get_by_role('button',name='Xử lý yêu cầu',exact=True).first.click()
            review=h.get_by_role('dialog',name='Xử lý yêu cầu',exact=True)
            expect(review.get_by_label('Người cần thao tác',exact=True)).to_have_value('')
            expect(review.get_by_role('button',name='Mở người chơi',exact=True)).to_be_disabled()
            review.get_by_label('Người cần thao tác',exact=True).select_option(value=review.get_by_label('Người cần thao tác',exact=True).locator('option').filter(has_text='Nam UXR').get_attribute('value'))
            review.get_by_role('button',name='Mở người chơi',exact=True).click()
            expect(h.locator('.host-player-drawer')).to_contain_text('Nam UXR')
            shot(h,'request-explicit-target')
            h.keyboard.press('Escape')
            expect(review).to_be_visible()
            review.get_by_label('Phản hồi cho người gửi',exact=True).fill('Đã kiểm tra đúng Nam, không tự áp dụng tác động.')
            review.get_by_label('Trạng thái',exact=True).select_option('accepted')
            review.get_by_role('button',name='Lưu phản hồi',exact=True).click()
            expect(review).not_to_be_visible()
            passed('request-review-starts-with-no-target-requires-explicit-choice-and-opens-correct-person')
            expect(a.locator('.u3-request').filter(has_text='Tôi muốn tác động Nam UXR')).to_contain_text('Đã kiểm tra đúng Nam, không tự áp dụng tác động.',timeout=12000)
            # A new request must never inherit the target selected for the first.
            a.get_by_role('button',name='Yêu cầu dùng role…',exact=True).click()
            req=a.get_by_role('dialog',name='Yêu cầu dùng role',exact=True)
            req.get_by_label('Nội dung gửi quản trò',exact=True).fill('Yêu cầu thứ hai, cần chọn lại mục tiêu.')
            req.get_by_role('button',name='Gửi yêu cầu',exact=True).click()
            expect(req).not_to_be_visible()
            h.locator('[data-request-id]').filter(has_text='Yêu cầu thứ hai').get_by_role('button',name='Xử lý yêu cầu',exact=True).click()
            review=h.get_by_role('dialog',name='Xử lý yêu cầu',exact=True)
            expect(review.get_by_label('Người cần thao tác',exact=True)).to_have_value('')
            expect(review.get_by_role('button',name='Mở người chơi',exact=True)).to_be_disabled()
            h.keyboard.press('Escape');expect(review).not_to_be_visible()
            passed('successive-request-clears-target-and-escape-does-not-apply-action')
            withdrawn=a.locator('.u3-request').filter(has_text='Yêu cầu thứ hai');withdrawn.get_by_role('button',name='Rút yêu cầu',exact=True).click();a.get_by_role('dialog',name='Rút yêu cầu dùng role',exact=True).get_by_role('button',name='Rút yêu cầu',exact=True).click();expect(withdrawn).to_contain_text('Đã rút')
            passed('player-withdraws-request-with-confirmation-and-original-content-remains')


            nav(h,'Quản lý','Điều hành')
            h.get_by_role('button',name='Tạm dừng…',exact=True).click()
            d=h.get_by_role('dialog',name='Tạm dừng trận',exact=True)
            d.get_by_label('Lý do tạm dừng',exact=True).fill('Chờ người chơi')
            assert h.locator('dialog[open]').count()==1
            shot(h,'pause-single-confirm')
            d.get_by_role('button',name='Tạm dừng',exact=True).click()
            expect(h.locator('.room-phase')).to_contain_text('Tạm dừng')
            h.get_by_role('button',name='Tiếp tục trận',exact=True).click()
            h.get_by_role('dialog',name='Tiếp tục trận',exact=True).get_by_role('button',name='Tiếp tục trận',exact=True).click()
            expect(h.locator('.room-phase')).not_to_contain_text('Tạm dừng')
            passed('pause-form-is-final-confirmation-with-required-reason-resume-retains-confirm')

            for seconds in (2,10):
                slow(h,seconds)
                nav(a,'Chat');nav(h,'Chat')
                expect(a.get_by_label('Nội dung tin nhắn',exact=True)).to_be_visible()
                send(a,f'Slow {seconds} giây - tin đầu')
                field=a.get_by_label('Nội dung tin nhắn',exact=True);field.fill(f'Nháp slow {seconds}')
                expect(a.locator('.u3-composer-help')).to_contain_text('gửi tiếp sau')
                countdown=a.locator('.u3-composer-help').inner_text()
                value=int(re.search(r'sau (\d+)s',countdown).group(1));assert 0<value<=seconds,countdown
                before=len([r for r in requests if r['actor']=='a' and r['method']=='POST' and '/messages' in r['path']])
                field.press('Enter');a.wait_for_timeout(150)
                assert len([r for r in requests if r['actor']=='a' and r['method']=='POST' and '/messages' in r['path']])==before
                expect(field).to_have_value(f'Nháp slow {seconds}')
                send(h,f'Host không slow {seconds} a');send(h,f'Host không slow {seconds} b')
                expect(a.get_by_role('button',name='Gửi tin',exact=True)).to_be_enabled(timeout=13000)
                field.press('Enter');expect(field).to_have_value('')
            slow(h,0)
            passed('slow-mode-2-and-10-never-start-at-3-or-11-enter-keeps-draft-and-host-exempt')

            nav(a,'Chat')
            field=a.get_by_label('Nội dung tin nhắn',exact=True);field.fill('Nháp mất mạng UXR')
            actors['a'][0].set_offline(True)
            expect(a.locator('.room-live-state')).to_contain_text('Mất mạng')
            expect(a.locator('.room-connection-notice')).to_contain_text('Tin nháp được giữ')
            a.wait_for_timeout(6500)
            expect(a.locator('.room-sidebar')).to_contain_text('general')
            assert 'Failed to fetch' not in a.locator('body').inner_text()
            shot(a,'offline-retained-context')
            actors['a'][0].set_offline(False)
            expect(a.get_by_label('Nội dung tin nhắn',exact=True)).to_have_value('Nháp mất mạng UXR',timeout=12000)
            expect(a.get_by_role('button',name='Gửi tin',exact=True)).to_be_enabled(timeout=12000)
            a.get_by_label('Nội dung tin nhắn',exact=True).press('Enter')
            expect(a.get_by_label('Nội dung tin nhắn',exact=True)).to_have_value('')
            expect(a.locator('.u3-message').filter(has_text='Nháp mất mạng UXR')).to_have_count(1)
            passed('offline-localized-status-retains-authorized-context-and-draft-online-recovers-with-one-send')

            def unavailable(route):route.fulfill(status=503,content_type='application/json',body='{"detail":"Tạm thời chưa tải được quyền"}')
            a.get_by_label('Nội dung tin nhắn',exact=True).fill('Nháp khi quyền lỗi')
            a.route('**/channels/snapshot',unavailable)
            expect(a.locator('.room-connection-notice')).to_be_visible(timeout=12000)
            expect(a.locator('.room-live-state')).to_contain_text('Chưa tải được quyền')
            expect(a.locator('.room-sidebar')).to_contain_text('general')
            expect(a.get_by_label('Nội dung tin nhắn',exact=True)).to_have_count(0)
            a.unroute('**/channels/snapshot',unavailable)
            a.locator('.room-connection-notice').get_by_role('button',name='Thử lại',exact=True).click()
            expect(a.get_by_label('Nội dung tin nhắn',exact=True)).to_have_value('Nháp khi quyền lỗi')
            a.get_by_label('Nội dung tin nhắn',exact=True).fill('')
            passed('HTTP-permission-failure-is-not-live-readonly-context-with-local-retry-and-draft')

            nav(a,'Chat');nav(b,'Chat')
            a.get_by_label('Nội dung tin nhắn',exact=True).fill('Emoji UXR ')
            a.get_by_role('button',name='Chọn emoji',exact=True).click()
            a.get_by_role('dialog',name='Chọn emoji',exact=True).locator('[data-emoji="🎲"]').last.click()
            expect(a.get_by_label('Nội dung tin nhắn',exact=True)).to_have_value('Emoji UXR 🎲')
            a.get_by_role('button',name='Gửi tin',exact=True).click();expect(a.get_by_label('Nội dung tin nhắn',exact=True)).to_have_value('')
            message=b.locator('.u3-message').filter(has_text='Emoji UXR 🎲');expect(message).to_have_count(1,timeout=12000)
            message.get_by_role('button',name='Thêm reaction cho tin của Mai UXR',exact=True).click()
            b.get_by_role('dialog',name='Chọn emoji',exact=True).locator('[data-emoji="👍"]').last.click()
            expect(a.locator('.u3-message').filter(has_text='Emoji UXR 🎲').get_by_role('button',name=re.compile('Reaction 👍: 1'))).to_be_visible(timeout=12000)
            message.get_by_role('button',name=re.compile('Reaction 👍: 1')).click()
            expect(a.locator('.u3-message').filter(has_text='Emoji UXR 🎲').locator('.u3-reactions')).to_have_count(0,timeout=12000)
            a.get_by_label('Nội dung tin nhắn',exact=True).fill('Nháp đổi tab UXR');nav(a,'Role','Role của tôi');nav(a,'Chat');expect(a.get_by_label('Nội dung tin nhắn',exact=True)).to_have_value('Nháp đổi tab UXR')
            a.get_by_label('Nội dung tin nhắn',exact=True).fill('')
            a.set_viewport_size({'width':320,'height':740});send(a,'Tin rất dài UXR '+('Q'*900))
            assert a.evaluate('document.documentElement.scrollWidth<=innerWidth')
            timeline=a.get_by_role('region',name='Lịch sử cuộc trò chuyện',exact=True)
            assert timeline.evaluate('(e)=>e.scrollHeight>e.clientHeight')
            a.wait_for_timeout(350)
            timeline.hover();a.mouse.wheel(0,-10000);a.wait_for_timeout(250)
            at=timeline.evaluate('(e)=>e.scrollTop');send(b,'Tin mới khi đang đọc cũ UXR')
            expect(a.locator('.u3-new-messages')).to_be_visible(timeout=12000)
            assert abs(timeline.evaluate('(e)=>e.scrollTop')-at)<5
            expect(a.get_by_label('Nội dung tin nhắn',exact=True)).to_be_in_viewport()
            shot(a,'chat-320-independent-scroll-new-message')
            a.locator('.u3-new-messages').click();a.set_viewport_size({'width':1440,'height':900})
            passed('emoji-reaction-add-remove-draft-across-tabs-long-unbroken-mobile-text-and-new-message-preserves-scroll')

            nav(h,'Chat');h.locator('.room-sidebar').get_by_role('button',name='Mai UXR',exact=False).click()
            send(h,'Tin riêng UXR bản gốc')
            msg=h.locator('.u3-message').filter(has_text='Tin riêng UXR bản gốc');key=msg.get_attribute('data-item-key');msg=h.locator(f'[data-item-key="{key}"]')
            msg.get_by_role('button',name='Thao tác tin của Quản trò',exact=True).click();msg.get_by_role('menuitem',name='Sửa',exact=True).click()
            msg.get_by_label('Chỉnh tin nhắn',exact=True).fill('Tin riêng UXR đã sửa');msg.get_by_role('button',name='Lưu',exact=True).click();expect(msg).to_contain_text('Tin riêng UXR đã sửa')
            nav(a,'Chat');a.locator('.room-sidebar').get_by_role('button',name='Quản trò',exact=False).click();expect(a.locator('.u3-message').filter(has_text='Tin riêng UXR đã sửa')).to_have_count(1,timeout=12000)
            msg.get_by_role('button',name='Thao tác tin của Quản trò',exact=True).click();msg.get_by_role('menuitem',name='Xóa',exact=True).click();h.get_by_role('dialog',name='Xóa tin nhắn',exact=True).get_by_role('button',name='Xóa tin',exact=True).click();expect(msg).to_have_count(0,timeout=12000)
            passed('host-DM-send-needs-no-reason-edit-and-delete-deliver-to-correct-player')
            nav(h,'Chat');h.locator('.room-sidebar').get_by_role('button',name='Thông báo',exact=False).click();h.get_by_label('Thời điểm gửi',exact=True).select_option('immediate');send(h,'Thông báo UXR bản gốc','Đăng thông báo')
            notice=h.locator('.u3-message').filter(has_text='Thông báo UXR bản gốc');notice_key=notice.get_attribute('data-item-key');notice=h.locator(f'[data-item-key="{notice_key}"]')
            notice.get_by_role('button',name='Thao tác tin của Quản trò',exact=True).click();notice.get_by_role('menuitem',name='Sửa',exact=True).click();notice.get_by_label('Chỉnh tin nhắn',exact=True).fill('Thông báo UXR đã sửa');notice.get_by_role('button',name='Lưu',exact=True).click();expect(notice).to_contain_text('Thông báo UXR đã sửa')
            nav(b,'Chat');b.locator('.room-sidebar').get_by_role('button',name='Thông báo',exact=False).click();expect(b.locator('.u3-message').filter(has_text='Thông báo UXR đã sửa')).to_have_count(1,timeout=12000)
            notice.get_by_role('button',name='Thao tác tin của Quản trò',exact=True).click();notice.get_by_role('menuitem',name='Xóa',exact=True).click();h.get_by_role('dialog',name='Xóa tin nhắn',exact=True).get_by_role('button',name='Xóa tin',exact=True).click();expect(notice).to_have_count(0,timeout=12000)
            expect(b.locator('.u3-message').filter(has_text='Thông báo UXR đã sửa')).to_have_count(0,timeout=12000)
            passed('announcement-immediate-edit-and-delete-stay-in-sync-for-players')


            nav(h,'Chat')
            h.locator('.room-sidebar').get_by_role('button',name='Thông báo',exact=False).click()
            h.get_by_label('Thời điểm gửi',exact=True).select_option('next_phase')
            expect(h.locator('.u3-composer-timing')).to_have_text('Sẽ hiển thị khi bắt đầu Đêm 1.')
            send(h,'Thông báo hẹn Đêm 1 UXR','Hẹn thông báo')
            nav(b,'Chat');b.locator('.room-sidebar').get_by_role('button',name='Thông báo',exact=False).click()
            expect(b.locator('.u3-message').filter(has_text='Thông báo hẹn Đêm 1 UXR')).to_have_count(0)
            h.get_by_role('button',name=re.compile('Lịch hẹn')).click();schedules=h.get_by_role('dialog',name='Lịch thông báo',exact=True)
            schedule=schedules.locator('.announcement-schedules > li').filter(has_text='Thông báo hẹn Đêm 1 UXR');schedule.get_by_role('button',name='Sửa lịch',exact=True).click();schedule.get_by_label('Nội dung hẹn',exact=True).fill('Thông báo hẹn Đêm 1 UXR · đã sửa');schedule.get_by_role('button',name='Lưu lịch',exact=True).click();expect(schedule).to_contain_text('đã sửa');schedules.get_by_role('button',name='Đóng',exact=True).click()
            send(h,'Lịch bị hủy UXR','Hẹn thông báo');h.get_by_role('button',name=re.compile('Lịch hẹn')).click();schedules=h.get_by_role('dialog',name='Lịch thông báo',exact=True)
            canceled=schedules.locator('.announcement-schedules > li').filter(has_text='Lịch bị hủy UXR');canceled.get_by_role('button',name='Hủy lịch',exact=True).click();expect(canceled).to_have_count(0);schedules.get_by_role('button',name='Đóng',exact=True).click()
            advance(h,'Đêm 1')
            expect(b.locator('.u3-message').filter(has_text='Thông báo hẹn Đêm 1 UXR')).to_have_count(1,timeout=12000)
            expect(b.locator('.u3-message').filter(has_text='Lịch bị hủy UXR')).to_have_count(0)
            passed('announcement-composer-says-next-night-edit-and-cancel-schedule-private-until-phase-publishes-once')

            # Wolves use their real private channel; the other player cannot see it.
            for page in (a,b,c):nav(page,'Role','Role của tôi')
            wolves=[page for page in (a,b,c) if 'Sói' in page.locator('.player-role-card h3').inner_text()]
            villager=next(page for page in (a,b,c) if page not in wolves)
            for page in (a,b,c):nav(page,'Chat')
            for page in wolves:page.locator('.room-sidebar').get_by_role('button',name=re.compile('Sói')).first.click()
            send(wolves[0],'Tin đội Sói UXR')
            expect(wolves[1].locator('.u3-message').filter(has_text='Tin đội Sói UXR')).to_have_count(1,timeout=12000)
            assert villager.locator('.room-sidebar').get_by_role('button',name=re.compile('Sói')).count()==0
            passed('team-chat-delivers-between-two-wolves-and-is-absent-for-other-faction')
            changed=wolves[1]
            changed_name=next({'a':'Mai UXR','b':'Nam UXR','c':'An UXR'}[key] for key in ('a','b','c') if actors[key][1] is changed)
            d=player_drawer(h,changed_name);d.get_by_role('button',name='Role và phe',exact=True).click();d.get_by_label('Đội chat hiện tại',exact=True).fill('Điều tra')
            d.get_by_role('button',name='Đổi đội chat',exact=True).click();h.get_by_role('dialog',name='Đổi đội chat',exact=True).get_by_role('button',name='Xác nhận đổi đội chat',exact=True).click()
            d.get_by_role('button',name='Đóng người chơi',exact=True).click()
            expect(changed.locator('.room-sidebar').get_by_role('button',name=re.compile('Điều tra'))).to_be_visible(timeout=12000)
            old=changed.locator('.room-sidebar').get_by_role('button',name=re.compile('Sói')).first;expect(old).to_contain_text('Đọc');old.click()
            expect(changed.locator('.u3-message').filter(has_text='Tin đội Sói UXR')).to_have_count(1)
            send(wolves[0],'Tin Sói mới sau khi đổi đội UXR')
            expect(wolves[0].locator('.u3-message').filter(has_text='Tin Sói mới sau khi đổi đội UXR')).to_have_count(1)
            changed.wait_for_timeout(1300)
            assert changed.locator('.u3-message').filter(has_text='Tin Sói mới sau khi đổi đội UXR').count()==0
            nav(h,'Chat');h.locator('.room-sidebar').get_by_role('button',name=re.compile('Điều tra')).first.click();send(h,'Tin riêng đội Điều tra UXR')
            changed.locator('.room-sidebar').get_by_role('button',name=re.compile('Điều tra')).first.click();expect(changed.locator('.u3-message').filter(has_text='Tin riêng đội Điều tra UXR')).to_have_count(1,timeout=12000)
            assert wolves[0].locator('.room-sidebar').get_by_role('button',name=re.compile('Điều tra')).count()==0
            passed('changing-team-keeps-old-authorized-history-readonly-without-new-deliveries-and-new-team-is-private')


            d=player_drawer(h,'An UXR')
            d.get_by_role('button',name='Giết',exact=True).click()
            h.get_by_role('dialog',name='Đánh dấu chết',exact=True).get_by_role('button',name='Đánh dấu chết',exact=True).click()
            expect(d.get_by_role('button',name='Giết',exact=True)).to_be_disabled()
            d.get_by_role('button',name='Công bố',exact=True).click()
            for action,title in [('Giữ kín','Giữ kín trạng thái'),('Bỏ qua thông báo','Bỏ qua thông báo trạng thái')]:
                d.get_by_label('Lý do xử lý thông báo',exact=False).fill('Luật role che thông báo UXR');d.get_by_role('button',name=action,exact=True).click();h.get_by_role('dialog',name=title,exact=True).get_by_role('button',name=action,exact=True).click();expect(d.get_by_role('button',name=action,exact=True)).to_be_disabled();expect(d.get_by_role('button',name='Công bố cho toàn phòng',exact=True)).to_be_enabled()
            passed('hold-and-skip-publication-do-not-publish-status-and-can-be-replaced-by-explicit-schedule')
            d.get_by_label('Nội dung đăng kèm (tùy chọn)',exact=True).fill('An UXR chết lúc sáng UXR')
            d.get_by_label('Thời điểm công bố',exact=True).select_option('next_phase')
            d.get_by_role('button',name='Hẹn thông báo',exact=True).click()
            confirmation=h.get_by_role('dialog',name='Hẹn thông báo khi chuyển pha',exact=True)
            expect(confirmation).to_contain_text('Sẽ hiển thị khi bắt đầu Ngày 1')
            assert 'người chơi sẽ thấy ngay' not in confirmation.inner_text()
            shot(h,'scheduled-death-correct-preview')
            confirmation.get_by_role('button',name='Hẹn thông báo',exact=True).click()
            expect(d.locator('.scheduled-inline')).to_contain_text('Ngày 1')
            d.get_by_role('button',name='Đóng người chơi',exact=True).click()
            nav(b,'Chat');b.locator('.room-sidebar').get_by_role('button',name='Thông báo',exact=False).click()
            expect(b.locator('.u3-message').filter(has_text='An UXR chết lúc sáng UXR')).to_have_count(0)
            advance(h,'Ngày 1')
            expect(b.locator('.u3-message').filter(has_text='An UXR chết lúc sáng UXR')).to_have_count(1,timeout=12000)
            passed('night-death-preview-names-next-day-and-stays-private-until-one-morning-publication')

            nav(h,'Chat');h.locator('.room-sidebar').get_by_role('button',name='Vote',exact=False).click()
            h.get_by_role('button',name='Mở vòng vote…',exact=True).click()
            d=h.get_by_role('dialog',name='Mở vòng vote',exact=True)
            d.get_by_label('Chế độ phiếu',exact=True).select_option('public')
            d.get_by_label('Tự đóng sau',exact=True).select_option('0')
            assert h.locator('dialog[open]').count()==1
            d.get_by_role('button',name='Mở vòng vote',exact=True).click()
            expect(d).not_to_be_visible()
            for page in (a,b):
                nav(page,'Chat');page.locator('.room-sidebar').get_by_role('button',name='Vote',exact=False).click()
                choose_named(page.get_by_label('Chọn người hoặc bỏ qua',exact=True),'Mai UXR')
                page.get_by_role('button',name='Chốt phiếu',exact=True).click()
                expect(page.locator('.v4-my-ballot')).to_contain_text('chọn')
            expect(b.locator('.u3-message').filter(has_text='Mai UXR')).not_to_have_count(0)
            a.get_by_label('Chọn người hoặc bỏ qua',exact=True).select_option('skip')
            a.get_by_role('button',name='Chốt phiếu',exact=True).click()
            expect(a.locator('.v4-my-ballot')).to_contain_text('bỏ qua')
            a.get_by_role('button',name='Rút phiếu',exact=True).click()
            expect(a.locator('.v4-my-ballot')).to_contain_text('đã rút')
            h.get_by_role('button',name='Đóng vòng vote',exact=True).click()
            h.get_by_role('dialog',name='Đóng vòng vote',exact=True).get_by_role('button',name='Đóng vòng vote',exact=True).click()
            h.get_by_role('button',name='Tổng hợp / Quyết định…',exact=True).click()
            d=h.get_by_role('dialog',name=re.compile('Tổng hợp phiếu'))
            d.get_by_label('Kết quả',exact=True).fill('Không treo cổ ai')
            d.get_by_label('Lý do',exact=True).fill('Có role được bỏ qua')
            d.get_by_role('button',name='Lưu quyết định',exact=True).click()
            expect(d).to_contain_text('Quyết định đã lưu')
            d.get_by_role('button',name='Công bố vào Thông báo',exact=True).click()
            expect(d).to_contain_text('Đã công bố')
            d.get_by_role('button',name='Đóng tổng hợp phiếu',exact=True).click()
            h.get_by_role('button',name='Mở vòng vote…',exact=True).click()
            d=h.get_by_role('dialog',name='Mở vòng vote',exact=True)
            d.get_by_label('Chế độ phiếu',exact=True).select_option('secret')
            d.get_by_label('Tự đóng sau',exact=True).select_option('10')
            d.get_by_role('button',name='Mở vòng vote',exact=True).click()
            expect(d).not_to_be_visible()
            expect(a.locator('.v4-vote-state')).to_contain_text('Bí mật',timeout=12000)
            choose_named(a.get_by_label('Chọn người hoặc bỏ qua',exact=True),'Nam UXR')
            a.get_by_role('button',name='Chốt phiếu',exact=True).click()
            expect(a.locator('.v4-my-ballot')).to_contain_text('Nam UXR')
            expect(b.locator('.v4-vote-state')).to_contain_text('Bí mật',timeout=12000)
            assert b.locator('.u3-message').filter(has_text='Mai UXR').count()==0
            expect(h.locator('.v4-vote-state')).to_contain_text('Đã đóng',timeout=14000)
            passed('vote-single-opening-confirm-public-change-skip-withdraw-secret-privacy-and-countdown-no-auto-kill')

            nav(c,'Chat');expect(c.get_by_label('Nội dung tin nhắn',exact=True)).to_have_count(0)
            revival=player_drawer(h,'An UXR');revival.get_by_role('button',name='Hồi sinh',exact=True).click();h.get_by_role('dialog',name='Đánh dấu hồi sinh',exact=True).get_by_role('button',name='Đánh dấu hồi sinh',exact=True).click();expect(revival.get_by_role('button',name='Hồi sinh',exact=True)).to_be_disabled();revival.get_by_role('button',name='Công bố',exact=True).click();revival.get_by_role('button',name='Công bố cho toàn phòng',exact=True).click();h.get_by_role('dialog',name='Công bố hồi sinh',exact=True).get_by_role('button',name='Công bố cho toàn phòng',exact=True).click();revival.get_by_role('button',name='Đóng người chơi',exact=True).click();expect(c.get_by_label('Nội dung tin nhắn',exact=True)).to_be_visible(timeout=12000)
            passed('death-locks-common-chat-revival-and-explicit-publication-restore-player-rights')
            d=player_drawer(h,'Nam UXR')
            d.get_by_role('button',name='Ghi chú' ,exact=True).click()
            d.get_by_label('Ghi chú quản trò',exact=True).fill('Ghi chú UXR ban đầu')
            d.get_by_role('button',name='Lưu ghi chú',exact=True).click()
            expect(d.locator('.player-notes ol')).to_contain_text('Ghi chú UXR ban đầu')
            d.locator('.player-notes ol').get_by_role('button',name='Sửa',exact=True).click()
            d.get_by_label('Sửa ghi chú',exact=True).fill('Ghi chú UXR đã sửa')
            d.locator('.inline-edit-form').get_by_role('button',name='Lưu',exact=True).click()
            expect(d.locator('.player-notes ol')).to_contain_text('Ghi chú UXR đã sửa')
            d.locator('.player-notes ol').get_by_role('button',name='Xóa',exact=True).click()
            h.get_by_role('dialog',name='Xóa ghi chú',exact=True).get_by_role('button',name='Xóa ghi chú',exact=True).click()
            expect(d.locator('.player-notes ol')).not_to_be_visible()
            d.get_by_role('button',name='Đóng người chơi',exact=True).click()
            nav(a,'Role','Role của tôi');a.get_by_role('button',name='Yêu cầu dùng role…',exact=True).click()
            req=a.get_by_role('dialog',name='Yêu cầu dùng role',exact=True);req.get_by_label('Nội dung gửi quản trò',exact=True).fill('Yêu cầu thứ ba ngoài trang nhật ký đầu tiên UXR');req.get_by_role('button',name='Gửi yêu cầu',exact=True).click();expect(req).not_to_be_visible()
            nav(h,'Quản lý','Yêu cầu role');h.locator('[data-request-id]').filter(has_text='Yêu cầu thứ ba ngoài trang').get_by_role('button',name='Xử lý yêu cầu',exact=True).click()
            review=h.get_by_role('dialog',name='Xử lý yêu cầu',exact=True);review.get_by_label('Trạng thái',exact=True).select_option('rejected');review.get_by_label('Phản hồi cho người gửi',exact=True).fill('Từ chối yêu cầu thứ ba đúng người gửi UXR');review.get_by_role('button',name='Lưu phản hồi',exact=True).click();expect(review).not_to_be_visible()
            expect(a.locator('.u3-request').filter(has_text='Yêu cầu thứ ba ngoài trang')).to_contain_text('Từ chối yêu cầu thứ ba đúng người gửi UXR',timeout=12000)
            finish(h,'Hoàn tất ván draft UXR')
            for page in (a,b):expect(page.locator('.room-phase')).to_contain_text('kết thúc',ignore_case=True,timeout=14000)
            passed('notes-edit-delete-use-app-confirmation-and-final-result-form-finishes-game-once')

            # The postgame link selects the exact request instead of the full log.
            nav(a,'Chat')
            a.locator('.room-sidebar').get_by_role('button',name='Mai UXR',exact=False).click()
            deleted_dm=a.locator(f'[data-item-key="{key}"]');expect(deleted_dm).to_contain_text('Tin nhắn đã xóa')
            deleted_dm.locator('.u3-history summary').click();expect(deleted_dm).to_contain_text('Tin riêng UXR bản gốc');expect(deleted_dm).to_contain_text('Tin riêng UXR đã sửa')
            request_card=a.locator('.u3-request').filter(has_text='Tôi muốn tác động Nam UXR')
            request_card.get_by_role('link',name='Lịch sử yêu cầu sau trận',exact=True).click()
            expect(a.locator('.transcript-request-scope')).to_be_visible()
            expect(a.locator('.transcript-item')).to_have_count(2)
            assert not a.locator('.transcript-item').filter(has_text='Tạo phòng').count()
            assert not a.locator('.transcript-item').filter(has_text='Yêu cầu thứ hai').count()
            export=a.get_by_role('link',name='Tải JSON',exact=True)
            assert 'request_id=' in export.get_attribute('href')
            with a.expect_download() as download:export.click()
            data=json.loads(Path(download.value.path()).read_text())
            assert len(data['events'])==2
            a.get_by_role('button',name='Quay lại',exact=True).click()
            expect(request_card).to_be_visible()
            passed('request-history-link-filters-source-and-review-export-matches-and-back-returns-to-DM')
            late=a.locator('.u3-request').filter(has_text='Yêu cầu thứ ba ngoài trang');late.get_by_role('link',name='Lịch sử yêu cầu sau trận',exact=True).click()
            expect(a.locator('.transcript-item')).to_have_count(2)
            source=a.locator('.transcript-item').filter(has_text='Gửi yêu cầu role')
            sequence=int(re.search(r'#(\d+)',source.locator('header').inner_text()).group(1));assert sequence>50,sequence
            expect(a.locator('.transcript-item').filter(has_text='Phản hồi yêu cầu role')).to_contain_text('Từ chối yêu cầu thứ ba')
            with a.expect_download() as download:a.get_by_role('link',name='Tải CSV',exact=True).click()
            import csv
            rows=list(csv.DictReader(Path(download.value.path()).open()))
            assert len(rows)==2
            a.get_by_role('button',name='Quay lại',exact=True).click();expect(late).to_be_in_viewport()
            passed('request-after-first-50-journal-events-is-reachable-with-exact-rejected-chain-CSV-and-back-position')

            nav(h,'Quản lý','Nhật ký')
            expect(h.locator('.transcript-item').filter(has_text='Tạo role')).not_to_have_count(0)
            assert h.locator('.transcript-item h3').filter(has_text='role.updated').count()==0
            if h.get_by_role('button',name='Tải thêm sự kiện',exact=True).count():h.get_by_role('button',name='Tải thêm sự kiện',exact=True).click()
            expect(h.locator('.transcript-action-group')).not_to_have_count(0)
            passed('transcript-human-labels-and-expandable-related-groups-preserve-original-events')
            assert not errors,errors
        except Exception:
            failure=traceback.format_exc()
            for key,(_,page) in actors.items():
                if not page.is_closed():
                    shot(page,f'failure-{key}')
            print(failure,flush=True)
        finally:
            save()
            for context,_ in actors.values():context.close()
            browser.close()
    result=json.loads((out/'results.json').read_text());result['result']='fail' if failure else 'pass'
    (out/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'result':result['result'],'checks':len(checks),'page_errors':errors}),flush=True)
    if failure:raise SystemExit(1)


if __name__=='__main__':main()
