"""UX6.1/6.4 lifecycle navigation, shared settings dialogs, stale writers and compact controls."""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import psycopg
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[1];API='http://127.0.0.1:8026';WEB='http://127.0.0.1:4176'


def main():
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('127.0.0.1','localhost') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':raise SystemExit('Use disposable ma_soi_ux2 at localhost:55432 only')
    actors=[httpx.Client(base_url=API,trust_env=False,timeout=20) for _ in range(4)];host,a,b,outsider=actors
    ids=[];rid=None;checks=[];errors=[];out=ROOT/'docs/ux-6';(out/'screenshots').mkdir(parents=True,exist_ok=True)
    def post(actor,path,**body):
        response=actor.post(path,json=body,headers={'Origin':WEB});assert response.status_code in (200,201),(path,response.status_code,response.text[:300]);return response.json()
    def command(actor,path,**body):return post(actor,path,client_request_id=str(uuid4()),**body)
    def passed(case):checks.append({'case':case,'result':'pass'});print('UX6 management passed: '+case,flush=True)
    try:
        for i,actor in enumerate(actors):ids.append(post(actor,'/api/auth/guest',display_name=f'Quản lý UX6 {i}')['id'])
        room=post(host,'/api/rooms',name='Điều hướng và cài đặt UX6',seat_limit=2);rid=room['id'];base='/api/rooms/'+rid;v2=base.replace('/api/rooms/','/api/v2/rooms/')
        for actor in (a,b):post(actor,'/api/rooms/join',code=room['code'],accept_postgame_transcript=True)
        post(host,base+'/roles',name='Role hoạt động UX6',description='Quản trò quyết định.',faction_label='Làng',seer_result='Thiện',quantity=2,role_kind='active',request_phases=['day','night'],host_contact={'can_initiate':True,'initiate_phases':['day','night']})
        def policy():return host.get(base+'/chat/context').json()
        def schedules():return host.get(base+'/game/events/scheduled').json()
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path='/root/.cache/ms-playwright/chromium-1091/chrome-linux/chrome',args=['--no-sandbox','--disable-dev-shm-usage'])
            urls={}
            def page_for(actor,key,path='#management/room'):
                context=browser.new_context(viewport={'width':1440,'height':900});context.add_cookies([{'name':'ma_soi_session','value':actor.cookies['ma_soi_session'],'url':WEB,'httpOnly':True}]);context.add_init_script("localStorage.setItem('ma-soi-active-room',"+json.dumps(rid)+')')
                page=context.new_page();page.set_default_timeout(15000);page.on('pageerror',lambda error:errors.append(str(error)));urls[key]=[];page.on('request',lambda request:urls[key].append(request.url));page.goto(WEB+'/'+path);page.locator('.room-topbar').wait_for();return page
            hp=page_for(host,'host');h2=page_for(host,'other-host');ap=page_for(a,'player')
            sidebar=lambda page:page.locator('.room-sidebar')
            expect(sidebar(hp).get_by_role('button',name='Thành viên',exact=True)).to_be_visible();expect(sidebar(hp).get_by_role('button',name='Cài đặt',exact=True)).to_be_visible()
            assert not hp.locator('#settings-name').count() and not hp.locator('.seat-grid').count()
            sidebar(hp).get_by_role('button',name='Thành viên',exact=True).click();expect(hp.locator('.seat-grid .seat')).to_have_count(2)
            expect(sidebar(ap).get_by_role('button',name='Cài đặt',exact=True)).to_have_count(0)
            ap.evaluate("location.hash='#management/settings'");ap.wait_for_url('**/#management/room');assert not any('/game/players' in url for url in urls['player'])
            passed('lobby-room-members-and-settings-separated-player-host-deep-links-normalized')
            hp.evaluate("location.hash='#management/room'");hp.get_by_role('button',name='Cài đặt phòng',exact=True).click();d=hp.get_by_role('dialog',name='Cài đặt phòng',exact=True)
            h2.get_by_role('button',name='Cài đặt phòng',exact=True).click();d2=h2.get_by_role('dialog',name='Cài đặt phòng',exact=True)
            hp.locator('#settings-name').fill('Phòng do cửa sổ A sửa');d.get_by_label('Tiếp tục nhận người chơi',exact=True).uncheck();d.get_by_role('button',name='Lưu cài đặt',exact=True).click();expect(d).not_to_be_visible()
            h2.locator('#settings-name').fill('Nháp cũ cửa sổ B');d2.get_by_role('button',name='Lưu cài đặt',exact=True).click();expect(d2.get_by_role('alert')).to_contain_text('cửa sổ khác');expect(h2.locator('#settings-name')).to_have_value('Nháp cũ cửa sổ B')
            assert host.get(base).json()['name']=='Phòng do cửa sổ A sửa'
            d2.get_by_role('button',name='Tải cài đặt mới',exact=True).click();expect(h2.locator('#settings-name')).to_have_value('Phòng do cửa sổ A sửa');h2.locator('#settings-name').fill('Phòng sau khi kiểm tra');d2.get_by_role('button',name='Lưu cài đặt',exact=True).click();expect(d2).not_to_be_visible()
            passed('room-dialog-stale-window-cannot-overwrite-explicit-reload-rebases-draft')
            hp.get_by_role('button',name='Cài đặt phòng',exact=True).click();d.get_by_role('button',name='Tải cài đặt mới',exact=True).click();expect(hp.locator('#settings-name')).to_have_value('Phòng sau khi kiểm tra')
            hp.locator('#settings-name').fill('Phòng khôi phục ACK');room_ids=[];versions=[]
            def room_lost(route):
                room_ids.append(route.request.post_data_json['client_request_id']);response=route.fetch();assert response.status==200;versions.append(response.json()['settings_version']);route.abort()
            hp.route('**/settings',room_lost);d.get_by_role('button',name='Lưu cài đặt',exact=True).click();expect(d.get_by_role('alert')).to_be_visible()
            hp.unroute('**/settings',room_lost);hp.on('request',lambda request:room_ids.append(request.post_data_json['client_request_id']) if request.method=='PATCH' and request.url.endswith('/settings') else None)
            d.get_by_role('button',name='Lưu cài đặt',exact=True).click();expect(d).not_to_be_visible();assert room_ids[0]==room_ids[-1] and host.get(base).json()['settings_version']==versions[0]
            assert a.get(base).json()['settings_version'] is None
            passed('room-settings-lost-ack-retries-same-command-without-new-revision')
            hp.evaluate("location.hash='#management/settings'");h2.evaluate("location.hash='#management/settings'")
            hp.get_by_role('button',name='Cài đặt chat',exact=True).click();h2.get_by_role('button',name='Cài đặt chat',exact=True).click();chat=hp.get_by_role('dialog',name='Cài đặt chat',exact=True);chat2=h2.get_by_role('dialog',name='Cài đặt chat',exact=True)
            expect(hp.locator('#chat-slow-mode')).to_be_enabled();expect(h2.locator('#chat-slow-mode')).to_be_enabled()
            hp.locator('#chat-slow-mode').select_option('2');chat.get_by_label('Cho gửi chat chung ban đêm',exact=True).check();h2.locator('#chat-slow-mode').select_option('3')
            chat.get_by_role('button',name='Lưu chính sách',exact=True).click();confirm=hp.locator('.confirmation-dialog[open]');expect(confirm).to_contain_text('2 giây');assert hp.locator('dialog[open]').count()==1
            confirm.get_by_role('button',name='Hủy',exact=True).click();expect(chat).to_be_visible();expect(hp.locator('#chat-slow-mode')).to_have_value('2');assert policy()['policy']['slow_mode_seconds']==0
            chat.get_by_role('button',name='Lưu chính sách',exact=True).click();confirm.get_by_role('button',name='Lưu quyền chat',exact=True).click();expect(chat.get_by_text('Đã lưu quyền chat.',exact=True)).to_be_visible()
            chat2.get_by_role('button',name='Lưu chính sách',exact=True).click();h2.locator('.confirmation-dialog[open]').get_by_role('button',name='Lưu quyền chat',exact=True).click();expect(chat2.get_by_role('alert')).to_contain_text('cửa sổ khác');expect(h2.locator('#chat-slow-mode')).to_have_value('3')
            assert policy()['policy']['slow_mode_seconds']==2
            chat2.get_by_role('button',name='Tải cài đặt mới',exact=True).click();expect(h2.locator('#chat-slow-mode')).to_have_value('2');chat2.get_by_role('button',name='Đóng',exact=True).click()
            passed('shared-chat-dialog-confirm-cancel-one-layer-and-policy-version-conflict-preserves-draft')
            hp.locator('#chat-slow-mode').select_option('4');policy_ids=[];policy_versions=[]
            def policy_lost(route):
                policy_ids.append(route.request.post_data_json['client_request_id']);response=route.fetch();assert response.status==200;policy_versions.append(response.json()['event_id']);route.abort()
            hp.route('**/chat/policy',policy_lost);chat.get_by_role('button',name='Lưu chính sách',exact=True).click();confirm.get_by_role('button',name='Lưu quyền chat',exact=True).click();expect(chat.get_by_role('alert')).to_be_visible()
            hp.unroute('**/chat/policy',policy_lost);hp.on('request',lambda request:policy_ids.append(request.post_data_json['client_request_id']) if request.method=='PATCH' and request.url.endswith('/chat/policy') else None)
            chat.get_by_role('button',name='Lưu chính sách',exact=True).click();confirm.get_by_role('button',name='Lưu quyền chat',exact=True).click();expect(chat.get_by_text('Đã lưu quyền chat.',exact=True)).to_be_visible()
            assert policy_ids[0]==policy_ids[-1] and policy()['policy_version']==policy_versions[0]
            assert a.get(base+'/chat/context').json()['policy_version'] is None
            passed('policy-lost-ack-replay-keeps-one-revision-and-version-token-is-host-only')
            chat.get_by_role('button',name='Chặn từng người',exact=True).click();hp.locator('#chat-mute-player').select_option(ids[1]);hp.locator('#chat-mute-reason').fill('Spam cần tạm chặn');chat.get_by_role('button',name='Chặn gửi chat',exact=True).click();expect(confirm).to_contain_text('Quản lý UX6 1');confirm.get_by_role('button',name='Chặn gửi chat',exact=True).click()
            expect(chat.get_by_role('button',name='Mở lại chat',exact=True)).to_be_visible();assert a.get(base+'/chat/context').json()['is_muted']
            hp.locator('#chat-mute-reason').fill('Cho người chơi tiếp tục');chat.get_by_role('button',name='Mở lại chat',exact=True).click();confirm.get_by_role('button',name='Mở lại chat',exact=True).click();expect(chat.get_by_role('button',name='Chặn gửi chat',exact=True)).to_be_visible();assert not a.get(base+'/chat/context').json()['is_muted']
            chat.get_by_role('button',name='Đóng',exact=True).click()
            passed('mute-pane-confirms-correct-target-and-unmute-restores-server-role-policy')
            # Shared dialogs and hub fit both phone widths; closing has no implicit save.
            for width in (390,320):
                hp.set_viewport_size({'width':width,'height':844});assert not hp.evaluate('document.documentElement.scrollWidth>innerWidth')
                hp.get_by_role('button',name='Cài đặt chat',exact=True).click();expect(chat).to_be_visible();expect(chat.get_by_role('button',name='Lưu chính sách',exact=True)).to_be_in_viewport();assert not chat.evaluate('(e)=>e.scrollWidth>e.clientWidth')
                hp.screenshot(path=str(out/f'screenshots/chat-settings-{width}.png'));chat.get_by_role('button',name='Đóng',exact=True).focus();hp.keyboard.press('Tab');expect(chat.get_by_role('button',name='Đóng cài đặt chat',exact=True)).to_be_focused();hp.keyboard.press('Escape')
            hp.set_viewport_size({'width':1440,'height':900});hp.screenshot(path=str(out/'screenshots/management-settings-desktop.png'))
            passed('settings-hub-and-modal-320-390-footer-focus-trap-and-escape')
            hp.get_by_role('button',name='Cài đặt phòng',exact=True).click();expect(d).to_be_visible();post(host,base+'/roles/distribute-random');expect(d).not_to_be_visible();post(host,base+'/game/start')
            expect(sidebar(hp).get_by_role('button',name='Người chơi',exact=True)).to_be_visible();expect(sidebar(hp).get_by_role('button',name='Yêu cầu role',exact=True)).to_be_visible();expect(sidebar(hp).get_by_role('button',name='Điều hành',exact=True)).to_be_visible();expect(hp.get_by_role('button',name='Cài đặt phòng',exact=True)).to_be_disabled()
            expect(sidebar(hp).get_by_role('button',name='Thành viên',exact=True)).to_have_count(0)
            ap.evaluate("location.hash='#management/settings'");ap.wait_for_url('**/#management/room');expect(sidebar(ap).get_by_role('button',name='Cài đặt',exact=True)).to_have_count(0)
            assert a.patch(base+'/chat/policy',json={**policy()['policy'],'client_request_id':str(uuid4())},headers={'Origin':WEB}).status_code==403
            passed('playing-navigation-switches-to-host-tasks-closes-old-room-popup-and-player-cannot-open-settings')
            ref=next(item for item in host.get(v2+'/channels').json()['channels'] if item['kind']=='announcement')
            command(host,v2+'/channels/'+ref['id']+'/messages',text='Lịch kiểm tra từ Quản lý',publish_timing='next_phase')
            hp.get_by_role('button',name='Mở lịch thông báo',exact=True).click();schedule=hp.get_by_role('dialog',name='Lịch thông báo',exact=True);expect(schedule.get_by_text('Lịch kiểm tra từ Quản lý',exact=True)).to_be_visible();schedule.get_by_role('button',name='Sửa lịch',exact=True).click();schedule.get_by_label('Nội dung hẹn',exact=True).fill('Nháp lịch cũ')
            old=schedules()[0];response=host.patch(base+'/game/events/scheduled/'+old['id'],json={'client_request_id':str(uuid4()),'expected_version':old['version'],'text':'Lịch vừa sửa ở cửa sổ khác'},headers={'Origin':WEB});assert response.status_code==200
            schedule.get_by_role('button',name='Lưu lịch',exact=True).click();expect(schedule.get_by_role('alert')).to_be_visible();expect(schedule.get_by_label('Nội dung hẹn',exact=True)).to_have_value('Nháp lịch cũ')
            schedule.get_by_role('button',name='Hủy sửa',exact=True).click();schedule.get_by_role('button',name='Sửa lịch',exact=True).click();expect(schedule.get_by_label('Nội dung hẹn',exact=True)).to_have_value('Lịch vừa sửa ở cửa sổ khác');schedule.get_by_label('Nội dung hẹn',exact=True).fill('Lịch cuối trước khi chuyển pha');schedule.get_by_role('button',name='Lưu lịch',exact=True).click();expect(schedule.get_by_text('Lịch cuối trước khi chuyển pha',exact=True)).to_be_visible();schedule.get_by_role('button',name='Đóng',exact=True).click()
            passed('schedule-popup-from-management-shares-versioned-editor-and-keeps-stale-draft-on-conflict')
            hp.get_by_role('button',name='Điều khiển trận',exact=True).click();hp.wait_for_url('**/#management/game')
            assert not hp.locator('#pause-reason,#result-label,.seat-grid').count()
            hp.get_by_role('button',name='Tạm dừng…',exact=True).click();pause=hp.get_by_role('dialog',name='Tạm dừng trận',exact=True);expect(pause.get_by_role('button',name='Tạm dừng',exact=True)).to_be_disabled();hp.locator('#pause-reason').fill('Chờ xác nhận pha')
            pause.get_by_role('button',name='Tạm dừng',exact=True).click();assert hp.locator('dialog[open]').count()==1;confirm.get_by_role('button',name='Hủy',exact=True).click();expect(hp.locator('#pause-reason')).to_have_value('Chờ xác nhận pha')
            pause.get_by_role('button',name='Tạm dừng',exact=True).click();confirm.get_by_role('button',name='Tạm dừng',exact=True).click();expect(pause).not_to_be_visible();assert host.get(base).json()['is_paused'] and len(schedules())==1
            hp.get_by_role('button',name='Tiếp tục trận',exact=True).click();confirm.get_by_role('button',name='Tiếp tục trận',exact=True).click();expect(hp.get_by_role('button',name='Chuyển sang Đêm 1',exact=True)).to_be_enabled();assert not host.get(base).json()['is_paused']
            passed('compact-controls-pause-requires-reason-confirm-cancel-preserves-draft-resume-does-not-release-schedule')
            vote=command(host,base+'/votes',visibility='secret')
            hp.get_by_role('button',name='Chuyển sang Đêm 1',exact=True).click();expect(hp.locator('.game-controls')).to_contain_text('còn mở');assert not hp.locator('.confirmation-dialog[open]').count() and len(schedules())==1
            command(host,base+'/votes/'+vote['vote_round_id']+'/close')
            hp.get_by_role('button',name='Chuyển sang Đêm 1',exact=True).click();expect(confirm).to_contain_text('1 thông báo đã hẹn');expect(confirm).to_contain_text('Lịch cuối trước khi chuyển pha');confirm.get_by_role('button',name='Hủy',exact=True).click();assert len(schedules())==1
            hp.get_by_role('button',name='Chuyển sang Đêm 1',exact=True).click();confirm.get_by_role('button',name='Chuyển sang Đêm 1',exact=True).click();expect(hp.locator('.room-channel-header')).to_contain_text('Đêm 1');assert not schedules()
            passed('vote-preflight-blocks-advance-and-transition-confirm-previews-and-releases-scheduled-content-once')
            for width in (390,320):
                hp.set_viewport_size({'width':width,'height':844});assert not hp.evaluate('document.documentElement.scrollWidth>innerWidth');hp.get_by_role('button',name='Kết thúc trận…',exact=True).click();end=hp.get_by_role('dialog',name='Kết thúc trận',exact=True)
                hp.locator('#result-label').fill('Phe Làng thắng');hp.locator('#result-reason').fill('Kết quả kiểm tra điều hướng và popup');expect(end.get_by_role('button',name='Kết thúc và công bố',exact=True)).to_be_in_viewport();hp.screenshot(path=str(out/f'screenshots/finish-popup-{width}.png'));end.get_by_role('button',name='Hủy',exact=True).click()
            hp.set_viewport_size({'width':1440,'height':900});hp.get_by_role('button',name='Kết thúc trận…',exact=True).click();end.get_by_role('button',name='Kết thúc và công bố',exact=True).click();expect(confirm).to_contain_text('Phe Làng thắng');assert hp.locator('dialog[open]').count()==1;confirm.get_by_role('button',name='Kết thúc và công bố',exact=True).click();expect(hp.get_by_role('button',name='Bắt đầu trận mới trong sảnh',exact=True)).to_be_visible()
            expect(sidebar(hp).get_by_role('button',name='Nhật ký',exact=True)).to_be_visible();expect(sidebar(hp).get_by_role('button',name='Kết quả & ván mới',exact=True)).to_be_visible();expect(sidebar(hp).get_by_role('button',name='Cài đặt',exact=True)).to_have_count(0);assert not hp.locator('.room-quick-controls').count()
            hp.evaluate("location.hash='#management/settings'");hp.wait_for_url('**/#management/room');assert not hp.locator('.management-dialog[open]').count()
            passed('finish-popup-fits-320-390-confirms-result-and-finished-navigation-exposes-history-replay-only')
            assert not errors,errors;browser.close()
        (out/'management-results.json').write_text(json.dumps({'scope':'UX6.1/6.4 Chromium desktop/320/390; two host windows, players; actual PostgreSQL14 HTTP/WebSocket','checks':checks,'page_errors':errors},ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({'ux6_management_checks_passed':len(checks),'page_errors':errors}),flush=True)
    finally:
        if rid:
            with psycopg.connect(os.environ['DATABASE_URL'].replace('postgresql+psycopg://','postgresql://')) as db:
                db.execute('DELETE FROM rooms WHERE id=%s',(rid,))
                for uid in ids:db.execute('DELETE FROM users WHERE id=%s',(uid,))
        for actor in actors:actor.close()


if __name__=='__main__':main()
