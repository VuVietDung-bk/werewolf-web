"""Real Chromium/HTTP/WS behavior checks for the UX4 announcement channel."""
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import psycopg
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[1]
API='http://127.0.0.1:8026';WEB='http://127.0.0.1:4176'


def main():
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('127.0.0.1','localhost') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':
        raise SystemExit('Use disposable ma_soi_ux2 at localhost:55432 only')
    actors=[httpx.Client(base_url=API,trust_env=False,timeout=15) for _ in range(3)]
    host,a,b=actors;ids=[];rid=None;checks=[];errors=[]
    def post(actor,path,**body):
        response=actor.post(path,json=body,headers={'Origin':WEB})
        assert response.status_code in (200,201),(path,response.status_code,response.text[:300])
        return response.json()
    def command(actor,path,**body):return post(actor,path,client_request_id=str(uuid4()),**body)
    try:
        for actor,name in zip(actors,['Quản trò thử thông báo','An thử thông báo','Bình thử thông báo']):
            ids.append(post(actor,'/api/auth/guest',display_name=name)['id'])
        room=post(host,'/api/rooms',name='Làng thông báo',seat_limit=2);rid=room['id'];base='/api/rooms/'+rid
        for actor in (a,b):post(actor,'/api/rooms/join',code=room['code'],accept_postgame_transcript=True)
        post(host,base+'/roles',name='Dân',description='Role thử thông báo',quantity=2,faction_label='Làng',seer_result='Làng',role_kind='passive',request_phases=[])
        root=base.replace('/api/rooms/','/api/v2/rooms/')+'/channels'
        channel=next(item for item in a.get(root).json()['channels'] if item['kind']=='announcement')
        url=root+'/'+channel['id']
        def advance():
            room=host.get(base).json()
            command(host,base+'/game/advance',expected_phase_type=room['phase_type'],expected_round_number=room['round_number'])
        out=ROOT/'docs/ux-4/screenshots';out.mkdir(parents=True,exist_ok=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path='/root/.cache/ms-playwright/chromium-1091/chrome-linux/chrome',args=['--no-sandbox','--disable-dev-shm-usage'])
            def page_for(actor,path='#chat/announcements'):
                context=browser.new_context(viewport={'width':1440,'height':900})
                context.add_cookies([{'name':'ma_soi_session','value':actor.cookies['ma_soi_session'],'url':WEB,'httpOnly':True}])
                context.add_init_script("localStorage.setItem('ma-soi-active-room',"+json.dumps(rid)+')')
                page=context.new_page();page.set_default_timeout(15000)
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.goto(WEB+'/'+path);page.locator('.room-live-state[data-state=live]').wait_for()
                return page
            hp,ap,bp=page_for(host),page_for(a,'#chat/general'),page_for(b)
            def row(page,text):return page.locator('.u3-message').filter(has=page.locator('.u3-message-content > p').filter(has_text=text))
            def announcement_link(page):return page.locator('.room-sidebar button').filter(has=page.locator('.room-entry-name').get_by_text('Thông báo',exact=True))
            def send(text):
                hp.get_by_label('Nội dung tin nhắn',exact=True).fill(text)
                hp.get_by_label('Nội dung tin nhắn',exact=True).press('Enter')
                expect(hp.get_by_label('Nội dung tin nhắn',exact=True)).to_have_value('')
            original='Luật làng 🌙 <b>vẫn là chữ</b>'
            send(original)
            expect(row(bp,original)).to_have_count(1)
            assert hp.locator('.confirmation-dialog[open]').count()==0
            assert bp.get_by_label('Nội dung tin nhắn',exact=True).count()==0
            assert bp.locator('.u3-message-content b').count()==0
            checks.append('lobby-direct-send-without-confirm-player-readonly-and-safe-unicode-text')
            expect(announcement_link(ap).get_by_label('Có tin mới',exact=True)).to_have_count(1)
            announcement_link(ap).click();expect(row(ap,original)).to_have_count(1)
            expect(announcement_link(ap).get_by_label('Có tin mới',exact=True)).to_have_count(0)
            ap.reload();expect(row(ap,original)).to_have_count(1)
            expect(announcement_link(ap).get_by_label('Có tin mới',exact=True)).to_have_count(0)
            checks.append('announcement-server-unread-clears-from-visible-viewport-and-survives-reload')
            target=row(hp,original);target.hover();target.get_by_label('Thao tác tin của Quản trò',exact=True).click()
            hp.get_by_role('menuitem',name='Sửa',exact=True).click()
            hp.get_by_label('Chỉnh tin nhắn',exact=True).fill('Luật đã sửa')
            hp.locator('.u3-edit').get_by_role('button',name='Lưu',exact=True).click()
            expect(row(bp,'Luật đã sửa')).to_have_count(1)
            ar=row(ap,'Luật đã sửa');ar.hover();ar.get_by_label('Thêm reaction cho tin của Quản trò',exact=True).click()
            ap.get_by_label('Tìm emoji',exact=True).fill('🌙');ap.locator('.u3-emoji-dialog [data-emoji]').first.click()
            expect(row(bp,'Luật đã sửa').get_by_role('button',name=re.compile('^Reaction 🌙:'))).to_have_text('🌙1')
            checks.append('full-text-edit-and-player-reaction-appear-live-in-another-session')
            target=row(hp,'Luật đã sửa');target.hover();target.get_by_label('Thao tác tin của Quản trò',exact=True).click()
            hp.get_by_role('menuitem',name='Xóa',exact=True).click()
            hp.locator('.confirmation-dialog[open]').get_by_role('button',name='Xóa tin',exact=True).click()
            expect(row(ap,'Luật đã sửa')).to_have_count(0)
            checks.append('delete-confirm-removes-live-row-without-erasing-original-history')
            response=host.patch(base+'/settings',json={'name':room['name'],'seat_limit':2,'registration_open':False},headers={'Origin':WEB});assert response.status_code==200
            post(host,base+'/roles/distribute-random');post(host,base+'/game/start')
            hp.get_by_label('Thời điểm gửi',exact=True).wait_for()
            hp.get_by_label('Thời điểm gửi',exact=True).select_option('next_phase')
            request_ids=[]
            def lost_ack(route):
                if route.request.method!='POST':route.continue_();return
                request_ids.append(route.request.post_data_json['client_request_id'])
                response=route.fetch()
                if len(request_ids)==1:route.fulfill(status=503,content_type='application/json',body='{"detail":"Mất ACK lịch hẹn giả lập"}')
                else:route.fulfill(response=response)
            hp.route('**/channels/*/messages',lost_ack)
            hp.get_by_label('Nội dung tin nhắn',exact=True).fill('Bản hẹn đầu tiên')
            hp.get_by_label('Nội dung tin nhắn',exact=True).press('Enter')
            hp.get_by_role('alert').filter(has_text='Mất ACK lịch hẹn giả lập').wait_for()
            hp.reload()
            expect(hp.get_by_label('Nội dung tin nhắn',exact=True)).to_have_value('Bản hẹn đầu tiên')
            expect(hp.get_by_label('Thời điểm gửi',exact=True)).to_have_value('next_phase')
            send('Bản hẹn đầu tiên');hp.unroute('**/channels/*/messages',lost_ack)
            assert len(request_ids)==2 and request_ids[0]==request_ids[1],request_ids
            assert len(host.get(base+'/game/events/scheduled').json())==1
            checks.append('lost-schedule-ack-reload-keeps-timing-and-draft-retry-creates-one-schedule')
            expect(row(ap,'Bản hẹn đầu tiên')).to_have_count(0)
            hp.get_by_role('button',name='Lịch hẹn (1)',exact=True).click()
            schedule=hp.get_by_role('dialog',name='Lịch thông báo',exact=True)
            schedule.get_by_role('button',name='Sửa lịch',exact=True).click()
            schedule.get_by_label('Nội dung hẹn',exact=True).fill('Bản hẹn đã sửa')
            hp.set_viewport_size({'width':320,'height':640})
            assert hp.evaluate('document.documentElement.scrollWidth<=innerWidth')
            geometry=schedule.evaluate('(element)=>({width:element.clientWidth,scroll:element.scrollWidth,height:element.getBoundingClientRect().height})')
            assert geometry['scroll']<=geometry['width'] and geometry['height']<=640,geometry
            for _ in range(14):
                hp.keyboard.press('Tab')
                assert schedule.evaluate('(element)=>element.contains(document.activeElement)')
            hp.screenshot(path=str(out/'schedule-popup-mobile.png'))
            hp.set_viewport_size({'width':1440,'height':900})
            checks.append('schedule-editor-mobile-width-height-and-native-modal-focus')
            schedule.get_by_role('button',name='Lưu lịch',exact=True).click()
            expect(schedule.get_by_text('Bản hẹn đã sửa',exact=True)).to_have_count(1)
            schedule.get_by_label('Đóng lịch thông báo',exact=True).click()
            post(host,base+'/game/pause',reason='Chờ thử lịch')
            expect(hp.get_by_text('Ngày 0 · Tạm dừng',exact=True).first).to_be_visible()
            expect(row(ap,'Bản hẹn đã sửa')).to_have_count(0)
            post(host,base+'/game/resume');advance()
            expect(row(ap,'Bản hẹn đã sửa')).to_have_count(1)
            expect(hp.get_by_role('button',name='Lịch hẹn (0)',exact=True)).to_be_visible()
            checks.append('host-only-schedule-popup-edit-pause-resume-and-single-phase-release')
            # Cancelling a schedule doesn't leave an activity row in the player's feed.
            send('Lịch sẽ hủy')
            hp.get_by_role('button',name='Lịch hẹn (1)',exact=True).click()
            schedule.get_by_role('button',name='Hủy lịch',exact=True).click()
            expect(schedule.get_by_text('Không có lịch hẹn.',exact=True)).to_be_visible()
            schedule.get_by_label('Đóng lịch thông báo',exact=True).click()
            advance();expect(row(ap,'Lịch sẽ hủy')).to_have_count(0)
            checks.append('cancelled-schedule-never-enters-public-timeline')
            # Host quietly kills, then publishes roster only from the new popup.
            command(host,base+'/game/players/'+ids[1]+'/actions',action='kill')
            hp.get_by_role('button',name='Công bố trạng thái (1)',exact=True).click()
            status=hp.get_by_role('dialog',name='Công bố trạng thái',exact=True)
            status.get_by_label('Người chơi',exact=True).select_option(ids[1])
            status.get_by_role('button',name='Công bố…',exact=True).click()
            confirmation=hp.locator('.confirmation-dialog[open]')
            expect(confirmation.get_by_text('Chỉ cập nhật danh sách người chơi, không đăng tin.',exact=False)).to_be_visible()
            confirmation.get_by_role('button',name='Công bố',exact=True).click()
            expect(status).not_to_be_visible()
            expect(bp.locator('.room-member-sidebar').get_by_text('Đã công bố chết',exact=False)).to_be_visible()
            assert not any('đã chết' in item['text'].lower() for item in a.get(url+'/timeline').json()['items'])
            checks.append('confirmed-roster-only-publication-updates-members-without-automatic-death-post')
            command(host,base+'/game/players/'+ids[1]+'/actions',action='revive')
            hp.get_by_role('button',name='Công bố trạng thái (1)',exact=True).click()
            status.get_by_label('Người chơi',exact=True).select_option(ids[1])
            status.get_by_label('Nội dung đăng kèm (tùy chọn)',exact=True).fill('Có người trở về 🌙')
            status.get_by_label('Thời điểm công bố',exact=True).select_option('next_phase')
            status.get_by_role('button',name='Hẹn công bố…',exact=True).click()
            hp.locator('.confirmation-dialog[open]').get_by_role('button',name='Hẹn công bố',exact=True).click()
            expect(status).not_to_be_visible();expect(row(bp,'Có người trở về 🌙')).to_have_count(0)
            advance();expect(row(bp,'Có người trở về 🌙')).to_have_count(1)
            checks.append('optional-roster-message-and-state-release-together-at-next-phase')
            # Test independent scroll containers with enough plain messages for pagination.
            for index in range(38):command(host,url+'/messages',text=f'Dòng thử cuộn {index}')
            expect(row(bp,'Dòng thử cuộn 37')).to_have_count(1)
            for width in (320,390,1440):
                hp.set_viewport_size({'width':width,'height':844 if width<500 else 900})
                assert hp.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
                geometry=hp.locator('.u3-timeline').evaluate('(element)=>({height:element.clientHeight,scroll:element.scrollHeight,overflow:getComputedStyle(element).overflowY})')
                assert geometry['scroll']>geometry['height'] and geometry['overflow'] in ('auto','scroll'),geometry
                expect(hp.get_by_label('Nội dung tin nhắn',exact=True)).to_be_in_viewport()
            hp.screenshot(path=str(out/'announcements-desktop.png'))
            hp.set_viewport_size({'width':390,'height':844});hp.screenshot(path=str(out/'announcements-mobile.png'))
            checks.append('announcement-timeline-scroll-and-fixed-composer-fit-320-390-and-desktop-widths')
            hp.set_viewport_size({'width':1440,'height':900})
            command(host,base+'/game/finish',result_label='Thử Thông báo',result_reason='Kiểm tra bản gốc sau trận')
            expect(ap.get_by_text('Đã kết thúc · Chỉ đọc',exact=True).first).to_be_visible()
            # Reload at the deleted source using a remembered opaque-ID anchor from a direct timeline read.
            ap.evaluate('sessionStorage.clear()');ap.reload()
            timeline=ap.locator('.u3-timeline')
            for _ in range(5):
                if ap.get_by_text('Tin nhắn đã xóa',exact=True).count():break
                timeline.evaluate('(element)=>element.scrollTop=0')
                older=ap.get_by_role('button',name='Xem tin cũ hơn',exact=True)
                if older.count():older.click()
                ap.wait_for_timeout(600)
            deleted=ap.locator('.u3-message').filter(has=ap.get_by_text('Tin nhắn đã xóa',exact=True))
            expect(deleted).to_have_count(1);deleted.scroll_into_view_if_needed();deleted.locator('summary').click()
            expect(deleted.get_by_text(original,exact=True)).to_be_visible()
            expect(deleted.get_by_text('Luật đã sửa',exact=True)).to_be_visible()
            assert ap.get_by_label('Nội dung tin nhắn',exact=True).count()==0
            assert ap.locator('[aria-label^="Thêm reaction"]').count()==0
            checks.append('postgame-pagination-reveals-deleted-original-and-edits-with-all-writes-locked')
            assert not errors,errors
            browser.close()
        result={'scope':'UX4 announcements: Chromium, HTTP, WebSocket, PostgreSQL14','checks':[{'case':case,'result':'pass'} for case in checks],'page_errors':errors}
        (ROOT/'docs/ux-4/announcement-browser-results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({'announcement_checks_passed':len(checks),'page_errors':errors}),flush=True)
    finally:
        if rid:
            with psycopg.connect(os.environ['DATABASE_URL'].replace('postgresql+psycopg://','postgresql://')) as db:
                db.execute('DELETE FROM rooms WHERE id=%s',(rid,))
                for uid in ids:db.execute('DELETE FROM users WHERE id=%s',(uid,))
        for actor in actors:actor.close()


if __name__=='__main__':main()
