"""UX5.4–5: role turn badges, own-role workspace, scoped request drafts and replies."""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import psycopg
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
API = 'http://127.0.0.1:8026'; WEB = 'http://127.0.0.1:4176'


def main():
    parsed = urlsplit(os.environ.get('DATABASE_URL', ''))
    if parsed.hostname not in ('127.0.0.1', 'localhost') or parsed.port != 55432 or parsed.path != '/ma_soi_ux2':
        raise SystemExit('Use disposable ma_soi_ux2 at localhost:55432 only')
    actors = [httpx.Client(base_url=API, trust_env=False, timeout=20) for _ in range(5)]
    host, *others = actors
    ids, checks, errors = [], [], []; rid = None
    out = ROOT / 'docs/ux-5'; (out / 'screenshots').mkdir(parents=True, exist_ok=True)
    def post(actor, path, **body):
        response = actor.post(path, json=body, headers={'Origin': WEB})
        assert response.status_code in (200, 201), (path, response.status_code, response.text[:300]); return response.json()
    def command(actor, path, **body): return post(actor, path, client_request_id=str(uuid4()), **body)
    def passed(case): checks.append({'case': case, 'result': 'pass'}); print('UX5 player passed: ' + case, flush=True)
    try:
        for i, actor in enumerate(actors): ids.append(post(actor, '/api/auth/guest', display_name=f'Người thử Role riêng {i}')['id'])
        room = post(host, '/api/rooms', name='Role của tôi UX5', seat_limit=3); rid = room['id']; base = '/api/rooms/' + rid
        for actor in actors[1:4]: post(actor, '/api/rooms/join', code=room['code'], accept_postgame_transcript=True)
        night = post(host, base + '/roles', name='Tiên Tri đêm UX5', description='Toàn bộ điều kiện được ghi ở đây.\nChỉ yêu cầu ban đêm, không tự tác động gameplay. <b>văn bản</b> 🐺',
            faction_label='Làng', seer_result='Thiện', role_kind='active', request_phases=['night'], team_chat_label='Làng', host_contact={'can_initiate':True,'initiate_phases':['day','night'],'reply_allowed':True})
        passive = post(host, base + '/roles', name='Dân bị động UX5', description='Không chủ động yêu cầu. Có thể trả lời quản trò.', faction_label='Làng', seer_result='Thiện', role_kind='passive')
        active = post(host, base + '/roles', name='Người đoán UX5', description='Yêu cầu không theo mẫu mục tiêu.', faction_label='Trung lập', seer_result='Không rõ', role_kind='active', request_phases=['day','night'])
        cat = base.replace('/api/rooms/', '/api/v2/rooms/') + '/channels'
        def dm(actor): return next(item for item in actor.get(cat).json()['channels'] if item['kind']=='moderator_dm')
        def timeline(actor, channel):
            response=actor.get(cat+'/'+channel['id']+'/timeline',params={'limit':50}); assert response.status_code==200,response.text; return response.json()['items']
        def request_count(): return len(host.get(base+'/role-requests').json()['requests'])
        def advance():
            current=host.get(base).json()
            command(host,base+'/game/advance',expected_phase_type=current['phase_type'],expected_round_number=current['round_number'])
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path='/root/.cache/ms-playwright/chromium-1091/chrome-linux/chrome', args=['--no-sandbox','--disable-dev-shm-usage'])
            pages={}; traffic={}; frames={}
            def page_for(actor,uid):
                context=browser.new_context(viewport={'width':1440,'height':900})
                context.add_cookies([{'name':'ma_soi_session','value':actor.cookies['ma_soi_session'],'url':WEB,'httpOnly':True}])
                context.add_init_script("localStorage.setItem('ma-soi-active-room',"+json.dumps(rid)+')')
                page=context.new_page();page.set_default_timeout(15000);page.on('pageerror',lambda error:errors.append(str(error)))
                traffic[uid]=[];frames[uid]=[]
                page.on('request',lambda request:traffic[uid].append(request.url))
                def socket_open(socket):
                    socket.on('framereceived',lambda data:frames[uid].append(data) if json.loads(data).get('type')=='invalidation' else None)
                page.on('websocket',socket_open);page.goto(WEB+'/#chat/general');page.locator('#chat-text').wait_for();return page
            for actor,uid in zip(actors[1:4],ids[1:4]):
                pages[uid]=page_for(actor,uid);pages[uid].locator('#chat-text').fill('Nháp chat chung '+uid)
            response=host.patch(base+'/settings',json={'name':room['name'],'seat_limit':3,'registration_open':False},headers={'Origin':WEB});assert response.status_code==200
            started=post(host,base+'/roles/draft/start',candidate_role_ids=[night['id'],passive['id'],active['id']])
            first,second,third=started['host_turns'];aid,bid,cid=[turn['user_id'] for turn in (first,second,third)]
            by_id=dict(zip(ids,actors));a,b,c=[by_id[uid] for uid in (aid,bid,cid)];ap,bp,cp=[pages[uid] for uid in (aid,bid,cid)]
            expect(ap.locator('.room-role-turn-banner')).to_be_visible();expect(bp.locator('.room-role-turn-banner')).to_have_count(0)
            assert ap.url.endswith('#chat/general') and bp.url.endswith('#chat/general')
            expect(ap.locator('#chat-text')).to_have_value('Nháp chat chung '+aid)
            ap.route('**/roles/draft/status',lambda route:route.fulfill(status=503,content_type='application/json',body='{"detail":"Thử mất kết nối lượt chọn"}'))
            with ap.expect_response(lambda response:response.url.endswith('/roles/draft/status') and response.status==503):
                ap.reload()
            expect(ap.locator('.room-role-turn-banner')).to_have_count(0)
            assert ap.url.endswith('#chat/general')
            ap.unroute('**/roles/draft/status');ap.reload()
            expect(ap.locator('.room-role-turn-banner')).to_be_visible()
            expect(ap.locator('#chat-text')).to_have_value('Nháp chat chung '+aid)
            passed('draft-status-error-hides-stale-turn-badge-recovery-preserves-chat-route-and-draft')
            ap.screenshot(path=str(out/'screenshots/turn-in-chat-desktop.png'))
            ap.get_by_role('button',name='Mở chọn role',exact=True).click();ap.wait_for_url('**/#role/mine')
            expect(ap.locator('.draft-offers .role-card')).to_have_count(3)
            ap.locator('.draft-offers .role-card').filter(has=ap.get_by_text(night['name'],exact=True)).get_by_role('button',name='Chọn role này',exact=True).click()
            expect(ap.locator('.player-role-card h3')).to_have_text(night['name'])
            expect(bp.locator('.room-role-turn-banner')).to_be_visible();expect(ap.locator('.room-role-turn-dot')).to_have_count(0)
            assert bp.url.endswith('#chat/general')
            passed('turn-arrives-in-chat-without-auto-navigation-and-own-role-appears-after-choice')
            bp.get_by_role('button',name='Mở chọn role',exact=True).click()
            bp.locator('.draft-offers .role-card').filter(has=bp.get_by_text(passive['name'],exact=True)).get_by_role('button',name='Chọn role này',exact=True).click()
            expect(cp.locator('.room-role-turn-banner')).to_be_visible()
            cp.get_by_role('button',name='Mở chọn role',exact=True).click();expect(cp.locator('.draft-offers .role-card')).to_have_count(1)
            cp.get_by_role('button',name='Chọn role này',exact=True).click()
            expect(cp.locator('.player-role-card h3')).to_have_text(active['name'])
            ap.get_by_role('button',name='Chat',exact=True).click();expect(ap.locator('#chat-text')).to_have_value('Nháp chat chung '+aid)
            ap.get_by_role('button',name='Role',exact=True).click()
            expect(ap.locator('.player-role-card .player-role-description')).to_have_text(night['description'])
            assert ap.locator('.player-role-description b').count()==0
            expect(ap.locator('.player-role-card')).to_contain_text('Tiên tri soi ra')
            assert passive['name'] not in ap.locator('.player-role-card').inner_text()
            ap.get_by_role('link',name='Xem danh mục mọi role',exact=True).click();expect(ap.locator('.role-library-row')).to_have_count(3)
            ap.get_by_role('button',name='Chi tiết '+passive['name'],exact=True).click();expect(ap.locator('.role-detail-description')).to_have_text(passive['description']);ap.keyboard.press('Escape')
            assert a.get(base+'/roles/assignments').status_code==403
            passed('own-role-and-public-catalog-are-separate-chat-draft-survives-tabs-no-assignment-leak')
            post(host,base+'/game/start')
            ap.get_by_role('button',name='Role',exact=True).click();expect(ap.get_by_role('button',name='Yêu cầu dùng role…',exact=True)).to_be_disabled()
            expect(ap.locator('.player-role-request-state')).to_contain_text('pha này')
            bp.get_by_role('button',name='Role',exact=True).click();expect(bp.locator('.player-role-request-state')).to_contain_text('bị động')
            assert a.post(base+'/role-requests',json={'client_request_id':str(uuid4()),'text':'Sai pha'},headers={'Origin':WEB}).status_code==403
            assert b.post(base+'/role-requests',json={'client_request_id':str(uuid4()),'text':'Bị động'},headers={'Origin':WEB}).status_code==403
            passed('day-and-passive-gates-use-server-context-and-direct-api-stays-forbidden')
            advance();expect(ap.get_by_role('button',name='Yêu cầu dùng role…',exact=True)).to_be_enabled()
            ap.screenshot(path=str(out/'screenshots/my-role-desktop.png'))
            ap.get_by_role('button',name='Yêu cầu dùng role…',exact=True).click()
            modal=ap.locator('.role-request-dialog');expect(ap.locator('#role-request-text')).to_be_focused()
            draft='Nháp yêu cầu từ Role giữ qua DM và reload 🐺'
            ap.locator('#role-request-text').fill(draft)
            for width in (390,320):
                ap.set_viewport_size({'width':width,'height':844});assert not modal.evaluate('(e)=>e.scrollWidth>e.clientWidth')
                expect(modal.get_by_role('button',name='Gửi yêu cầu',exact=True)).to_be_in_viewport()
                ap.screenshot(path=str(out/f'screenshots/role-request-{width}.png'))
            modal.get_by_role('button',name='Gửi yêu cầu',exact=True).focus();ap.keyboard.press('Tab')
            expect(modal.get_by_role('button',name='Đóng yêu cầu role',exact=True)).to_be_focused()
            ap.keyboard.press('Escape');expect(ap.get_by_role('button',name='Yêu cầu dùng role…',exact=True)).to_be_focused()
            ap.set_viewport_size({'width':1440,'height':900})
            ap.get_by_role('link',name='Chat riêng với quản trò',exact=True).click();ap.locator('#chat-text').wait_for();ap.locator('#chat-text').fill('Nháp DM độc lập')
            ap.get_by_role('button',name='Yêu cầu dùng role…',exact=True).click();expect(ap.locator('#role-request-text')).to_have_value(draft)
            ap.reload();ap.get_by_role('button',name='Yêu cầu dùng role…',exact=True).click();expect(ap.locator('#role-request-text')).to_have_value(draft)
            ap.keyboard.press('Escape');ap.get_by_role('button',name='Role',exact=True).click()
            ap.get_by_role('button',name='Yêu cầu dùng role…',exact=True).click();expect(ap.locator('#role-request-text')).to_have_value(draft)
            passed('request-popup-shares-draft-between-role-dm-reload-and-fits-320-390-with-focus-trap')
            # Observe the third player's catalog and realtime traffic while a private request is created/reviewed.
            cp.get_by_role('button',name='Chat',exact=True).click();cp.locator('.u3-timeline').wait_for()
            expect(cp.locator('.room-channel-header')).to_contain_text('Đêm 1')
            observer_catalog=c.get(cat).json();observer_frames=len(frames[cid])
            first_text='Xác nhận đoán 2 người <img src=x onerror=alert(1)> 👨‍👩‍👧‍👦'
            ap.locator('#role-request-text').fill(first_text);modal.get_by_role('button',name='Gửi yêu cầu',exact=True).click()
            ap.wait_for_url('**/#chat/dm');first_card=ap.locator('.u3-request').filter(has_text=first_text);expect(first_card).to_have_count(1)
            expect(ap.locator('#chat-text')).to_have_value('Nháp DM độc lập')
            saved=host.get(base+'/role-requests').json()['requests'][0];assert saved['text']==first_text
            assert first_card.get_attribute('data-item-key')=='role_request:'+saved['id']
            assert not first_card.locator('img').count()
            def gameplay():return [{key:value for key,value in item.items() if key!='pending_request_count'} for item in host.get(base+'/game/players').json()]
            before=gameplay()
            command(host,base+'/role-requests/'+saved['id']+'/review',status='accepted',reply_text='Kết quả đã xác nhận: hai người',linked_event_ids=[])
            expect(first_card).to_contain_text('Kết quả đã xác nhận: hai người')
            assert gameplay()==before
            assert not any(first_text in item.get('text','') for item in timeline(c,dm(c)))
            assert a.get(cat+'/'+dm(c)['id']+'/timeline').status_code==404
            assert c.get(cat).json()==observer_catalog and len(frames[cid])==observer_frames
            passed('role-form-sends-one-canonical-request-to-own-dm-reply-updates-it-without-gameplay-or-observer-signal')
            # A lost ACK is retried with the same request ID from the Role entry after reload.
            ap.get_by_role('button',name='Role',exact=True).click();ap.get_by_role('button',name='Yêu cầu dùng role…',exact=True).click()
            second_text='Yêu cầu thứ hai bị mất phản hồi'
            ap.locator('#role-request-text').fill(second_text);sent_ids=[]
            def lose_ack(route):
                sent_ids.append(route.request.post_data_json['client_request_id']);response=route.fetch();assert response.status==200;route.abort()
            ap.route('**/role-requests',lose_ack);modal.get_by_role('button',name='Gửi yêu cầu',exact=True).click()
            expect(modal.get_by_role('alert')).to_be_visible();assert request_count()==2
            ap.reload();ap.get_by_role('button',name='Yêu cầu dùng role…',exact=True).click();expect(ap.locator('#role-request-text')).to_have_value(second_text)
            ap.unroute('**/role-requests',lose_ack)
            ap.on('request',lambda request:sent_ids.append(request.post_data_json['client_request_id']) if request.method=='POST' and request.url.endswith('/role-requests') else None)
            modal.get_by_role('button',name='Gửi yêu cầu',exact=True).click();ap.wait_for_url('**/#chat/dm')
            assert request_count()==2 and sent_ids[0]==sent_ids[-1]
            expect(ap.locator('.u3-request').filter(has_text=second_text)).to_have_count(1)
            passed('lost-ack-from-role-entry-reuses-request-id-after-reload-without-an-extra-source')
            # Stale client permission cannot submit after a moderator changes the effective role.
            ap.get_by_role('button',name='Role',exact=True).click();ap.get_by_role('button',name='Yêu cầu dùng role…',exact=True).click()
            ap.locator('#role-request-text').fill('Nháp giữ khi quản trò đổi role')
            allowed=a.get(base+'/role-requests/context').json()
            ap.route('**/role-requests/context',lambda route:route.fulfill(status=200,content_type='application/json',body=json.dumps(allowed)))
            command(host,base+'/game/players/'+aid+'/actions',action='change_role',role_id=passive['id'])
            modal.get_by_role('button',name='Gửi yêu cầu',exact=True).click();expect(modal.get_by_role('alert')).to_contain_text('bị động')
            assert request_count()==2
            ap.unroute('**/role-requests/context');expect(ap.locator('#role-request-text')).to_be_disabled(timeout=12000)
            expect(ap.locator('#role-request-text')).to_have_value('Nháp giữ khi quản trò đổi role')
            ap.keyboard.press('Escape');expect(ap.locator('.player-role-card h3')).to_have_text(passive['name'])
            expect(ap.get_by_role('button',name='Yêu cầu dùng role…',exact=True)).to_be_disabled()
            passed('host-role-change-updates-card-and-stale-allowed-form-is-rejected-by-server-with-draft-intact')
            ap.set_viewport_size({'width':390,'height':844});ap.screenshot(path=str(out/'screenshots/my-role-390.png'))
            command(host,base+'/game/finish',result_label='Hoàn tất UX5',result_reason='Kiểm tra Role và yêu cầu')
            expect(ap.locator('.player-role-request-state')).to_contain_text('Ván đã kết thúc')
            expect(ap.get_by_role('button',name='Yêu cầu dùng role…',exact=True)).to_be_disabled()
            assert not ap.locator('.room-role-turn-dot').count()
            assert not any(url.split('?')[0].endswith('/roles/assignments') for url in traffic[aid])
            assert actors[4].get(base+'/roles/my-assignment').status_code==403
            passed('postgame-request-disabled-and-player-never-fetches-all-assignments')
            assert not errors,errors;browser.close()
        (out/'player-role-results.json').write_text(json.dumps({'scope':'UX5.4–5 real draft and game in Chromium desktop/320/390, HTTP/WebSocket/PostgreSQL14, three player contexts','checks':checks,'page_errors':errors},ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({'ux5_player_checks_passed':len(checks),'page_errors':errors}),flush=True)
    finally:
        if rid:
            with psycopg.connect(os.environ['DATABASE_URL'].replace('postgresql+psycopg://','postgresql://')) as db:
                db.execute('DELETE FROM rooms WHERE id=%s',(rid,))
                for uid in ids:db.execute('DELETE FROM users WHERE id=%s',(uid,))
        for actor in actors:actor.close()


if __name__=='__main__':main()
