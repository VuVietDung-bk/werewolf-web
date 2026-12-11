"""Check wide short names through real room UI at four viewport sizes."""
import argparse
import json
from pathlib import Path
import traceback

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
WEB = 'http://127.0.0.1:4177'
SIZES = [(1440,900),(1024,768),(390,844),(320,740)]


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--mode',choices=['postgres','redis'],required=True);args=parser.parse_args()
    out=ROOT/'.local/ux-evidence/latest'/args.mode/'name-layout';out.mkdir(parents=True,exist_ok=True)
    checks=[];errors=[];failure=None
    def passed(name):checks.append(name);print('PASS '+name,flush=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=['--no-sandbox','--disable-dev-shm-usage']);contexts=[]
        def page():
            context=browser.new_context(viewport={'width':1440,'height':900});contexts.append(context)
            tab=context.new_page();tab.set_default_timeout(15000);tab.on('pageerror',lambda error:errors.append(str(error)));tab.goto(WEB);return tab
        try:
            h=page();h.get_by_role('button',name='Tạo phòng',exact=True).click();d=h.get_by_role('dialog',name='Tạo phòng',exact=True)
            d.get_by_label('Tên hiển thị',exact=True).fill('M'*21);expect(d.get_by_label('Tên hiển thị',exact=True)).to_have_value('M'*20)
            d.get_by_label('Tên phòng',exact=True).fill('W'*21);expect(d.get_by_label('Tên phòng',exact=True)).to_have_value('W'*20);expect(d.locator('.character-count')).to_have_text('20/20')
            d.get_by_role('button',name='Tạo phòng',exact=True).click();expect(h.locator('.room-label')).to_have_text('W'*20)
            h.get_by_role('button',name='Quản lý',exact=True).click();h.locator('.room-sidebar').get_by_role('button',name='Thông tin phòng',exact=True).click();code=h.locator('.invite-line strong').inner_text()
            a=page();a.get_by_label('Tên hiển thị',exact=True).fill('W'*21);expect(a.get_by_label('Tên hiển thị',exact=True)).to_have_value('W'*20);a.get_by_label('Mã phòng',exact=True).fill(code);a.get_by_role('checkbox').check();a.get_by_role('button',name='Vào phòng',exact=True).click();expect(a.locator('.room-topbar')).to_be_visible()
            b=page();b.get_by_label('Tên hiển thị',exact=True).fill('A\u0301'*21);expect(b.get_by_label('Tên hiển thị',exact=True)).to_have_value('Á'*20);b.get_by_label('Mã phòng',exact=True).fill(code);b.get_by_role('checkbox').check();b.get_by_role('button',name='Vào phòng',exact=True).click();expect(b.locator('.room-topbar')).to_be_visible()
            passed('create-room-and-players-clamp-at-twenty-and-normalize-Vietnamese')
            a.get_by_label('Nội dung tin nhắn',exact=True).fill('Tên rộng vẫn đọc chat bình thường.');a.get_by_role('button',name='Gửi tin',exact=True).click()
            h.get_by_role('button',name='Chat',exact=True).click();author=h.locator('.u3-message-heading strong').filter(has_text='W'*20);expect(author).to_have_count(1,timeout=12000)
            for width,height in SIZES:
                h.set_viewport_size({'width':width,'height':height});assert h.evaluate('document.documentElement.scrollWidth<=innerWidth')
                expect(author).to_have_text('W'*20);expect(author).to_have_attribute('title','W'*20)
                assert author.evaluate('(e)=>e.getBoundingClientRect().height<=23 && getComputedStyle(e).textOverflow==="ellipsis"')
                h.locator('.room-name-menu').click();expect(h.get_by_role('dialog').locator('h2')).to_have_text('W'*20);h.keyboard.press('Escape')
                h.screenshot(path=str(out/f'chat-wide-names-{width}.png'))
            passed('wide-room-header-and-chat-author-fit-four-viewports-with-full-name-access')
            for width,height in SIZES:
                h.set_viewport_size({'width':width,'height':height})
                sidebar=h.locator('.room-member-sidebar')
                if sidebar.is_visible():container=sidebar
                else:h.get_by_role('button',name='Mở danh sách người chơi',exact=True).click();container=h.get_by_role('dialog',name='Người chơi',exact=True)
                label=container.locator('.room-member-name').filter(has_text='W'*20);expect(label).to_have_count(1)
                assert label.evaluate('(e)=>getComputedStyle(e).whiteSpace==="nowrap" && e.getBoundingClientRect().height<=24')
                label.click();person=h.get_by_role('dialog',name='W'*20,exact=True);expect(person.locator('h2')).to_have_text('W'*20);assert person.evaluate('(e)=>e.scrollWidth<=e.clientWidth');h.keyboard.press('Escape')
            passed('member-list-stays-one-line-and-click-reveals-full-player-name-four-viewports')
            h.set_viewport_size({'width':1440,'height':900});h.get_by_role('button',name='Quản lý',exact=True).click();h.locator('.room-sidebar').get_by_role('button',name='Thông tin phòng',exact=True).click();h.get_by_role('button',name='Cài đặt phòng',exact=True).click();d=h.get_by_role('dialog',name='Cài đặt phòng',exact=True)
            d.get_by_label('Tên phòng',exact=True).fill('🌙'*21);expect(d.get_by_label('Tên phòng',exact=True)).to_have_value('🌙'*20);expect(d.locator('.settings-name-heading')).to_contain_text('20/20');d.get_by_role('button',name='Lưu cài đặt',exact=True).click();expect(d).not_to_be_visible();expect(h.locator('.room-label')).to_have_text('🌙'*20)
            h.locator('.room-name-menu').click();h.get_by_role('button',name='Về trang vào làng',exact=True).click()
            for width,height in SIZES:
                h.set_viewport_size({'width':width,'height':height});expect(h.get_by_role('button',name='Tiếp tục',exact=True)).to_be_in_viewport();assert h.evaluate('document.documentElement.scrollWidth<=innerWidth')
            passed('twenty-emoji-rename-roundtrips-to-server-and-home-resume-fits-four-viewports')
            assert not errors,errors
        except Exception:
            failure=traceback.format_exc();print(failure,flush=True)
            if 'h' in locals():h.screenshot(path=str(out/'failure.png'))
        finally:
            for context in contexts:context.close()
            browser.close()
    (out/'results.json').write_text(json.dumps({'result':'fail' if failure else 'pass','checks':checks,'page_errors':errors,'failure':failure,'viewport_only':True},ensure_ascii=False,indent=2)+'\n')
    if failure:raise SystemExit(1)


if __name__=='__main__':main()
