"""Home failure/recovery behavior via UI; intercept only requests the UI sends."""
import json
import argparse
from pathlib import Path
import re
import traceback
from playwright.sync_api import sync_playwright, expect, Error as PlaywrightError
ROOT=Path(__file__).resolve().parents[1];WEB='http://127.0.0.1:4177'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--mode',choices=['postgres','redis'],default='postgres');args=parser.parse_args()
    out=ROOT/'.local/ux-evidence/latest'/args.mode/'home';(out/'screenshots').mkdir(parents=True,exist_ok=True)
    checks=[];errors=[];requests=[];failure=None
    def passed(case):checks.append({'case':case,'result':'pass'});print('PASS '+case,flush=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
        context=browser.new_context(viewport={'width':390,'height':844});page=context.new_page();page.set_default_timeout(15000)
        page.on('pageerror',lambda e:errors.append(str(e)))
        context.on('request',lambda r:requests.append({'method':r.method,'url':r.url.split('?')[0]}) if '/api/' in r.url else None)
        try:
            def outage(route):route.abort('failed')
            page.route('**/api/auth/me',outage);page.goto(WEB)
            expect(page.get_by_role('heading',name='Chưa tải được phòng',exact=True)).to_be_visible();assert page.locator('form').count()==0
            assert 'Failed to fetch' not in page.locator('body').inner_text()
            page.unroute('**/api/auth/me',outage);page.get_by_role('button',name='Thử lại',exact=True).click();expect(page.get_by_label('Tên hiển thị',exact=True)).to_be_visible()
            passed('failed-auth-restore-is-not-empty-or-expired-and-local-retry-recovers-with-no-guest-write')
            page.get_by_role('button',name='Vào phòng',exact=True).click();expect(page.get_by_label('Tên hiển thị',exact=True)).to_be_focused()
            page.get_by_role('button',name='Tạo phòng',exact=True).click();d=page.get_by_role('dialog',name='Tạo phòng',exact=True)
            d.get_by_label('Tên hiển thị',exact=True).fill('Chủ lỗi ACK UXR');d.get_by_label('Tên phòng',exact=True).fill('   ');d.get_by_role('button',name='Tạo phòng',exact=True).click();expect(d.get_by_label('Tên phòng',exact=True)).to_be_focused()
            d.get_by_label('Tên phòng',exact=True).fill('Phòng <b>ACK & bạn</b>');d.get_by_label('Số ghế người chơi',exact=True).fill('31');d.get_by_role('button',name='Tạo phòng',exact=True).click();expect(d.get_by_label('Số ghế người chơi',exact=True)).to_be_focused()
            d.get_by_label('Số ghế người chơi',exact=True).fill('2');page.keyboard.press('Escape');page.get_by_role('button',name='Tạo phòng',exact=True).click();d=page.get_by_role('dialog',name='Tạo phòng',exact=True)
            expect(d.get_by_label('Tên phòng',exact=True)).to_have_value('Phòng <b>ACK & bạn</b>');expect(d.get_by_label('Số ghế người chơi',exact=True)).to_have_value('2')
            for _ in range(14):page.keyboard.press('Tab');assert page.evaluate("document.querySelector('dialog[open]').contains(document.activeElement)")
            passed('create-inline-errors-whitespace-seats-31-dialog-drafts-tab-and-escape-mobile')
            def lost_ack(route):
                response=route.fetch();assert response.status==201;route.abort('failed')
            page.route(re.compile(r'.*/api/rooms$'),lost_ack)
            d.get_by_role('button',name='Tạo phòng',exact=True).click();expect(page.locator('.room-topbar')).to_be_visible()
            expect(page.locator('.room-label')).to_have_text('Phòng <b>ACK & bạn</b>');assert page.locator('.room-label b').count()==0
            assert len([r for r in requests if r['method']=='POST' and r['url']==WEB+'/api/rooms'])==1
            page.unroute(re.compile(r'.*/api/rooms$'),lost_ack)
            page.locator('.room-name-menu').click();expect(page.locator('#room-drawer-title')).to_have_text('Phòng <b>ACK & bạn</b>');page.get_by_role('button',name='Về trang vào làng',exact=True).click();expect(page.get_by_role('button',name='Tiếp tục',exact=True)).to_be_visible()
            page.get_by_role('button',name='Xem mã phòng',exact=True).click();d=page.get_by_role('dialog',name='Mã phòng',exact=True);value=d.get_by_label('Mã phòng',exact=True).input_value();assert len(value)==12
            d.get_by_role('button',name='Sao chép mã phòng',exact=True).click();expect(d.locator('.copy-feedback')).not_to_be_empty();page.keyboard.press('Escape')
            passed('lost-create-ACK-reconciles-GET-and-opens-one-real-room-name-escaped-copy-or-manual-fallback')
            page.set_viewport_size({'width':1440,'height':900});page.get_by_role('button',name='Tiếp tục',exact=True).click();page.get_by_role('button',name='Quản lý',exact=True).click();page.locator('.room-sidebar').get_by_role('button',name='Thông tin phòng',exact=True).click();page.get_by_role('button',name='Cài đặt phòng',exact=True).click();settings=page.get_by_role('dialog',name='Cài đặt phòng',exact=True)
            long_name='Phòng '+('Đ'*(120-len('Phòng ')));settings.get_by_label('Tên phòng',exact=True).fill(long_name);expect(settings.locator('.settings-name-heading')).to_contain_text('120/120');settings.get_by_role('button',name='Lưu cài đặt',exact=True).click();expect(settings).not_to_be_visible();expect(page.locator('.room-label')).to_have_text(long_name)
            for width,height in [(1440,900),(1024,768),(390,844),(320,740)]:
                page.set_viewport_size({'width':width,'height':height});expect(page.locator('.room-label')).to_be_visible();assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.locator('.room-name-menu').click();expect(page.locator('#room-drawer-title')).to_have_text(long_name);assert page.get_by_role('dialog').evaluate('(e)=>e.scrollWidth<=e.clientWidth');page.keyboard.press('Escape')
            page.locator('.room-name-menu').click();page.get_by_role('button',name='Về trang vào làng',exact=True).click()
            for width,height in [(1440,900),(1024,768),(390,844),(320,740)]:
                page.set_viewport_size({'width':width,'height':height});expect(page.get_by_role('button',name='Tiếp tục',exact=True)).to_be_in_viewport();assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.screenshot(path=str(out/f'screenshots/long-room-name-{width}.png'))
            passed('real-120-character-room-name-header-menu-settings-and-home-resume-four-viewports')
            # A short visual viewport makes the real long-name card scrollable.
            # Entering the room and Back must restore that exact reading position.
            page.set_viewport_size({'width':320,'height':400});page.get_by_role('button',name='Tiếp tục',exact=True).scroll_into_view_if_needed();page.wait_for_timeout(150)
            position=page.locator('.home-ui main').evaluate('(e)=>e.scrollTop');assert position>20,position
            page.get_by_role('button',name='Tiếp tục',exact=True).click();expect(page.locator('.room-topbar')).to_be_visible();page.go_back();expect(page.locator('.home-ui')).to_be_visible();expect(page.locator('.home-ui main')).to_have_js_property('scrollTop',position)
            page.set_viewport_size({'width':390,'height':844})
            passed('home-room-back-restores-real-scroll-position-in-short-mobile-viewport')

            # Keep one tab unaware while another tab creates a room in the same
            # genuine browser session; the server must decide the conflict.
            second=browser.new_context(viewport={'width':1440,'height':900});second.on('page',lambda item:item.on('pageerror',lambda error:errors.append(str(error))));stale=second.new_page();stale.goto(WEB);expect(stale.get_by_label('Tên hiển thị',exact=True)).to_be_visible();stale.get_by_label('Tên hiển thị',exact=True).fill('Khách hai tab UXR');stale.get_by_label('Mã phòng',exact=True).fill('NOTFOUND12');stale.get_by_role('checkbox').check();stale.get_by_role('button',name='Vào phòng',exact=True).click();expect(stale.locator('[data-server-error]')).not_to_be_empty()
            stale.get_by_role('button',name='Tạo phòng',exact=True).click();sd=stale.get_by_role('dialog',name='Tạo phòng',exact=True);sd.get_by_label('Tên phòng',exact=True).fill('Ý định cũ ở tab một')
            another=second.new_page();another.goto(WEB);another.get_by_role('button',name='Tạo phòng',exact=True).click();ad=another.get_by_role('dialog',name='Tạo phòng',exact=True);ad.get_by_label('Tên phòng',exact=True).fill('Phòng đã tạo ở tab hai');ad.get_by_role('button',name='Tạo phòng',exact=True).click();expect(another.locator('.room-topbar')).to_be_visible()
            sd.get_by_role('button',name='Tạo phòng',exact=True).click();expect(stale.locator('.room-topbar')).to_be_visible();expect(stale.locator('.room-label')).to_have_text('Phòng đã tạo ở tab hai')
            stale.locator('.room-name-menu').click();stale.get_by_role('button',name='Về trang vào làng',exact=True).click();expect(stale.locator('.current-room')).to_have_count(1);assert stale.locator('form').count()==0
            second.close();passed('two-real-tabs-with-stale-create-form-recover-one-existing-room-after-server-conflict')
            waiting=browser.new_context(viewport={'width':390,'height':844});waiting.on('page',lambda item:item.on('pageerror',lambda error:errors.append(str(error))));wp=waiting.new_page();wp.goto(WEB);wp.get_by_role('button',name='Tạo phòng',exact=True).click();wd=wp.get_by_role('dialog',name='Tạo phòng',exact=True);wd.get_by_label('Tên hiển thị',exact=True).fill('Chủ chờ phản hồi UXR');wd.get_by_label('Tên phòng',exact=True).fill('Nháp không mất khi hết thời gian')
            pending=[]
            def stall(route):pending.append(route)
            wp.route(re.compile(r'.*/api/rooms$'),stall);wd.get_by_role('button',name='Tạo phòng',exact=True).click();expect(wd.locator('[data-server-error]')).to_contain_text('Chưa nhận được xác nhận trong 15 giây',timeout=20000);expect(wd.get_by_role('button',name='Tạo phòng',exact=True)).to_be_enabled();expect(wd.get_by_label('Tên phòng',exact=True)).to_have_value('Nháp không mất khi hết thời gian')
            for held in pending:
                try:held.abort()
                except PlaywrightError:pass
            wp.unroute(re.compile(r'.*/api/rooms$'),stall);wd.get_by_role('button',name='Tạo phòng',exact=True).click();expect(wp.locator('.room-topbar')).to_be_visible();expect(wp.locator('.room-label')).to_have_text('Nháp không mất khi hết thời gian');waiting.close()
            passed('stalled-create-times-out-with-ambiguous-write-message-keeps-draft-and-manual-retry-works')
            assert not errors,errors
        except Exception:
            failure=traceback.format_exc();print(failure,flush=True);page.screenshot(path=str(out/'screenshots/failure.png'))
        finally:context.close();browser.close()
    (out/'results.json').write_text(json.dumps({'result':'fail' if failure else 'pass','mode':args.mode,'checks':checks,'page_errors':errors,'failure':failure,'business_setup':'UI only; lost response and failed auth-read injected on actual UI requests'},ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'result':'fail' if failure else 'pass','checks':len(checks)}),flush=True)
    if failure:raise SystemExit(1)


if __name__=='__main__':main()
