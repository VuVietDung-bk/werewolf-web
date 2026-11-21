"""UX6.2 host player board/shared drawer: thirty seats, actual actions, privacy and stale notes."""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import psycopg
from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[1];API='http://127.0.0.1:8026';WEB='http://127.0.0.1:4176'


def main():
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('127.0.0.1','localhost') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':raise SystemExit('Use disposable ma_soi_ux2 at localhost:55432 only')
    actors=[httpx.Client(base_url=API,trust_env=False,timeout=20) for _ in range(32)]
    host=actors[0];ids=[];rid=None;checks=[];errors=[]
    out=ROOT/'docs/ux-6';(out/'screenshots').mkdir(parents=True,exist_ok=True)
    def post(actor,path,**body):
        response=actor.post(path,json=body,headers={'Origin':WEB});assert response.status_code in (200,201),(path,response.status_code,response.text[:300]);return response.json()
    def command(actor,path,**body):return post(actor,path,client_request_id=str(uuid4()),**body)
    def passed(case):checks.append({'case':case,'result':'pass'});print('UX6 players passed: '+case,flush=True)
    try:
        names=['Quản trò UX6']+[f'Người kiểm tra {i:02d}' for i in range(1,32)]
        for actor,name in zip(actors,names):ids.append(post(actor,'/api/auth/guest',display_name=name)['id'])
        room=post(host,'/api/rooms',name='Bảng 30 ghế UX6',seat_limit=30);rid=room['id'];base='/api/rooms/'+rid
        for actor in actors[1:31]:post(actor,'/api/rooms/join',code=room['code'],accept_postgame_transcript=True)
        roles=[]
        for name,faction in [('Sói UX6','Sói'),('Làng UX6','Làng')]:roles.append(post(host,base+'/roles',name=name,description='Role mẫu cho thao tác kín của quản trò.',faction_label=faction,seer_result=faction,quantity=15,role_kind='active',request_phases=['day','night'],host_contact={'can_initiate':True,'initiate_phases':['day','night']}))
        response=host.patch(base+'/settings',json={'name':room['name'],'seat_limit':30,'registration_open':False},headers={'Origin':WEB});assert response.status_code==200
        post(host,base+'/roles/distribute-random');post(host,base+'/game/start')
        aid,bid,cid=ids[1:4];a,b,c=actors[1:4]
        command(host,base+'/game/players/'+aid+'/actions',action='add_effect',text='Mê hoặc')
        command(host,base+'/game/players/'+aid+'/actions',action='note',text='Ghi chú A <img src=x onerror=alert(1)>')
        command(host,base+'/game/players/'+bid+'/actions',action='note',text='Ghi chú riêng B')
        command(host,base+'/game/players/'+bid+'/actions',action='kill')
        command(c,base+'/role-requests',text='Yêu cầu đang chờ của ghế 03')
        cat=base.replace('/api/rooms/','/api/v2/rooms/')+'/channels'
        def roster(actor):return actor.get(base).json()['members']
        def item(uid):return next(row for row in host.get(base+'/game/players').json() if row['user_id']==uid)
        def notice_count():
            ref=next(row for row in c.get(cat).json()['channels'] if row['kind']=='announcement')
            return len(c.get(cat+'/'+ref['id']+'/timeline').json()['items'])
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path='/root/.cache/ms-playwright/chromium-1091/chrome-linux/chrome',args=['--no-sandbox','--disable-dev-shm-usage'])
            urls={};frames=[]
            def page_for(actor,key):
                context=browser.new_context(viewport={'width':1440,'height':900});context.add_cookies([{'name':'ma_soi_session','value':actor.cookies['ma_soi_session'],'url':WEB,'httpOnly':True}])
                context.add_init_script("localStorage.setItem('ma-soi-active-room',"+json.dumps(rid)+')')
                page=context.new_page();page.set_default_timeout(15000);page.on('pageerror',lambda error:errors.append(str(error)));urls[key]=[]
                page.on('request',lambda request:urls[key].append(request.url))
                if actor is c:page.on('websocket',lambda socket:socket.on('framereceived',lambda data:frames.append(data) if json.loads(data).get('type')=='invalidation' else None))
                page.goto(WEB+'/#chat/general');page.locator('#chat-text').wait_for();page.locator('.room-live-state[data-state=live]').wait_for();return page
            hp=page_for(host,'host');cp=page_for(c,'player')
            hp.locator('#chat-text').fill('Nháp general của quản trò')
            assert not any(url.split('?')[0].endswith('/game/players') for url in urls['host'])
            assert not any('/game/players' in url for url in urls['player'])
            member=lambda page,name:page.locator('.room-member-sidebar button.room-member').filter(has_text=name)
            member(hp,names[1]).click();drawer=hp.locator('.host-player-drawer[open]')
            expect(drawer.get_by_role('button',name='Giết',exact=True)).to_be_visible()
            assert hp.url.endswith('#chat/general')
            expect(drawer.locator('h2')).to_have_text(names[1]);expect(drawer.locator('.host-player-drawer-header')).to_contain_text(item(aid)['role']['name'])
            hp.screenshot(path=str(out/'screenshots/player-drawer-chat-desktop.png'))
            passed('host-chat-member-opens-shared-drawer-without-navigation-or-idle-private-board-fetch')
            count=len(frames);before=roster(c)
            drawer.get_by_role('button',name='Giết',exact=True).click();confirm=hp.locator('.confirmation-dialog[open]')
            expect(confirm).to_contain_text(names[1]);assert hp.locator('dialog[open]').count()==1
            confirm.get_by_role('button',name='Hủy',exact=True).click();expect(drawer).to_be_visible();assert item(aid)['is_alive']
            drawer.get_by_role('button',name='Giết',exact=True).click();confirm.get_by_role('button',name='Đánh dấu chết',exact=True).click()
            expect(drawer.locator('.host-player-drawer-header')).to_contain_text('Đã chết')
            assert not item(aid)['is_alive'] and roster(c)==before and len(frames)==count
            assert hp.locator('dialog[open]').count()==1
            passed('kill-confirm-cancel-and-commit-show-one-dialog-private-death-does-not-reach-observer')
            drawer.get_by_role('button',name='Hiệu ứng',exact=True).click();hp.locator('#player-effect').fill('Câm lặng')
            drawer.get_by_role('button',name='Thêm hiệu ứng',exact=True).click();expect(drawer.get_by_text('Câm lặng',exact=True)).to_be_visible()
            entry=drawer.locator('.player-effects > div').filter(has_text='Câm lặng');entry.get_by_role('button',name='Gỡ',exact=True).click();expect(entry).to_have_count(0)
            assert item(aid)['effects']==['Mê hoặc']
            passed('effect-pane-add-remove-keeps-other-effects-without-requiring-reason')
            drawer.get_by_role('button',name='Ghi chú',exact=True).click();expect(drawer.get_by_text('Ghi chú A <img src=x onerror=alert(1)>',exact=True)).to_be_visible()
            assert drawer.locator('.player-notes img').count()==0
            hp.locator('#player-note').fill('Ghi chú tạo từ drawer');drawer.get_by_role('button',name='Lưu ghi chú',exact=True).click()
            note_row=drawer.locator('.player-notes li').filter(has_text='Ghi chú tạo từ drawer');expect(note_row).to_have_count(1)
            note_id=next(note['id'] for note in host.get(base+'/game/players/'+aid+'/notes').json() if note['text']=='Ghi chú tạo từ drawer')
            note_row=drawer.locator('[data-note-id="'+note_id+'"]')
            note_row.get_by_role('button',name='Sửa',exact=True).click()
            note_row.get_by_label('Sửa ghi chú',exact=True).fill('Ghi chú đã sửa từ drawer')
            note_row.get_by_role('button',name='Lưu',exact=True).click()
            expect(note_row.get_by_text('Ghi chú đã sửa từ drawer',exact=True)).to_be_visible()
            hp.on('dialog',lambda dialog:dialog.accept())
            note_row.get_by_role('button',name='Xóa',exact=True).click();expect(note_row).to_have_count(0)
            assert item(aid)['note_count']==1
            passed('notes-pane-create-edit-delete-preserves-original-note-and-renders-literal-html')
            drawer.get_by_role('button',name='Đóng',exact=True).click()
            original_notes=host.get(base+'/game/players/'+aid+'/notes').json();pending=[]
            hp.route('**/game/players/'+aid+'/notes',lambda route:pending.append(route))
            member(hp,names[1]).click();drawer.get_by_role('button',name='Ghi chú',exact=True).click()
            hp.wait_for_function('document.querySelector(".host-player-drawer-body").textContent.includes("Đang tải ghi chú")')
            hp.locator('#player-note').fill('Nháp A không được chép sang B');drawer.get_by_role('button',name='Đóng',exact=True).click()
            member(hp,names[2]).click();drawer.get_by_role('button',name='Ghi chú',exact=True).click()
            expect(drawer.get_by_text('Ghi chú riêng B',exact=True)).to_be_visible();expect(hp.locator('#player-note')).to_have_value('')
            assert pending
            for route in pending:route.fulfill(status=200,content_type='application/json',body=json.dumps(original_notes))
            hp.evaluate('()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
            assert not drawer.get_by_text(original_notes[0]['text'],exact=True).count()
            expect(drawer.get_by_text('Ghi chú riêng B',exact=True)).to_be_visible()
            hp.unroute('**/game/players/'+aid+'/notes')
            passed('late-notes-response-for-A-cannot-replace-B-notes-or-copy-A-draft')
            drawer.get_by_role('button',name='Đóng',exact=True).click();member(hp,names[1]).click()
            drawer.get_by_role('button',name='Role và phe',exact=True).click();hp.locator('#new-faction').fill('Trung lập')
            drawer.get_by_role('button',name='Đổi phe',exact=True).click();expect(drawer.locator('.host-player-drawer-header')).to_contain_text('Trung lập')
            assert item(aid)['role']['faction_label']=='Trung lập'
            drawer.get_by_role('button',name='Tin riêng',exact=True).click();hp.wait_for_url('**/#chat/dm/'+aid)
            hp.locator('#chat-text').fill('Tin đúng ghế 01 từ drawer');hp.locator('#chat-text').press('Enter');expect(hp.get_by_text('Tin đúng ghế 01 từ drawer',exact=True)).to_be_visible()
            own_dm=next(row for row in a.get(cat).json()['channels'] if row['kind']=='moderator_dm')
            assert any(row['text']=='Tin đúng ghế 01 từ drawer' for row in a.get(cat+'/'+own_dm['id']+'/timeline').json()['items'])
            other_dm=next(row for row in b.get(cat).json()['channels'] if row['kind']=='moderator_dm')
            assert not any(row['text']=='Tin đúng ghế 01 từ drawer' for row in b.get(cat+'/'+other_dm['id']+'/timeline').json()['items'])
            hp.get_by_role('button',name='Chat',exact=True).click();expect(hp.locator('#chat-text')).to_have_value('Nháp general của quản trò')
            passed('identity-pane-changes-correct-player-and-private-button-opens-canonical-dm-keeps-general-draft')
            hp.evaluate("location.hash='#management/players'");expect(hp.locator('.board-player')).to_have_count(30)
            hp.get_by_label('Tìm người chơi',exact=True).fill('nguoi kiem tra 01');expect(hp.locator('.board-player')).to_have_count(1)
            expect(hp.locator('.board-player')).to_contain_text('Trung lập')
            hp.get_by_role('button',name='Xóa bộ lọc',exact=True).click();hp.get_by_label('Lọc hiệu ứng người chơi',exact=True).select_option('Mê hoặc');expect(hp.locator('.board-player')).to_have_count(1)
            hp.get_by_label('Lọc phe người chơi',exact=True).select_option('Trung lập');expect(hp.locator('.board-player')).to_have_count(1)
            hp.get_by_role('button',name='Xóa bộ lọc',exact=True).click();hp.get_by_role('button',name='Có yêu cầu chờ (1)',exact=True).click();expect(hp.locator('.board-player')).to_have_count(1);expect(hp.locator('.board-player')).to_contain_text(names[3])
            hp.get_by_role('button',name='Xóa bộ lọc',exact=True).click();hp.get_by_label('Tìm người chơi',exact=True).fill('01');hp.get_by_role('button',name='Thao tác',exact=True).click()
            expect(drawer.locator('h2')).to_have_text(names[1]);assert hp.url.endswith('#management/players')
            passed('thirty-seat-board-search-accent-folding-combined-filters-request-count-and-same-drawer')
            for width in (390,320):
                hp.set_viewport_size({'width':width,'height':844})
                for tab in ('Trạng thái','Hiệu ứng','Ghi chú','Role và phe','Công bố'):
                    drawer.get_by_role('button',name=tab,exact=True).click();expect(drawer.get_by_role('button',name='Tin riêng',exact=True)).to_be_in_viewport()
                    assert not drawer.evaluate('(e)=>e.scrollWidth>e.clientWidth')
                drawer.get_by_role('button',name='Ghi chú',exact=True).click()
                hp.screenshot(path=str(out/f'screenshots/player-drawer-{width}.png'))
            drawer.get_by_role('button',name='Đóng',exact=True).focus();hp.keyboard.press('Tab');expect(drawer.get_by_role('button',name='Đóng người chơi',exact=True)).to_be_focused()
            hp.keyboard.press('Escape');expect(hp.get_by_role('button',name='Thao tác',exact=True)).to_be_focused()
            assert not hp.evaluate('document.documentElement.scrollWidth>innerWidth')
            hp.screenshot(path=str(out/'screenshots/player-board-320.png'));hp.set_viewport_size({'width':1440,'height':900})
            passed('drawer-panes-fit-320-390-footer-stays-visible-focus-trap-and-escape-restore-trigger')
            # Role changes and hidden states remain private in the ordinary player's member drawer.
            member(cp,names[1]).click();public=cp.locator('.room-drawer[open]');expect(public).to_be_visible()
            assert not cp.locator('.host-player-drawer').count()
            assert not public.get_by_role('button',name='Giết',exact=True).count()
            assert 'Trung lập' not in public.inner_text() and 'Ghi chú A' not in public.inner_text()
            assert not any('/game/players' in url for url in urls['player'])
            for actor in (c,actors[-1]):
                assert actor.get(base+'/game/players').status_code==403
                assert actor.get(base+'/game/players/'+aid+'/notes').status_code==403
            cp.keyboard.press('Escape')
            passed('player-member-drawer-stays-public-no-host-fetch-or-private-fields-host-apis-deny-player-outsider')
            hp.get_by_role('button',name='Thao tác',exact=True).click();drawer.get_by_role('button',name='Công bố',exact=True).click()
            hp.locator('#publication-reason').fill('Giữ kín đến khi cần công bố');drawer.get_by_role('button',name='Giữ kín',exact=True).click();confirm.get_by_role('button',name='Giữ kín',exact=True).click()
            expect(drawer.get_by_text('Hiện tại: đang giữ kín',exact=True)).to_be_visible()
            before_notices=notice_count()
            drawer.get_by_role('button',name='Công bố cho toàn phòng',exact=True).click();confirm.get_by_role('button',name='Công bố cho toàn phòng',exact=True).click()
            expect(drawer.get_by_text('Trạng thái thật và trạng thái công khai đang giống nhau.',exact=True)).to_be_visible()
            assert not next(row for row in roster(c) if row['user_id']==aid)['public_is_alive'] and notice_count()==before_notices
            drawer.get_by_role('button',name='Trạng thái',exact=True).click();drawer.get_by_role('button',name='Hồi sinh',exact=True).click();confirm.get_by_role('button',name='Đánh dấu hồi sinh',exact=True).click()
            drawer.get_by_role('button',name='Công bố',exact=True).click();hp.locator('#public-cause').fill('Ghế 01 hồi sinh ở pha tiếp theo');hp.locator('#publication-timing').select_option('next_phase')
            drawer.get_by_role('button',name='Hẹn thông báo',exact=True).click();confirm.get_by_role('button',name='Hẹn thông báo',exact=True).click()
            expect(drawer.locator('.scheduled-inline')).to_be_visible()
            assert not next(row for row in roster(c) if row['user_id']==aid)['public_is_alive']
            drawer.get_by_role('button',name='Đóng',exact=True).click();command(host,base+'/game/advance',expected_phase_type='day',expected_round_number=0)
            assert next(row for row in roster(c) if row['user_id']==aid)['public_is_alive'] and notice_count()==before_notices+1
            passed('publication-pane-retains-hold-quiet-roster-publish-and-next-phase-revival-notice')
            hp.get_by_role('button',name='Xóa bộ lọc',exact=True).click()
            expect(hp.locator('.room-channel-header')).to_contain_text('Đêm 1')
            expect(hp.get_by_role('button',name='Chờ công bố (1)',exact=True)).to_be_visible()
            hp.screenshot(path=str(out/'screenshots/player-board-desktop.png'))
            hp.route('**/game/players',lambda route:route.fulfill(status=503,content_type='application/json',body='{"detail":"Bảng tạm không tải được"}'))
            hp.get_by_role('button',name='Tải lại bảng',exact=True).click();expect(hp.get_by_role('alert')).to_contain_text('Bảng tạm không tải được');expect(hp.locator('.board-player')).to_have_count(0)
            hp.unroute('**/game/players');hp.get_by_role('button',name='Tải lại bảng',exact=True).click();expect(hp.locator('.board-player')).to_have_count(30)
            passed('board-fetch-error-clears-stale-private-rows-and-explicit-refresh-recovers')
            hp.get_by_label('Tìm người chơi',exact=True).fill('02');hp.get_by_role('button',name='Thao tác',exact=True).click()
            drawer.get_by_role('button',name='Kick…',exact=True).click()
            kick=hp.locator('.confirmation-dialog[open]');expect(kick).to_contain_text('Kick '+names[2])
            assert hp.locator('dialog[open]').count()==1
            expect(kick.get_by_role('button',name='Tiếp tục',exact=True)).to_be_disabled()
            kick.get_by_role('button',name='Hủy',exact=True).click()
            assert len(roster(host))==30
            passed('kick-from-drawer-opens-one-confirmation-for-correct-player-and-cancel-keeps-seat')
            # Ended games remain read-only; footer navigation still works and no idle board polling remains in Chat.
            command(host,base+'/game/finish',result_label='UX6 drawer hoàn tất',result_reason='Kiểm tra bảng và drawer')
            hp.get_by_label('Tìm người chơi',exact=True).fill('01');hp.get_by_role('button',name='Thao tác',exact=True).click()
            expect(drawer.get_by_text('Ván đã kết thúc; bảng chỉ đọc.',exact=True)).to_be_visible();assert not drawer.get_by_role('button',name='Giết',exact=True).count()
            drawer.get_by_role('button',name='Ghi chú',exact=True).click();assert not hp.locator('#player-note').count()
            drawer.get_by_role('button',name='Công bố',exact=True).click();expect(drawer.get_by_text('Ván đã kết thúc; phần công bố chỉ đọc.',exact=True)).to_be_visible()
            drawer.get_by_role('button',name='Đóng',exact=True).click();hp.get_by_role('button',name='Chat',exact=True).click();hp.locator('.u3-timeline').wait_for()
            end_count=sum(url.split('?')[0].endswith('/game/players') for url in urls['host']);hp.wait_for_timeout(5600)
            assert sum(url.split('?')[0].endswith('/game/players') for url in urls['host'])==end_count
            passed('finished-drawer-readonly-and-closing-board-stops-private-polling')
            assert not errors,errors;browser.close()
        (out/'players-results.json').write_text(json.dumps({'scope':'UX6.2 Chromium desktop/320/390 with real PostgreSQL14/HTTP/WebSocket; 30 players','checks':checks,'page_errors':errors},ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({'ux6_player_checks_passed':len(checks),'page_errors':errors}),flush=True)
    finally:
        if rid:
            with psycopg.connect(os.environ['DATABASE_URL'].replace('postgresql+psycopg://','postgresql://')) as db:
                db.execute('DELETE FROM rooms WHERE id=%s',(rid,))
                for uid in ids:db.execute('DELETE FROM users WHERE id=%s',(uid,))
        for actor in actors:actor.close()


if __name__=='__main__':main()
