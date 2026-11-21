"""UX6.5/6.6 player management, postgame access, transcript races and lobby series."""
import json
import os
from pathlib import Path
from urllib.parse import quote, urlsplit
from uuid import uuid4

import httpx
import psycopg
from playwright.sync_api import sync_playwright, expect, Error as PlaywrightError

ROOT=Path(__file__).resolve().parents[1];API='http://127.0.0.1:8026';WEB='http://127.0.0.1:4176'


def main():
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('127.0.0.1','localhost') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':raise SystemExit('Use disposable ma_soi_ux2 at localhost:55432 only')
    actors=[httpx.Client(base_url=API,trust_env=False,timeout=20) for _ in range(5)];host,a,b,former,outsider=actors
    ids=[];room_ids=[];checks=[];errors=[];out=ROOT/'docs/ux-6';(out/'screenshots').mkdir(parents=True,exist_ok=True)
    def post(actor,path,**body):
        response=actor.post(path,json=body or None,headers={'Origin':WEB});assert response.status_code in (200,201,204),(path,response.status_code,response.text[:300]);return response.json() if response.content else None
    def command(actor,path,**body):return post(actor,path,client_request_id=str(uuid4()),**body)
    def passed(case):checks.append({'case':case,'result':'pass'});print('UX6 lifecycle passed: '+case,flush=True)
    def close_registration(path):
        response=host.patch(path+'/settings',json={'name':'Vòng đời UX6','seat_limit':3,'registration_open':False},headers={'Origin':WEB});assert response.status_code==200
    def start(path):close_registration(path);post(host,path+'/roles/distribute-random');command(host,path+'/game/start')
    def finish(path,label):command(host,path+'/game/finish',result_label=label,result_reason='Quản trò tự chốt kết quả kiểm thử.')
    try:
        for actor,name in zip(actors,['Quản trò vòng đời','An vòng đời','Bình vòng đời','Người đã rời','Người ngoài']):ids.append(post(actor,'/api/auth/guest',display_name=name)['id'])
        room=post(host,'/api/rooms',name='Vòng đời UX6',seat_limit=3);rid=room['id'];room_ids.append(rid);base='/api/rooms/'+rid;v2=base.replace('/api/rooms/','/api/v2/rooms/')
        for actor in (a,b,former):post(actor,'/api/rooms/join',code=room['code'],accept_postgame_transcript=True)
        for name,faction,team in [('Sói vòng đời','Sói','Đội kín vòng đời'),('Dân vòng đời','Làng',None)]:
            post(host,base+'/roles',name=name,description='Mô tả đầy đủ, quản trò xét.',faction_label=faction,seer_result=faction,team_chat_label=team,quantity=1,role_kind='active',request_phases=['day','night'],host_contact={'can_initiate':True,'initiate_phases':['day','night']})
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path='/root/.cache/ms-playwright/chromium-1091/chrome-linux/chrome',args=['--no-sandbox','--disable-dev-shm-usage'])
            urls={}
            def page_for(actor,key,path='#management/room'):
                context=browser.new_context(viewport={'width':1440,'height':900},accept_downloads=True);context.add_cookies([{'name':'ma_soi_session','value':actor.cookies['ma_soi_session'],'url':WEB,'httpOnly':True}]);context.add_init_script("if(!localStorage.getItem('ma-soi-active-room'))localStorage.setItem('ma-soi-active-room',"+json.dumps(rid)+')')
                page=context.new_page();page.set_default_timeout(15000);page.on('pageerror',lambda error:errors.append(str(error)));urls[key]=[];page.on('request',lambda req:urls[key].append(req.url));page.goto(WEB+'/'+path);page.locator('.room-live-state[data-state=live]').wait_for();return page
            hp=page_for(host,'host');ap=page_for(a,'a');bp=page_for(b,'b');fp=page_for(former,'former')
            sidebar=lambda page:page.locator('.room-sidebar')
            assert sidebar(ap).locator('.room-entry-name').all_text_contents()==['Thông tin phòng','Hướng dẫn']
            sidebar(ap).get_by_role('button',name='Hướng dẫn',exact=True).click();expect(ap.get_by_role('heading',name='Hướng dẫn trong phòng',exact=True)).to_be_visible();ap.reload();expect(ap.get_by_role('heading',name='Hướng dẫn trong phòng',exact=True)).to_be_visible()
            ap.go_back();expect(ap.get_by_role('heading',name='Thông tin phòng',exact=True,level=2)).to_be_visible();ap.go_forward();expect(ap.get_by_role('heading',name='Hướng dẫn trong phòng',exact=True)).to_be_visible()
            for route,target in [('#management/game','#management/room'),('#management/players','#management/room'),('#management/settings','#management/room'),('#management/members','#management/room'),('#management/history','#management/room')]:
                ap.evaluate('hash=>location.hash=hash',route);ap.wait_for_url('**/'+target);assert not ap.locator('.game-controls,#settings-name,.board-player').count()
            assert not any('/game/players' in url or '/game/events/scheduled' in url for url in urls['a'])
            passed('player-management-has-info-help-only-reload-back-forward-and-host-deep-links-normalize-without-private-fetch')
            fp.get_by_role('button',name='Rời phòng',exact=True).click();fp.wait_for_url('**/#home');assert former.get(base).status_code==403 and former.get(base+'/transcript').status_code==403
            passed('pregame-self-leave-releases-seat-and-revokes-live-room-access')
            for actor in (a,outsider):
                assert actor.patch(base+'/settings',json={'name':'Không được','seat_limit':3,'registration_open':False},headers={'Origin':WEB}).status_code==403
                assert actor.get(base+'/game/players').status_code==403
                assert actor.get(base+'/game/events/scheduled').status_code==403
                assert actor.post(base+'/game/next',headers={'Origin':WEB}).status_code==403
            passed('player-outsider-cannot-use-host-settings-player-board-schedules-or-new-game-api')
            close_registration(base);post(host,base+'/roles/distribute-random')
            ap.evaluate("location.hash='#management/room'");expect(ap.get_by_text('Không thể tự rời khi đã bắt đầu chuẩn bị role hoặc đang chơi.',exact=False)).to_be_visible();assert not ap.get_by_role('button',name='Rời phòng',exact=True).count();assert a.post(base+'/leave',headers={'Origin':WEB}).status_code==409
            command(host,base+'/game/start');expect(ap.locator('.room-phase')).to_contain_text('Ngày 0');ap.evaluate("location.hash='#management/game'");ap.wait_for_url('**/#management/room')
            command(a,base+'/chat/messages',channel='common',text='Chat chung ván một 🐺')
            command(host,base+f'/game/players/{ids[1]}/private-messages',text='Bí mật DM chỉ công bố sau trận')
            board=host.get(base+'/game/players').json();wolf_id=next(item['user_id'] for item in board if item['role']['team_chat_label']=='Đội kín vòng đời');wolf=actors[ids.index(wolf_id)]
            command(host,base+'/game/advance',expected_phase_type='day',expected_round_number=0);command(wolf,base+'/chat/messages',channel='team',text='Bí mật đội sau trận mới mở')
            for index in range(55):command(host,base+f'/game/players/{ids[1]}/actions',action='note',text=f'Ghi chú {index:02d} <b>văn bản</b>')
            assert a.get(base+'/transcript').status_code==409 and outsider.get(base+'/transcript/export?format=json').status_code==403
            passed('assigned-and-playing-player-cannot-self-leave-or-open-host-controls-full-transcript-stays-locked')
            ap.evaluate("location.hash='#chat/dm'");ap.locator('#chat-text').fill('Nháp cuối ván một')
            stale_catalog=a.get(v2+'/channels').json();stale_context=a.get(base+'/chat/context').json()
            ap.route('**'+v2+'/channels',lambda route:route.fulfill(json=stale_catalog));ap.route('**'+base+'/chat/context',lambda route:route.fulfill(json=stale_context))
            finish(base,'Làng thắng ván một');expect(ap.locator('.room-phase')).to_contain_text('Đã kết thúc');expect(ap.locator('#chat-text')).to_have_count(0);expect(ap.locator('.u3-message-tools')).to_have_count(0)
            for channel in stale_catalog['channels']:
                if channel['kind']=='common':assert a.post(v2+'/channels/'+channel['id']+'/messages',json={'client_request_id':str(uuid4()),'text':'Không được gửi sau trận'},headers={'Origin':WEB}).status_code in (403,409)
            ap.unroute('**'+v2+'/channels');ap.unroute('**'+base+'/chat/context');ap.reload()
            passed('finish-immediately-locks-composer-edit-reaction-even-with-stale-playing-capabilities-and-server-denies-writes')
            fp.reload();fp.locator('.room-switcher .room-tab').first.click();fp.locator('.room-topbar').wait_for();fp.evaluate("location.hash='#chat/team/"+quote('Đội kín vòng đời')+"'");expect(fp.get_by_text('Bí mật đội sau trận mới mở',exact=True).first).to_be_visible()
            fp.evaluate("location.hash='#chat/dm/"+ids[1]+"'");expect(fp.get_by_text('Bí mật DM chỉ công bố sau trận',exact=True).first).to_be_visible();assert not fp.locator('#chat-text').count()
            assert former.get(base+'/transcript').status_code==200 and outsider.get(base+'/transcript').status_code==403
            passed('former-consenting-member-regains-full-postgame-team-and-DM-read-access-outsider-remains-denied')
            ap.get_by_role('button',name='Quản lý',exact=True).click();ap.wait_for_url('**/#management/game');expect(ap.get_by_role('heading',name='Làng thắng ván một',exact=True)).to_be_visible()
            assert sidebar(ap).locator('.room-entry-name').all_text_contents()==['Thông tin phòng','Hướng dẫn','Kết quả & ván mới','Nhật ký']
            ap.get_by_role('button',name='Xem nhật ký sau trận',exact=True).click();expect(ap.locator('.transcript-item')).to_have_count(50)
            ap.get_by_label('Loại sự kiện',exact=True).select_option('chat');expect(ap.locator('.transcript-item')).to_have_count(2)
            with ap.expect_download() as download_info:ap.get_by_role('link',name='Tải JSON',exact=True).click()
            exported=json.loads(Path(download_info.value.path()).read_text());assert 'Bí mật đội sau trận mới mở' in json.dumps(exported,ensure_ascii=False)
            with ap.expect_download() as download_info:ap.get_by_role('link',name='Tải CSV',exact=True).click()
            assert 'Bí mật đội sau trận mới mở' in Path(download_info.value.path()).read_text()
            passed('finished-management-opens-results-and-history-exports-filtered-private-chat-as-JSON-and-CSV')
            ap.get_by_label('Loại sự kiện',exact=True).select_option('all');expect(ap.locator('.transcript-item')).to_have_count(50)
            held=[]
            def hold_more(route):
                if 'after_sequence=' in route.request.url:held.append((route,route.fetch()))
                else:route.continue_()
            ap.route('**/transcript?**',hold_more);ap.get_by_role('button',name='Tải thêm sự kiện',exact=True).click()
            for _ in range(40):
                if held:break
                ap.wait_for_timeout(100)
            assert held;ap.get_by_label('Loại sự kiện',exact=True).select_option('chat');expect(ap.locator('.transcript-item')).to_have_count(2)
            for route,response in held:
                try:route.fulfill(response=response)
                except PlaywrightError as error:
                    assert any(text in str(error) for text in ['Invalid','closed','handled','interception']),str(error)
            ap.unroute('**/transcript?**',hold_more);expect(ap.locator('.transcript-item')).to_have_count(2);assert not ap.locator('.transcript-item').filter(has_text='Ghi chú 54').count()
            passed('late-load-more-response-cannot-mix-previous-category-into-new-transcript-filter')
            def fail_transcript(route):route.fulfill(status=503,json={'detail':'Lỗi tải nhật ký giả lập'})
            ap.route('**/transcript?**',fail_transcript);ap.get_by_label('Loại sự kiện',exact=True).select_option('all');expect(ap.get_by_role('alert')).to_contain_text('Lỗi tải nhật ký');expect(ap.get_by_text('Chưa tải được nhật ký',exact=True)).to_be_visible()
            ap.unroute('**/transcript?**',fail_transcript);ap.get_by_role('button',name='Tải lại nhật ký',exact=True).click();expect(ap.locator('.transcript-item')).to_have_count(50)
            assert not ap.locator('.transcript-item b').count();ap.get_by_role('button',name='Tải thêm sự kiện',exact=True).click();expect(ap.locator('.transcript-item')).to_have_count(host.get(base+'/transcript?limit=1').json()['total'])
            passed('history-error-has-explicit-retry-pagination-restores-and-HTML-is-text')
            hp.evaluate("location.hash='#management/game'");hp.get_by_role('button',name='Bắt đầu trận mới trong sảnh',exact=True).click();confirm=hp.locator('.confirmation-dialog[open]');expect(confirm).to_contain_text('Ván cũ và nhật ký');confirm.get_by_role('button',name='Bắt đầu ván mới',exact=True).click();expect(hp.locator('#chat-text')).to_be_visible()
            second=host.get(base).json()['next_room_id'];room_ids.append(second);second_base='/api/rooms/'+second
            assert post(host,base+'/game/next')['id']==second
            assert host.get(second_base).json()['code']==room['code']
            assert host.post('/api/rooms',json={'name':'Không được tạo thêm','seat_limit':2},headers={'Origin':WEB}).status_code==409
            ap.evaluate("location.hash='#management/game'");ap.get_by_role('button',name='Vào ván hiện tại',exact=True).click();expect(ap.locator('#chat-text')).to_have_value('');assert ap.evaluate("localStorage.getItem('ma-soi-active-room')")==second
            assert 'Bí mật DM chỉ công bố sau trận' not in ap.locator('.u3-timeline').inner_text()
            passed('confirmed-next-game-preserves-old-transcript-reuses-invite-is-idempotent-and-new-round-does-not-copy-chat-draft')
            start(second_base);finish(second_base,'Sói thắng ván hai');third=post(host,second_base+'/game/next');room_ids.append(third['id']);third_base='/api/rooms/'+third['id']
            expect(ap.locator('.room-phase')).to_contain_text('Đã kết thúc');ap.evaluate("location.hash='#management/history'");expect(ap.get_by_label('Ván đang xem',exact=True).locator('option')).to_have_count(3,timeout=15000)
            ap.get_by_label('Ván đang xem',exact=True).select_option(rid);expect(ap.locator('.transcript-header')).to_contain_text('Làng thắng ván một');ap.get_by_label('Ván đang xem',exact=True).select_option(second);expect(ap.locator('.transcript-header')).to_contain_text('Sói thắng ván hai');assert not ap.locator('.transcript-item').filter(has_text='Ghi chú 54').count()
            ap.reload();expect(ap.get_by_label('Ván đang xem',exact=True)).to_have_value(second)
            ap.get_by_label('Ván đang xem',exact=True).select_option(rid);expect(ap.locator('.transcript-item')).to_have_count(50)
            held=[];ap.route('**'+base+'/transcript?**',hold_more);ap.get_by_role('button',name='Tải thêm sự kiện',exact=True).click()
            for _ in range(40):
                if held:break
                ap.wait_for_timeout(100)
            assert held;ap.get_by_label('Ván đang xem',exact=True).select_option(second);expect(ap.locator('.transcript-header')).to_contain_text('Sói thắng ván hai')
            for route,response in held:
                try:route.fulfill(response=response)
                except PlaywrightError as error:assert any(text in str(error) for text in ['Invalid','closed','handled','interception']),str(error)
            ap.unroute('**'+base+'/transcript?**',hold_more);assert not ap.locator('.transcript-item').filter(has_text='Ghi chú 54').count()
            passed('late-history-page-from-old-round-cannot-enter-new-round-after-picker-navigation')
            ap.get_by_label('Ván đang xem',exact=True).select_option(rid);expect(ap.locator('.transcript-item')).to_have_count(50)
            for width,height in [(320,740),(390,844)]:
                ap.set_viewport_size({'width':width,'height':height});expect(ap.get_by_role('link',name='Tải JSON',exact=True)).to_be_in_viewport();assert ap.evaluate('document.documentElement.scrollWidth')<=width
                metrics=ap.locator('.transcript-list').evaluate('(node)=>({height:node.clientHeight,scroll:node.scrollHeight})');assert metrics['height']>100 and metrics['scroll']>metrics['height'],metrics
                ap.locator('.transcript-list').evaluate('(node)=>node.scrollTop=500');expect(ap.get_by_label('Loại sự kiện',exact=True)).to_be_in_viewport();ap.screenshot(path=str(out/f'screenshots/history-{width}.png'))
                ap.evaluate("location.hash='#management/game'");expect(ap.get_by_role('button',name='Vào ván hiện tại',exact=True)).to_be_visible();ap.screenshot(path=str(out/f'screenshots/result-{width}.png'));ap.evaluate("location.hash='#management/history'")
            ap.set_viewport_size({'width':1440,'height':900});expect(ap.locator('.transcript-item')).to_have_count(50);ap.screenshot(path=str(out/'screenshots/history-desktop.png'))
            passed('three-round-picker-keeps-old-results-on-reload-and-history-has-independent-scroll-export-and-filters-at-320-390')
            ap.evaluate("location.hash='#home'");expect(ap.locator('.room-series')).to_have_count(1);expect(ap.get_by_text('Lịch sử (2)',exact=True)).to_be_visible()
            if not ap.locator('.room-history-list button').first.is_visible():ap.locator('.room-history summary').click()
            ap.locator('.room-history-list button').first.click();expect(ap.locator('.transcript-header')).to_contain_text('Làng thắng ván một')
            passed('homepage-keeps-one-lobby-card-with-two-old-rounds-and-opens-history-in-three-tab-shell')
            ap.evaluate("location.hash='#management/game'");ap.get_by_role('button',name='Rời sảnh ván mới',exact=True).click();ap.wait_for_url('**/#home');assert a.get(third_base).status_code==403 and a.get(base+'/transcript').status_code==200
            another=post(a,'/api/rooms',name='Phòng riêng sau khi rời',seat_limit=2);room_ids.append(another['id'])
            assert a.post('/api/rooms/join',json={'code':third['code'],'accept_postgame_transcript':True},headers={'Origin':WEB}).status_code==409
            passed('leaving-successor-from-old-result-releases-only-current-seat-preserves-history-and-one-active-room-rule')
            bp.evaluate("location.hash='#management/history'");expect(bp.locator('.transcript-header')).to_contain_text('Làng thắng ván một');command(host,third_base+f'/players/{ids[2]}/kick',reason='Kiểm tra quyền giữa các ván')
            bp.evaluate("location.hash='#management/game'");expect(bp.get_by_role('button',name='Vào ván hiện tại',exact=True)).to_have_count(0,timeout=12000)
            assert b.get(third_base).status_code==403 and b.get(base+'/transcript').status_code==200
            bp.get_by_role('button',name='Xem nhật ký sau trận',exact=True).click();expect(bp.locator('.transcript-item')).not_to_have_count(0)
            assert outsider.get(base+'/transcript/export?format=csv').status_code==403 and not errors,errors
            passed('kick-from-new-lobby-removes-successor-access-while-old-consenting-history-stays-open-without-host-privileges')
            post(former,'/api/rooms/join',code=third['code'],accept_postgame_transcript=True)
            fp.evaluate('rid=>localStorage.setItem("ma-soi-active-room",rid)',third['id']);fp.reload();fp.locator('.room-topbar').wait_for()
            post(host,third_base+'/cancel');fp.wait_for_url('**/#home');expect(fp.get_by_role('alert')).to_contain_text('đóng sảnh')
            assert third['id'] not in [item['id'] for item in former.get('/api/rooms/mine').json()]
            passed('host-cancels-successor-lobby-live-player-returns-home-and-cancelled-lobby-is-not-a-history-card')
            browser.close()
        (out/'lifecycle-results.json').write_text(json.dumps({'scope':'UX6.5/6.6 real HTTP/WebSocket/PostgreSQL14, host/two players/former/outsider; three rounds and desktop/320/390','checks':checks,'page_errors':errors},ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({'ux6_lifecycle_checks_passed':len(checks),'page_errors':errors}),flush=True)
    finally:
        with psycopg.connect(os.environ['DATABASE_URL'].replace('postgresql+psycopg://','postgresql://')) as db:
            for room_id in reversed(room_ids):db.execute('DELETE FROM rooms WHERE id=%s',(room_id,))
            for uid in ids:db.execute('DELETE FROM users WHERE id=%s',(uid,))
        for actor in actors:actor.close()


if __name__=='__main__':main()
