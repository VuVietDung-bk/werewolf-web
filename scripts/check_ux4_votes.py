"""UX4 vote behavior in three Chromium sessions and a 30-player API fixture."""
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
    actors=[httpx.Client(base_url=API,trust_env=False,timeout=20) for _ in range(31)]
    host,a,b=actors[:3];ids=[];rid=None;checks=[];errors=[]
    def post(actor,path,**body):
        response=actor.post(path,json=body,headers={'Origin':WEB})
        assert response.status_code in (200,201),(path,response.status_code,response.text[:300])
        return response.json()
    def command(actor,path,**body):return post(actor,path,client_request_id=str(uuid4()),**body)
    def passed(case):checks.append(case);print('Vote check passed: '+case,flush=True)
    try:
        names=['Quản trò Vote','An <b>chỉ là chữ</b> 🌙','Bình với tên rất dài để thử bố cục của ứng viên và dòng phiếu']+[f'Người chơi thử {index}' for index in range(3,31)]
        for actor,name in zip(actors,names):ids.append(post(actor,'/api/auth/guest',display_name=name)['id'])
        room=post(host,'/api/rooms',name='Làng Vote 30 người',seat_limit=30);rid=room['id'];base='/api/rooms/'+rid;old=base+'/votes';v2=base.replace('/api/rooms/','/api/v2/rooms/')+'/votes'
        for actor in actors[1:]:post(actor,'/api/rooms/join',code=room['code'],accept_postgame_transcript=True)
        post(host,base+'/roles',name='Dân bị động',description='Không cần yêu cầu role để vote',quantity=30,faction_label='Làng',seer_result='Làng',role_kind='passive')
        response=host.patch(base+'/settings',json={'name':room['name'],'seat_limit':30,'registration_open':False},headers={'Origin':WEB});assert response.status_code==200
        post(host,base+'/roles/distribute-random');post(host,base+'/game/start')
        registry=base.replace('/api/rooms/','/api/v2/rooms/')+'/channels'
        channel=next(item for item in a.get(registry).json()['channels'] if item['kind']=='vote');url=registry+'/'+channel['id']
        out=ROOT/'docs/ux-4/screenshots';out.mkdir(parents=True,exist_ok=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path='/root/.cache/ms-playwright/chromium-1091/chrome-linux/chrome',args=['--no-sandbox','--disable-dev-shm-usage'])
            frames={}
            def page_for(actor,path='#chat/vote'):
                context=browser.new_context(viewport={'width':1440,'height':900})
                context.add_cookies([{'name':'ma_soi_session','value':actor.cookies['ma_soi_session'],'url':WEB,'httpOnly':True}])
                context.add_init_script("localStorage.setItem('ma-soi-active-room',"+json.dumps(rid)+')')
                page=context.new_page();page.set_default_timeout(15000);frames[page]=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                def socket_open(socket):
                    def receive(data):
                        try:frames[page].append(json.loads(data))
                        except (TypeError,ValueError):pass
                    socket.on('framereceived',receive)
                page.on('websocket',socket_open);page.goto(WEB+'/'+path)
                page.locator('.room-live-state[data-state=live]').wait_for();page.locator('.v4-vote-controls' if path=='#chat/vote' else '.u3-timeline').wait_for()
                return page
            hp,ap,bp=page_for(host),page_for(a),page_for(b,'#chat/general')
            def row(page,text):return page.locator('.u3-message').filter(has=page.locator('.u3-message-content > p').filter(has_text=text))
            def vote_link(page):return page.locator('.room-sidebar button').filter(has=page.locator('.room-entry-name').get_by_text('Vote',exact=True))
            def open_round(mode='secret',seconds='0'):
                hp.get_by_role('button',name='Mở vòng vote…',exact=True).click()
                dialog=hp.locator('.vote-tool-dialog[open]')
                expect(dialog.get_by_label('Chế độ phiếu',exact=True)).to_have_value('secret')
                dialog.get_by_label('Chế độ phiếu',exact=True).select_option(mode)
                dialog.get_by_label('Tự đóng sau',exact=True).select_option(seconds)
                dialog.get_by_role('button',name='Mở vòng vote…',exact=True).click()
                confirm=hp.locator('.confirmation-dialog[open]')
                expect(confirm.get_by_text('Vote '+('công khai' if mode=='public' else 'bí mật')+'.',exact=False)).to_be_visible()
                confirm.get_by_role('button',name='Mở vòng vote',exact=True).click()
                expect(dialog).not_to_be_visible()
                return host.get(v2).json()['items'][0]['id']
            def commit(page,choice):
                page.get_by_label('Chọn người hoặc bỏ qua',exact=True).select_option(choice)
                page.get_by_role('button',name='Chốt phiếu',exact=True).click()
                expect(page.get_by_label('Chọn người hoặc bỏ qua',exact=True)).to_have_value('')
            def close_round():
                hp.get_by_role('button',name='Đóng vòng vote',exact=True).click()
                hp.locator('.confirmation-dialog[open]').get_by_role('button',name='Đóng vòng vote',exact=True).click()
                expect(hp.locator('.v4-vote-state').get_by_text('Đã đóng',exact=True)).to_be_visible()
            public=open_round('public')
            expect(ap.locator('.v4-vote-state')).to_contain_text('Công khai')
            assert ap.get_by_label('Chọn người hoặc bỏ qua',exact=True).locator('option').count()==32
            expect(vote_link(bp).get_by_label('Có tin mới',exact=True)).to_have_count(1)
            vote_link(bp).click();expect(vote_link(bp).get_by_label('Có tin mới',exact=True)).to_have_count(0)
            assert a.get(old+'/latest').status_code==426
            passed('host-mode-and-timer-confirm-30-candidates-public-label-and-legacy-upgrade-gate')
            before=a.get(base).json()['version'];sent=[]
            ap.on('request',lambda request:sent.append(request.post_data_json) if request.method=='POST' and request.url.endswith('/ballots') else None)
            ap.get_by_label('Chọn người hoặc bỏ qua',exact=True).select_option(ids[2]);ap.wait_for_timeout(300)
            assert not sent and a.get(base).json()['version']==before
            assert not any(item['source']['kind']=='vote_activity' and item['text'].startswith('vote ') for item in a.get(url+'/timeline',params={'round_id':public}).json()['items'])
            ap.get_by_role('button',name='Chốt phiếu',exact=True).click()
            expect(row(bp,'vote '+names[2])).to_have_count(1)
            assert bp.locator('.u3-message-content b,.u3-message-content script').count()==0
            assert len(sent)==1
            passed('selection-is-local-draft-until-explicit-commit-and-public-vote-is-live-safe-text')
            commit(ap,ids[1]);expect(row(bp,'vote '+names[1])).to_have_count(1)
            commit(bp,'skip');expect(row(ap,'bỏ qua')).to_have_count(1)
            ap.get_by_role('button',name='Rút phiếu',exact=True).click()
            expect(row(bp,'rút phiếu')).to_have_count(1)
            passed('public-change-skip-and-withdraw-append-separate-lines-with-server-owned-authors')
            # Losing an ACK must keep both the local draft and original command ID.
            request_ids=[]
            def lost_ack(route):
                request_ids.append(route.request.post_data_json['client_request_id'])
                response=route.fetch()
                if len(request_ids)==1:route.fulfill(status=503,content_type='application/json',body='{"detail":"Mất ACK phiếu giả lập"}')
                else:route.fulfill(response=response)
            ap.route('**/votes/*/ballots',lost_ack)
            before_count=len(a.get(url+'/timeline',params={'round_id':public}).json()['items'])
            ap.get_by_label('Chọn người hoặc bỏ qua',exact=True).select_option(ids[2]);ap.get_by_role('button',name='Chốt phiếu',exact=True).click()
            ap.get_by_role('alert').filter(has_text='Mất ACK phiếu giả lập').wait_for()
            ap.reload();expect(ap.get_by_label('Chọn người hoặc bỏ qua',exact=True)).to_have_value(ids[2])
            expect(ap.get_by_role('button',name='Chốt phiếu',exact=True)).to_be_enabled()
            ap.get_by_role('button',name='Chốt phiếu',exact=True).click();expect(ap.get_by_label('Chọn người hoặc bỏ qua',exact=True)).to_have_value('')
            assert len(request_ids)==2 and request_ids[0]==request_ids[1]
            assert len(a.get(url+'/timeline',params={'round_id':public}).json()['items'])==before_count+1
            ap.unroute('**/votes/*/ballots',lost_ack)
            passed('lost-ack-reload-retries-same-ballot-id-even-when-server-already-shows-that-choice')
            before_count=len(a.get(url+'/timeline',params={'round_id':public}).json()['items'])
            commit(ap,ids[1]);commit(ap,ids[2])
            assert len(a.get(url+'/timeline',params={'round_id':public}).json()['items'])==before_count+2
            passed('returning-to-a-previous-choice-is-a-new-intent-not-a-stale-command-replay')
            ap.screenshot(path=str(out/'vote-public-desktop.png'))
            hp.get_by_role('button',name='Tổng hợp / Quyết định…',exact=True).click()
            review=hp.locator('.vote-tool-dialog[open]')
            expect(review.locator('.vote-ballots li')).to_have_count(30)
            expect(review.get_by_text('Bỏ qua: 1 · Đã rút: 0 · Chưa gửi: 28',exact=True)).to_be_visible()
            review.get_by_label('Đóng tổng hợp phiếu',exact=True).click()
            close_round()
            hp.get_by_role('button',name='Tổng hợp / Quyết định…',exact=True).click()
            review.get_by_label('Kết quả',exact=True).fill('Không loại ai')
            review.get_by_label('Lý do',exact=True).fill('PRIVATE_REASON chỉ dành cho quản trò')
            review.get_by_role('button',name='Lưu quyết định',exact=True).click()
            hp.locator('.confirmation-dialog[open]').get_by_role('button',name='Lưu quyết định',exact=True).click()
            expect(review.get_by_text('Quyết định đã lưu',exact=True)).to_be_visible()
            state=a.get(base).json();assert state['phase_type']=='day' and all(item['public_is_alive'] for item in state['members'])
            assert not bp.get_by_text('PRIVATE_REASON',exact=False).count()
            passed('host-review-30-ballots-close-without-quorum-and-confirmed-manual-decision-does-not-kill-or-advance')
            review.get_by_role('button',name='Công bố vào Thông báo',exact=True).click()
            hp.locator('.confirmation-dialog[open]').get_by_role('button',name='Công bố vào Thông báo',exact=True).click()
            expect(review.get_by_text('Đã công bố vào',exact=False)).to_be_visible()
            review.get_by_label('Đóng tổng hợp phiếu',exact=True).click()
            bp.locator('.room-sidebar .room-entry-name').get_by_text('Thông báo',exact=True).click()
            expect(row(bp,'Kết quả: Không loại ai')).to_have_count(1)
            assert not bp.get_by_text('PRIVATE_REASON',exact=False).count()
            passed('publication-is-a-separate-confirmed-announcement-without-private-reason')
            secret=open_round();vote_link(bp).click()
            expect(ap.locator('.v4-vote-state')).to_contain_text('Bí mật')
            expect(bp.locator('.v4-vote-state')).to_contain_text('Bí mật')
            page=a.get(url+'/timeline',params={'round_id':secret}).json()
            # Wait for viewport ACK before taking the privacy snapshot.
            expect(vote_link(ap).get_by_label('Có tin mới',exact=True)).to_have_count(0)
            version=a.get(base).json()['version'];catalog=a.get(registry).json()
            invalidations=lambda:sum(frame.get('type')=='invalidation' for frame in frames[ap])
            frame_count=invalidations()
            commit(bp,ids[1]);expect(bp.locator('.v4-my-ballot')).to_contain_text(names[1])
            ap.wait_for_timeout(900)
            assert invalidations()==frame_count
            assert a.get(base).json()['version']==version and a.get(registry).json()==catalog
            changes=a.get(url+'/changes',params={'round_id':secret,'cursor':page['next_changes']}).json()
            assert changes=={'changes':[],'next_changes':page['next_changes'],'has_more':False}
            assert a.get(v2+'/'+secret).json()['submitted_count'] is None
            assert a.get(old+'/'+secret+'/review').status_code==403
            assert ap.locator('.u3-message-content > p').filter(has_text='vote '+names[1]).count()==0
            passed('secret-ballot-only-updates-sender-and-host-no-other-frame-cursor-badge-count-or-public-version')
            hp.get_by_role('button',name='Tổng hợp / Quyết định…',exact=True).click()
            review=hp.locator('.vote-tool-dialog[open]')
            expect(review.locator('.vote-ballots li').filter(has_text=names[2])).to_contain_text('Chọn Ghế 1')
            hp.set_viewport_size({'width':320,'height':640})
            assert hp.evaluate('document.documentElement.scrollWidth<=innerWidth')
            assert review.evaluate('(element)=>element.scrollHeight>element.clientHeight')
            for _ in range(12):
                hp.keyboard.press('Tab');assert review.evaluate('(element)=>element.contains(document.activeElement)')
            hp.screenshot(path=str(out/'vote-review-mobile.png'))
            review.get_by_label('Đóng tổng hợp phiếu',exact=True).click();hp.set_viewport_size({'width':1440,'height':900})
            passed('secret-host-review-stays-private-and-30-seat-modal-scrolls-with-contained-focus-at-320px')
            ap.get_by_label('Xem vòng vote',exact=True).select_option(public)
            expect(ap.locator('.v4-vote-state')).to_contain_text('Công khai');expect(row(ap,'rút phiếu')).to_have_count(1)
            ap.get_by_label('Xem vòng vote',exact=True).select_option(secret)
            expect(ap.locator('.v4-vote-state')).to_contain_text('Bí mật');expect(row(ap,'rút phiếu')).to_have_count(0)
            passed('round-history-selector-preserves-each-mode-and-does-not-mix-public-activity-into-secret-round')
            for width,height in ((320,640),(390,844),(1440,900)):
                ap.set_viewport_size({'width':width,'height':height})
                assert ap.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
                assert ap.locator('.u3-timeline').evaluate('(element)=>element.clientHeight')>80
                expect(ap.get_by_role('button',name='Chốt phiếu',exact=True)).to_be_in_viewport()
            assert not ap.get_by_label('Nội dung tin nhắn',exact=True).count() and not ap.locator('.u3-react-trigger').count()
            ap.screenshot(path=str(out/'vote-desktop.png'));ap.set_viewport_size({'width':390,'height':844});ap.screenshot(path=str(out/'vote-mobile.png'))
            passed('fixed-ballot-controls-and-independent-timeline-fit-320-390-and-desktop-without-chat-composer-or-reaction')
            close_round();timer_round=open_round('secret','10')
            ap.get_by_label('Xem vòng vote',exact=True).select_option(timer_round)
            ap.evaluate('Date.now=()=>new Date("2040-01-01T00:00:00Z").getTime()')
            expect(ap.get_by_role('timer')).to_have_text(re.compile(r'^00:0[1-9]|00:10$'))
            post(host,base+'/game/pause',reason='Đồng hồ vẫn chạy khi tạm dừng')
            expect(ap.locator('.v4-privacy')).to_contain_text('Trận đang tạm dừng.')
            expect(ap.locator('.v4-vote-state').get_by_text('Đã đóng',exact=True)).to_be_visible(timeout=16000)
            expect(row(ap,'Hết giờ, vòng vote tự đóng.')).to_contain_text('Hệ thống')
            state=a.get(base).json();assert state['phase_type']=='day' and state['is_paused']
            post(host,base+'/game/resume')
            passed('server-countdown-survives-client-clock-skew-and-pause-closes-only-the-vote-with-system-author')
            ap.set_viewport_size({'width':1440,'height':900})
            command(host,base+'/game/finish',result_label='Thử Vote xong',result_reason='Nghiệm thu cả hai chế độ')
            expect(ap.get_by_text('Đã kết thúc · Chỉ đọc',exact=True).first).to_be_visible()
            assert not ap.get_by_role('button',name='Chốt phiếu',exact=True).count()
            events=a.get(base+'/transcript',params={'category':'vote','limit':100}).json()['events']
            assert {item['payload']['visibility'] for item in events if item['kind']=='vote.ballot_submitted'}=={'public','secret'}
            assert any(item['kind']=='vote.decided' and 'PRIVATE_REASON' in item['payload']['request']['reason'] for item in events)
            assert any(item['kind']=='vote.ballot_published' for item in events)
            passed('postgame-locks-voting-and-full-consenting-transcript-keeps-secret-public-and-private-decisions')
            assert not errors,errors;browser.close()
        result={'scope':'UX4 Vote: Chromium, HTTP/WebSocket, PostgreSQL14, 30 players','checks':[{'case':case,'result':'pass'} for case in checks],'page_errors':errors}
        (ROOT/'docs/ux-4/vote-browser-results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({'vote_checks_passed':len(checks),'page_errors':errors}),flush=True)
    finally:
        if rid:
            with psycopg.connect(os.environ['DATABASE_URL'].replace('postgresql+psycopg://','postgresql://')) as db:
                db.execute('DELETE FROM rooms WHERE id=%s',(rid,))
                for uid in ids:db.execute('DELETE FROM users WHERE id=%s',(uid,))
        for actor in actors:actor.close()


if __name__=='__main__':main()
