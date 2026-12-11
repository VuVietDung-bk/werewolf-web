"""Responsive host dialogs, keyboard and 200% equivalent reflow via real UI."""
import argparse
import json
from pathlib import Path
import traceback
from playwright.sync_api import sync_playwright, expect
ROOT=Path(__file__).resolve().parents[1];WEB='http://127.0.0.1:4177'
SIZES=[(1440,900),(1024,768),(390,844),(320,740)]


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--mode',choices=['postgres','redis'],default='postgres');args=parser.parse_args()
    out=ROOT/'.local/ux-evidence/latest'/args.mode;(out/'screenshots').mkdir(parents=True,exist_ok=True)
    checks=[];errors=[];failure=None
    def passed(case):checks.append({'case':case,'result':'pass'});print('PASS '+case,flush=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
        contexts=[]
        def new():
            context=browser.new_context(viewport={'width':1440,'height':900});contexts.append(context);page=context.new_page();page.set_default_timeout(15000);page.on('pageerror',lambda e:errors.append(str(e)));page.goto(WEB);return page
        def nav(page,tab,item=None):
            page.get_by_role('button',name=tab,exact=True).click()
            if item:page.locator('.room-sidebar').get_by_role('button',name=item,exact=True).click()
        def fit(page,dialog,button,prefix):
            for width,height in SIZES:
                page.set_viewport_size({'width':width,'height':height});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                expect(dialog.get_by_role('button',name=button,exact=True)).to_be_in_viewport()
                for _ in range(8):
                    page.keyboard.press('Tab');assert page.evaluate("document.querySelector('dialog[open]').contains(document.activeElement)")
                if width in (390,320):page.screenshot(path=str(out/f'screenshots/{prefix}-{width}.png'))
            page.set_viewport_size({'width':1440,'height':900})
        try:
            h=new();h.get_by_role('button',name='Tạo phòng',exact=True).click();d=h.get_by_role('dialog',name='Tạo phòng',exact=True);d.get_by_label('Tên hiển thị',exact=True).fill('Chủ dialog UXR');d.get_by_label('Tên phòng',exact=True).fill('Phòng dialog UXR');d.get_by_label('Số ghế người chơi',exact=True).fill('2');d.get_by_role('button',name='Tạo phòng',exact=True).click();expect(h.locator('.room-topbar')).to_be_visible();nav(h,'Quản lý','Thông tin phòng');code=h.locator('.invite-line strong').inner_text()
            players=[]
            for name in ('Mai dialog','Nam dialog'):
                page=new();page.get_by_label('Tên hiển thị',exact=True).fill(name);page.get_by_label('Mã phòng',exact=True).fill(code);page.get_by_role('checkbox').check();page.get_by_role('button',name='Vào phòng',exact=True).click();expect(page.locator('.room-topbar')).to_be_visible();players.append(page)
            nav(h,'Quản lý','Thành viên');h.locator('.seat').filter(has_text='Nam dialog').get_by_role('button',name='Kick',exact=True).click();d=h.get_by_role('dialog',name='Kick Nam dialog',exact=True);d.get_by_label('Lý do kick',exact=True).fill('Kiểm tra popup, không gửi lệnh.')
            assert h.locator('dialog[open] textarea').evaluate('(e)=>getComputedStyle(e).backgroundColor')=='rgb(30, 31, 34)'
            fit(h,d,'Xác nhận kick','kick-final-dialog');h.keyboard.press('Escape');expect(d).not_to_be_visible();expect(h.locator('.seat').filter(has_text='Nam dialog')).to_be_visible()
            passed('kick-final-dialog-has-dark-input-visible-actions-trapped-focus-and-escape-at-four-viewports')
            nav(h,'Role','Bộ role');h.get_by_role('button',name='Nạp bộ role…',exact=True).click();h.get_by_role('dialog').get_by_role('button',name='Chọn Bộ khởi đầu4 role',exact=True).click();h.get_by_role('dialog').get_by_role('button',name='Xác nhận áp dụng',exact=True).click();expect(h.locator('.role-library-row')).to_have_count(4);row=h.locator('.role-library-row').filter(has=h.get_by_role('button',name='Chi tiết Dân làng',exact=True));row.get_by_label('Số bản Dân làng',exact=True).fill('2');row.get_by_role('button',name='Lưu số bản',exact=True).click();expect(row.get_by_role('button',name='Lưu số bản',exact=True)).to_be_disabled()
            nav(h,'Quản lý','Thông tin phòng');h.get_by_role('button',name='Cài đặt phòng',exact=True).click();d=h.get_by_role('dialog',name='Cài đặt phòng',exact=True);d.get_by_label('Tiếp tục nhận người chơi',exact=True).uncheck();d.get_by_role('button',name='Lưu cài đặt',exact=True).click();expect(d).not_to_be_visible();nav(h,'Role','Phát role');h.get_by_role('button',name='Phát role ngẫu nhiên',exact=True).click();h.get_by_role('dialog',name='Bắt đầu phát role?',exact=True).get_by_role('button',name='Xác nhận phát role',exact=True).click();h.get_by_role('button',name='Bắt đầu ngày 0',exact=True).click();h.get_by_role('dialog',name='Bắt đầu trận',exact=True).get_by_role('button',name='Bắt đầu Ngày 0',exact=True).click();expect(h.locator('.room-phase')).to_contain_text('Ngày 0')
            nav(h,'Quản lý','Điều hành');h.get_by_role('button',name='Tạm dừng…',exact=True).click();d=h.get_by_role('dialog',name='Tạm dừng trận',exact=True);d.get_by_label('Lý do tạm dừng',exact=True).fill('Kiểm tra bố cục')
            fit(h,d,'Tạm dừng','pause-final-dialog');h.keyboard.press('Escape');expect(d).not_to_be_visible();expect(h.locator('.room-phase')).not_to_contain_text('Tạm dừng')
            passed('pause-single-form-actions-and-focus-fit-four-viewports-escape-does-not-pause')
            h.get_by_role('button',name='Tạm dừng…',exact=True).click();d=h.get_by_role('dialog',name='Tạm dừng trận',exact=True);d.get_by_label('Lý do tạm dừng',exact=True).fill('Kiểm tra về trang chủ khi tạm dừng');d.get_by_role('button',name='Tạm dừng',exact=True).click();expect(d).not_to_be_visible()
            for page in (h,players[0]):
                page.locator('.room-name-menu').click();page.get_by_role('button',name='Về trang vào làng',exact=True).click();expect(page.locator('.current-room .phase')).to_have_text('Tạm dừng',timeout=14000)
                for width,height in SIZES:
                    page.set_viewport_size({'width':width,'height':height});expect(page.get_by_role('button',name='Tiếp tục',exact=True)).to_be_in_viewport();assert page.locator('form').count()==0
                page.set_viewport_size({'width':1440,'height':900});page.get_by_role('button',name='Tiếp tục',exact=True).click();expect(page.locator('.room-topbar')).to_be_visible()
            nav(h,'Quản lý','Điều hành');h.get_by_role('button',name='Tiếp tục trận',exact=True).click();h.get_by_role('dialog',name='Tiếp tục trận',exact=True).get_by_role('button',name='Tiếp tục trận',exact=True).click();expect(h.get_by_role('button',name='Tạm dừng…',exact=True)).to_be_visible()
            passed('paused-host-and-player-home-resume-first-viewport-four-sizes-and-return-to-same-room')
            nav(h,'Chat');h.locator('.room-sidebar').get_by_role('button',name='Vote',exact=False).click();h.get_by_role('button',name='Mở vòng vote…',exact=True).click();d=h.get_by_role('dialog',name='Mở vòng vote',exact=True)
            fit(h,d,'Mở vòng vote','open-vote-final-dialog');h.keyboard.press('Escape');expect(d).not_to_be_visible();expect(h.locator('.v4-vote-controls')).to_contain_text('Chưa có vòng vote')
            passed('open-vote-single-confirm-actions-and-focus-fit-four-viewports-escape-does-not-open')
            h.locator('.room-name-menu').click();h.get_by_role('button',name='Về trang vào làng',exact=True).click();cdp=h.context.new_cdp_session(h);cdp.send('Emulation.setDeviceMetricsOverride',{'width':720,'height':450,'deviceScaleFactor':2,'mobile':False,'screenWidth':1440,'screenHeight':900});h.emulate_media(reduced_motion='reduce')
            expect(h.get_by_role('button',name='Tiếp tục',exact=True)).to_be_in_viewport();assert h.evaluate('devicePixelRatio')==2;assert h.evaluate('document.documentElement.scrollWidth<=innerWidth');assert h.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches")
            h.get_by_role('button',name='Hướng dẫn và phiên khách',exact=True).click() if h.get_by_role('button',name='Hướng dẫn và phiên khách',exact=True).is_visible() else h.get_by_role('button',name='Tài khoản: Chủ dialog UXR',exact=True).click();expect(h.get_by_role('dialog')).to_be_visible();assert h.get_by_role('dialog').evaluate('(e)=>getComputedStyle(e).animationDuration')=='0s';h.keyboard.press('Escape')
            h.screenshot(path=str(out/'screenshots/home-200-percent-equivalent.png'));cdp.send('Emulation.clearDeviceMetricsOverride');h.set_viewport_size({'width':1440,'height':900})
            passed('home-reflow-equivalent-to-200-percent-at-1440x900-and-reduced-motion-remains-usable')
            assert not errors,errors
        except Exception:
            failure=traceback.format_exc();print(failure,flush=True);h.screenshot(path=str(out/'screenshots/mobile-controls-failure.png'))
        finally:
            for context in contexts:context.close()
            browser.close()
    (out/'mobile-controls.json').write_text(json.dumps({'result':'fail' if failure else 'pass','mode':args.mode,'checks':checks,'page_errors':errors,'failure':failure,'zoom':'CDP 720x450 CSS pixels at DPR 2, representing 200% reflow on 1440x900; not a real-device/browser-chrome test','viewport_only':True},ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'result':'fail' if failure else 'pass','checks':len(checks)}),flush=True)
    if failure:raise SystemExit(1)


if __name__=='__main__':main()
