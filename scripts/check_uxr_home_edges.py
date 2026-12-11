"""Home permissions/errors through real UI; HTTP faults are explicitly injected."""
import argparse
import json
from pathlib import Path
import re
import traceback
from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[1]
WEB='http://127.0.0.1:4177'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--mode',choices=['postgres','redis'],required=True);args=parser.parse_args()
    out=ROOT/'.local/ux-evidence/latest'/args.mode/'home';(out/'screenshots').mkdir(parents=True,exist_ok=True)
    checks=[];errors=[];failure=None
    def passed(case):
        checks.append({'case':case,'result':'pass'});print('PASS '+case,flush=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=['--no-sandbox','--disable-dev-shm-usage']);contexts=[]
        def new(name):
            context=browser.new_context(viewport={'width':390,'height':844});contexts.append(context)
            page=context.new_page();page.set_default_timeout(15000);page.on('pageerror',lambda e:errors.append(str(e)));page.goto(WEB)
            expect(page.get_by_label('Tên hiển thị',exact=True)).to_be_visible();page.get_by_label('Tên hiển thị',exact=True).fill(name)
            return page
        def settings(host,opened):
            host.get_by_role('button',name='Quản lý',exact=True).click();host.locator('.room-sidebar').get_by_role('button',name='Thông tin phòng',exact=True).click()
            host.get_by_role('button',name='Cài đặt phòng',exact=True).click();d=host.get_by_role('dialog',name='Cài đặt phòng',exact=True)
            d.get_by_label('Tiếp tục nhận người chơi',exact=True).set_checked(opened);d.get_by_role('button',name='Lưu cài đặt',exact=True).click();expect(d).not_to_be_visible()
        def home(page):
            page.locator('.room-name-menu').click();page.get_by_role('button',name='Về trang vào làng',exact=True).click();expect(page.locator('.home-ui')).to_be_visible()
        try:
            h=new('Chủ biên home UXR');h.get_by_role('button',name='Tạo phòng',exact=True).click();d=h.get_by_role('dialog',name='Tạo phòng',exact=True)
            d.get_by_label('Tên hiển thị',exact=True).fill('W'*21);expect(d.get_by_label('Tên hiển thị',exact=True)).to_have_value('W'*20);d.get_by_label('Tên hiển thị',exact=True).fill('Chủ biên home UXR');d.get_by_label('Tên phòng',exact=True).fill('🌙'*21);expect(d.get_by_label('Tên phòng',exact=True)).to_have_value('🌙'*20);expect(d.locator('.character-count')).to_have_text('20/20')
            d.get_by_label('Tên phòng',exact=True).fill('Biên home UXR');d.get_by_label('Số ghế người chơi',exact=True).fill('2')
            pending=[];posts=[]
            def hold(route):pending.append(route);posts.append(route.request.method)
            h.route(re.compile(r'.*/api/rooms$'),hold);d.get_by_role('button',name='Tạo phòng',exact=True).click();expect(d.get_by_role('button',name='Đang gửi…',exact=True)).to_be_disabled()
            h.keyboard.press('Enter');h.keyboard.press('Enter')
            for _ in range(100):
                if pending:break
                h.wait_for_timeout(100)
            assert len(pending)==1,len(pending)
            held=pending.pop();response=held.fetch();assert response.status==201;held.fulfill(response=response)
            # Deliver the one committed result after the duplicate Enter attempts.
            # Fetch is on the real intercepted browser request, never a fixture.
            h.unroute(re.compile(r'.*/api/rooms$'),hold);expect(h.locator('.room-topbar')).to_be_visible();assert posts==['POST'];h.set_viewport_size({'width':1440,'height':900})
            h.get_by_role('button',name='Quản lý',exact=True).click();h.locator('.room-sidebar').get_by_role('button',name='Thông tin phòng',exact=True).click();code=h.locator('.invite-line strong').inner_text()
            passed('display-name-20-room-name-20-and-disabled-submit-enter-does-not-repeat-create')
            users=[]
            for name in ('Mai biên home','Nam biên home'):
                page=new(name);users.append(page);page.get_by_label('Mã phòng',exact=True).fill(code)
                page.get_by_role('button',name='Vào phòng',exact=True).click();expect(page.get_by_role('checkbox')).to_be_focused();expect(page.locator('[aria-invalid=true]')).to_have_count(1)
                page.get_by_role('checkbox').check();page.get_by_role('button',name='Vào phòng',exact=True).click();expect(page.locator('.room-topbar')).to_be_visible()
            outsider=new('Người ngoài biên home');guest_posts=[];outsider.on('request',lambda r:guest_posts.append(r.url) if r.method=='POST' and r.url.endswith('/auth/guest') else None)
            outsider.get_by_label('Mã phòng',exact=True).fill(code);outsider.get_by_role('checkbox').check();outsider.get_by_role('button',name='Vào phòng',exact=True).click();expect(outsider.locator('[data-server-error]')).to_contain_text('đủ người')
            expect(outsider.get_by_label('Mã phòng',exact=True)).to_have_value(code);expect(outsider.get_by_role('checkbox')).to_be_checked()
            h.set_viewport_size({'width':1440,'height':900});settings(h,False)
            outsider.get_by_role('button',name='Vào phòng',exact=True).click();expect(outsider.locator('[data-server-error]')).to_contain_text('đăng ký')
            assert len(guest_posts)==1;passed('consent-focused-before-write-full-and-closed-room-keep-created-identity-code-and-consent')
            # Eight and sixteen character invite codes reach the real API. They
            # are invalid codes, not fabricated successful legacy-code fixtures.
            for value in ('ABCDEFGH','ABCDEFGHIJKLMNOP'):
                outsider.get_by_label('Mã phòng',exact=True).fill(value);outsider.get_by_role('button',name='Vào phòng',exact=True).click();expect(outsider.locator('[data-server-error]')).to_contain_text('Mã phòng không đúng')
            assert len(guest_posts)==1;passed('invite-length-eight-and-sixteen-remains-compatible-and-retries-do-not-create-guests')
            for status,message in ((403,'Bạn không có quyền vào phòng này.'),(429,'Bạn thử quá nhiều lần. Hãy chờ rồi thử lại.')):
                def rejected(route):route.fulfill(status=status,json={'detail':message})
                outsider.route('**/api/rooms/join',rejected);outsider.get_by_role('button',name='Vào phòng',exact=True).click();expect(outsider.locator('[data-server-error]')).to_have_text(message)
                expect(outsider.get_by_label('Mã phòng',exact=True)).to_have_value('ABCDEFGHIJKLMNOP');expect(outsider.get_by_role('checkbox')).to_be_checked();outsider.unroute('**/api/rooms/join',rejected)
            passed('actual-join-HTTP-403-and-429-faults-retain-form-with-no-invented-retry-countdown')
            # Reading-room failures must not be presented as an empty account.
            home(h);held_reads=[]
            def wait_list(route):held_reads.append(route)
            h.route('**/api/rooms/mine',wait_list);h.reload();expect(h.get_by_role('heading',name='Đang tải phòng của bạn…',exact=True)).to_be_visible();assert h.get_by_role('button',name='Tạo phòng',exact=True).count()==0
            for _ in range(100):
                if held_reads:break
                h.wait_for_timeout(100)
            assert len(held_reads)==1,len(held_reads)
            for route in held_reads:route.fulfill(status=503,json={'detail':'Danh sách phòng tạm chưa tải được.'})
            expect(h.get_by_role('heading',name='Chưa tải được phòng',exact=True)).to_be_visible();assert h.locator('form').count()==0
            h.unroute('**/api/rooms/mine',wait_list);h.get_by_role('button',name='Thử lại',exact=True).click();expect(h.get_by_role('button',name='Tiếp tục',exact=True)).to_be_visible();assert h.locator('.current-room').count()==1
            passed('slow-room-list-hides-create-until-verified-and-503-retry-restores-same-active-room')
            # Clearing the actual cookie models expiry; it does not seed or call
            # application business state. Server returns its own real 401.
            h.context.clear_cookies();h.reload();expect(h.get_by_role('heading',name='Phiên trước đã hết hạn',exact=True)).to_be_visible();expect(h.locator('.entry')).to_contain_text('không lấy lại ghế hoặc lịch sử')
            assert h.get_by_role('button',name='Tiếp tục',exact=True).count()==0;expect(h.get_by_label('Tên hiển thị',exact=True)).to_have_value('')
            passed('real-missing-cookie-401-is-distinct-from-network-error-and-does-not-show-old-room-or-recovery')
            # A reduced visual viewport represents space taken by a keyboard;
            # physical keyboard/device testing remains G.2.
            h.set_viewport_size({'width':390,'height':420});h.get_by_role('button',name='Tạo phòng',exact=True).click();d=h.get_by_role('dialog',name='Tạo phòng',exact=True);d.get_by_label('Tên phòng',exact=True).fill('Nháp vùng nhìn ngắn')
            expect(d.get_by_role('button',name='Tạo phòng',exact=True)).to_be_in_viewport();h.keyboard.press('Escape');expect(h.get_by_role('button',name='Tạo phòng',exact=True)).to_be_focused()
            passed('short-visual-viewport-create-footer-visible-and-escape-restores-trigger-focus')
            assert not errors,errors
        except Exception:
            failure=traceback.format_exc()
            if 'h' in locals():h.screenshot(path=str(out/'screenshots/edges-failure.png'))
        finally:
            for context in contexts:context.close()
            browser.close()
    (out/'edges.json').write_text(json.dumps({'result':'fail' if failure else 'pass','mode':args.mode,'checks':checks,'page_errors':errors,'failure':failure,'business_setup':'UI only; actual HTTP 403/429/503 faults and browser cookie removal are explicit; no API/SQL fixture writes','viewport_only':True},ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'result':'fail' if failure else 'pass','checks':len(checks)}),flush=True)
    if failure:print(failure,flush=True);raise SystemExit(1)


if __name__=='__main__':main()
