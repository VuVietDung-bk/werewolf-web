"""UX6.3 host queue, canonical DM review and drawer-return workflow on real services."""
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
    actors=[httpx.Client(base_url=API,trust_env=False,timeout=20) for _ in range(5)];host,a,b,c,outsider=actors
    ids=[];rid=None;checks=[];errors=[];out=ROOT/'docs/ux-6';(out/'screenshots').mkdir(parents=True,exist_ok=True)
    def post(actor,path,**body):
        response=actor.post(path,json=body,headers={'Origin':WEB});assert response.status_code in (200,201),(path,response.status_code,response.text[:300]);return response.json()
    def command(actor,path,**body):return post(actor,path,client_request_id=str(uuid4()),**body)
    def passed(case):checks.append({'case':case,'result':'pass'});print('UX6 requests passed: '+case,flush=True)
    try:
        for actor,name in zip(actors,['Chủ queue UX6','Đặng An','Bình UX6','Chi UX6','Ngoài UX6']):ids.append(post(actor,'/api/auth/guest',display_name=name)['id'])
        room=post(host,'/api/rooms',name='Hàng đợi UX6',seat_limit=3);rid=room['id'];base='/api/rooms/'+rid;v2=base.replace('/api/rooms/','/api/v2/rooms/')
        for actor in (a,b,c):post(actor,'/api/rooms/join',code=room['code'],accept_postgame_transcript=True)
        post(host,base+'/roles',name='Tiên Tri UX6',description='Yêu cầu tự do, quản trò quyết định.',faction_label='Làng',seer_result='Thiện',quantity=3,role_kind='active',request_phases=['day','night'],host_contact={'can_initiate':True,'initiate_phases':['day','night']})
        assert host.patch(base+'/settings',json={'name':room['name'],'seat_limit':3,'registration_open':False},headers={'Origin':WEB}).status_code==200
        post(host,base+'/roles/distribute-random');command(host,base+'/game/start')
        texts=['A1 soi <b>không phải HTML</b> 🐺','B1 xác nhận số lượng','A2 cần giữ nháp','C1 đang đợi xử lý']
        reqs=[command(actor,base+'/role-requests',text=text)['id'] for actor,text in zip([a,b,a,c],texts)]
        def request(key):return host.get(base+'/role-requests/'+key).json()
        def review(key,**body):return command(host,base+'/role-requests/'+key+'/review',**body)
        def catalog(actor):return actor.get(v2+'/channels').json()
        baseline=catalog(b)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path='/root/.cache/ms-playwright/chromium-1091/chrome-linux/chrome',args=['--no-sandbox','--disable-dev-shm-usage'])
            urls={};frames=[]
            def page_for(actor,key,path):
                context=browser.new_context(viewport={'width':1440,'height':900});context.add_cookies([{'name':'ma_soi_session','value':actor.cookies['ma_soi_session'],'url':WEB,'httpOnly':True}]);context.add_init_script("localStorage.setItem('ma-soi-active-room',"+json.dumps(rid)+')')
                page=context.new_page();page.set_default_timeout(15000);page.on('pageerror',lambda error:errors.append(str(error)));urls[key]=[];page.on('request',lambda req:urls[key].append(req.url))
                if actor is b:
                    def socket_open(socket):
                        socket.on('framereceived',lambda data:frames.append(data) if json.loads(data).get('type')=='invalidation' else None)
                    page.on('websocket',socket_open)
                page.goto(WEB+'/'+path);page.locator('.room-live-state[data-state=live]').wait_for();return page
            hp=page_for(host,'host','#management/requests');ap=page_for(a,'a','#chat/dm');bp=page_for(b,'b','#chat/general')
            queue=hp.locator('.role-request-list');dialog=hp.get_by_role('dialog',name='Xử lý yêu cầu',exact=True)
            def row(key):return queue.locator(f'[data-request-id="{key}"]')
            def open_request(key):row(key).get_by_role('button').click();expect(dialog.locator('.request-review-source').first).to_contain_text(request(key)['text'])
            def close_review():dialog.get_by_role('button',name='Đóng',exact=True).click();expect(hp.locator('dialog[open]')).to_have_count(0)
            expect(queue.locator('li')).to_have_count(4);hp.get_by_label('Tìm yêu cầu').fill('dang an');expect(queue.locator('li')).to_have_count(2)
            hp.get_by_label('Tìm yêu cầu').fill('soi');expect(queue.locator('li')).to_have_count(1);assert not queue.locator('b').count();hp.get_by_label('Tìm yêu cầu').fill('')
            hp.get_by_label('Lọc trạng thái').select_option('accepted');expect(queue.locator('li')).to_have_count(0);hp.get_by_label('Lọc trạng thái').select_option('all')
            passed('compact-queue-search-folds-accents-combines-status-and-renders-literal-html')
            open_request(reqs[0]);dialog.get_by_label('Phản hồi cho người gửi').fill('Đang kiểm tra A1');dialog.get_by_role('button',name='Lưu phản hồi',exact=True).click()
            expect(ap.locator('.u3-request').filter(has_text=texts[0]).locator('.u3-request-status')).to_have_text('Đang xét');expect(row(reqs[0])).to_contain_text('Đang kiểm tra A1')
            assert request(reqs[0])['status']=='in_review' and catalog(b)==baseline and not frames
            passed('queue-review-updates-canonical-dm-and-same-request-without-observer-metadata')
            open_request(reqs[0]);dialog.get_by_label('Phản hồi cho người gửi').fill('A1 tác động Chi, không tác động người gửi');dialog.get_by_label('Người cần thao tác').select_option(ids[3]);dialog.get_by_role('button',name='Mở người chơi',exact=True).click()
            drawer=hp.get_by_role('dialog',name='Chi UX6',exact=True);expect(drawer).to_be_visible();assert hp.locator('dialog[open]').count()==1
            drawer.get_by_role('button',name='Hiệu ứng',exact=True).click();drawer.get_by_label('Thêm hiệu ứng',exact=True).fill('Hiệu ứng từ A1');drawer.get_by_role('button',name='Thêm hiệu ứng',exact=True).click();expect(drawer).to_contain_text('Hiệu ứng từ A1')
            drawer.get_by_role('button',name='Đóng',exact=True).click();expect(dialog).to_be_visible();assert hp.locator('dialog[open]').count()==1
            expect(dialog.get_by_label('Phản hồi cho người gửi')).to_have_value('A1 tác động Chi, không tác động người gửi')
            option=dialog.locator('.request-action-option').filter(has_text='Thêm hiệu ứng · Chi UX6');expect(option).to_have_count(1);option.get_by_role('checkbox').check();dialog.get_by_role('button',name='Lưu phản hồi',exact=True).click()
            expect(hp.locator('dialog[open]')).to_have_count(0);saved=request(reqs[0]);assert saved['status']=='accepted' and len(saved['linked_event_ids'])==1,saved
            board=host.get(base+'/game/players').json();assert 'Hiệu ứng từ A1' in next(p for p in board if p['user_id']==ids[3])['effects'];assert not next(p for p in board if p['user_id']==ids[1])['effects']
            expect(ap.locator('.u3-request').filter(has_text=texts[0]).locator('.u3-request-reply')).to_contain_text('A1 tác động Chi');assert catalog(b)==baseline and not frames
            passed('drawer-target-can-differ-from-sender-return-keeps-reply-and-links-one-manual-action-without-reapplying')
            open_request(reqs[2]);dialog.get_by_label('Phản hồi cho người gửi').fill('Nháp riêng A2');close_review()
            held=[]
            def delay_a(route):held.append(route)
            hp.route('**/role-requests/'+reqs[2],delay_a);row(reqs[2]).get_by_role('button').click();expect(dialog).to_contain_text('Đang tải yêu cầu')
            for _ in range(30):
                if held:break
                hp.wait_for_timeout(100)
            assert held;close_review();open_request(reqs[1]);expect(dialog.get_by_label('Phản hồi cho người gửi')).to_have_value('')
            for route in held:route.fulfill(response=route.fetch())
            hp.unroute('**/role-requests/'+reqs[2],delay_a);expect(dialog.locator('.request-review-source').first).to_contain_text(texts[1]);expect(dialog.get_by_label('Phản hồi cho người gửi')).to_have_value('')
            close_review();open_request(reqs[2]);expect(dialog.get_by_label('Phản hồi cho người gửi')).to_have_value('Nháp riêng A2');close_review()
            passed('switch-A-to-B-ignores-late-A-response-and-keeps-separate-request-drafts')
            open_request(reqs[1]);dialog.get_by_label('Trạng thái',exact=True).select_option('accepted');dialog.get_by_label('Phản hồi cho người gửi').fill('B1 trả lời thông tin, không cần tác động')
            attempts=[]
            def lose_ack(route):
                attempts.append(route.request.post_data_json['client_request_id']);response=route.fetch()
                if len(attempts)==1:route.fulfill(status=503,content_type='application/json',body='{"detail":"Mất ACK phản hồi giả lập"}')
                else:route.fulfill(response=response)
            hp.route('**/role-requests/'+reqs[1]+'/review',lose_ack);dialog.get_by_role('button',name='Lưu phản hồi',exact=True).click();expect(dialog.get_by_role('alert')).to_contain_text('Mất ACK')
            revision=request(reqs[1])['updated_sequence'];expect(dialog).to_contain_text('Yêu cầu đã đóng');dialog.get_by_role('button',name='Thử lại lần gửi trước',exact=True).click();expect(hp.locator('dialog[open]')).to_have_count(0)
            assert len(attempts)==2 and attempts[0]==attempts[1] and request(reqs[1])['updated_sequence']==revision;assert request(reqs[1])['linked_event_ids']==[];hp.unroute('**/role-requests/'+reqs[1]+'/review',lose_ack)
            passed('lost-review-ack-retries-original-command-after-live-final-status-without-extra-event-or-required-action')
            open_request(reqs[2]);command(a,base+'/role-requests/'+reqs[2]+'/withdraw');expect(dialog).to_contain_text('Yêu cầu đã đóng');expect(dialog.get_by_role('button',name='Lưu phản hồi',exact=True)).to_be_disabled()
            stale=host.post(base+'/role-requests/'+reqs[2]+'/review',json={'client_request_id':str(uuid4()),'status':'accepted','reply_text':'Không được ghi','linked_event_ids':[]},headers={'Origin':WEB});assert stale.status_code==409
            close_review();expect(row(reqs[2])).to_contain_text('Đã rút')
            passed('withdraw-while-review-open-locks-form-preserves-draft-and-server-rejects-stale-command')
            open_request(reqs[3]);dialog.get_by_label('Phản hồi cho người gửi').fill('Nháp cửa sổ cũ C1');review(reqs[3],status='rejected',reply_text='Đã xử lý ở cửa sổ quản trò khác');expect(dialog).to_contain_text('Đã xử lý ở cửa sổ quản trò khác');expect(dialog.get_by_role('button',name='Lưu phản hồi',exact=True)).to_be_disabled();close_review()
            passed('another-host-window-final-review-locks-old-dialog-without-overwriting-reply')
            third=command(a,base+'/role-requests',text='A3 kiểm tra lỗi tải và màn hình')['id'];expect(row(third)).to_be_visible();open_request(third);dialog.get_by_label('Phản hồi cho người gửi').fill('Nháp còn sau lỗi tải')
            def fail_actions(route):route.fulfill(status=503,content_type='application/json',body='{"detail":"Tạm lỗi danh sách thao tác"}')
            hp.route('**/role-requests/'+third+'/linkable-actions',fail_actions);dialog.get_by_role('button',name='Tải lại yêu cầu và thao tác',exact=True).click();expect(dialog.get_by_role('alert')).to_contain_text('Tạm lỗi');expect(dialog.get_by_role('button',name='Lưu phản hồi',exact=True)).to_be_disabled()
            hp.unroute('**/role-requests/'+third+'/linkable-actions',fail_actions);dialog.get_by_role('button',name='Tải lại yêu cầu và thao tác',exact=True).click();expect(dialog.get_by_label('Phản hồi cho người gửi')).to_have_value('Nháp còn sau lỗi tải');expect(dialog.get_by_role('button',name='Lưu phản hồi',exact=True)).to_be_enabled();close_review()
            passed('failed-request-or-action-load-disables-stale-controls-reload-recovers-with-draft')
            hp.screenshot(path=str(out/'screenshots/request-queue-desktop.png'))
            for width,height in [(320,740),(390,844)]:
                hp.set_viewport_size({'width':width,'height':height});expect(row(third)).to_be_visible();assert hp.evaluate('document.documentElement.scrollWidth')<=width
                hp.screenshot(path=str(out/f'screenshots/request-queue-{width}.png'));open_request(third);expect(dialog.get_by_role('button',name='Lưu phản hồi',exact=True)).to_be_in_viewport();assert hp.evaluate('document.documentElement.scrollWidth')<=width
                for _ in range(12):
                    hp.keyboard.press('Tab');assert hp.evaluate("document.querySelector('dialog[open]').contains(document.activeElement)")
                hp.screenshot(path=str(out/f'screenshots/request-review-{width}.png'));hp.keyboard.press('Escape');expect(hp.locator('dialog[open]')).to_have_count(0)
            passed('queue-and-review-fit-320-390-with-fixed-footer-independent-scroll-focus-trap-and-escape')
            hp.set_viewport_size({'width':1440,'height':900});hp.evaluate("location.hash='#chat/dm/"+ids[1]+"'");hp.locator('#chat-text').fill('Nháp chat giữ nguyên')
            card=hp.locator('.u3-request').filter(has_text='A3 kiểm tra lỗi tải và màn hình');card.get_by_role('button',name='Xử lý yêu cầu',exact=True).click();expect(dialog.get_by_label('Phản hồi cho người gửi')).to_have_value('Nháp còn sau lỗi tải')
            dialog.get_by_role('button',name='Mở chat người gửi',exact=True).click();expect(hp.locator('#chat-text')).to_have_value('Nháp chat giữ nguyên');expect(hp.locator('dialog[open]')).to_have_count(0);assert card.count()==1
            passed('DM-and-queue-use-same-review-and-request-draft-open-sender-chat-keeps-chat-draft')
            bp.evaluate("location.hash='#management/requests'");bp.wait_for_url('**/#chat/dm');assert not any('/role-requests/' in url for url in urls['b'])
            for actor in (a,b,outsider):
                assert actor.get(base+'/role-requests/'+third).status_code==403
                assert actor.get(base+'/role-requests/'+third+'/linkable-actions').status_code==403
                assert actor.post(base+'/role-requests/'+third+'/review',json={'client_request_id':str(uuid4()),'status':'accepted','reply_text':'Sai quyền','linked_event_ids':[]},headers={'Origin':WEB}).status_code==403
            passed('player-deep-link-normalizes-to-DM-and-player-outsider-cannot-fetch-host-details-actions-or-review')
            card.get_by_role('button',name='Xử lý yêu cầu',exact=True).click();command(host,base+'/game/finish',result_label='Hoàn tất UX6.3',result_reason='Kiểm tra queue và quyền sau trận');expect(dialog).to_contain_text('Yêu cầu đã đóng');expect(dialog.get_by_role('button',name='Lưu phản hồi',exact=True)).to_be_disabled();close_review()
            assert a.get(v2+'/channels').status_code==200 and not errors,errors;browser.close()
            passed('finish-while-review-open-locks-actions-and-keeps-consenting-postgame-read-access')
        (out/'queue-results.json').write_text(json.dumps({'scope':'UX6.3 Chromium desktop/320/390; host, three players, outsider; PostgreSQL14 HTTP/WebSocket','checks':checks,'page_errors':errors},ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({'ux6_queue_checks_passed':len(checks),'page_errors':errors}),flush=True)
    finally:
        if rid:
            with psycopg.connect(os.environ['DATABASE_URL'].replace('postgresql+psycopg://','postgresql://')) as db:
                db.execute('DELETE FROM rooms WHERE id=%s',(rid,))
                for uid in ids:db.execute('DELETE FROM users WHERE id=%s',(uid,))
        for actor in actors:actor.close()


if __name__=='__main__':main()
