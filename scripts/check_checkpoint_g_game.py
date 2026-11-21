"""Checkpoint G.1: game mutations through real three-tab UI, from lobby to next round."""
import json
import os
from pathlib import Path
import re
from urllib.parse import quote,urlsplit

import httpx
import psycopg
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[1];API='http://127.0.0.1:8026';WEB='http://127.0.0.1:4176'


def main():
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('127.0.0.1','localhost') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':raise SystemExit('Use disposable ma_soi_ux2 at localhost:55432 only')
    actors=[httpx.Client(base_url=API,trust_env=False,timeout=20) for _ in range(5)];host=actors[0];ids=[];rooms=[];checks=[];errors=[];metrics=[];mutations=[]
    names=['G1 quản trò','G1 An','G1 Bình','G1 Cúc','G1 người ngoài'];out=ROOT/'docs/checkpoint-g';(out/'screenshots').mkdir(parents=True,exist_ok=True)
    def passed(case):checks.append({'case':case,'result':'pass'});print('G game passed: '+case,flush=True)
    def get(actor,path):
        response=actor.get(path);assert response.status_code==200,(path,response.status_code,response.text[:200]);return response.json()
    try:
        for actor,name in zip(actors,names):
            response=actor.post('/api/auth/guest',json={'display_name':name},headers={'Origin':WEB});assert response.status_code==200;ids.append(response.json()['id'])
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path='/root/.cache/ms-playwright/chromium-1091/chrome-linux/chrome',args=['--no-sandbox','--disable-dev-shm-usage'])
            def page_for(actor):
                context=browser.new_context(viewport={'width':1440,'height':900},accept_downloads=True);context.add_cookies([{'name':'ma_soi_session','value':actor.cookies['ma_soi_session'],'url':WEB,'httpOnly':True}]);page=context.new_page();page.set_default_timeout(20000);page.on('pageerror',lambda error:errors.append(str(error)))
                page.on('request',lambda req:mutations.append({'method':req.method,'path':re.sub(r'[0-9a-f]{8}-[0-9a-f-]{27,}',':id',urlsplit(req.url).path)}) if req.method in ('POST','PATCH','PUT','DELETE') else None)
                page.goto(WEB+'/#home');page.locator('#room-name').wait_for();return page
            hp=page_for(host);pages=[page_for(actor) for actor in actors[1:4]]
            def choose(page,tab,entry=None):
                page.get_by_role('button',name=tab,exact=True).click()
                if entry:page.locator('.room-sidebar button').filter(has=page.locator('.room-entry-name').get_by_text(entry,exact=True)).click()
            def confirm(page,label):
                modal=page.locator('.confirmation-dialog[open]');expect(modal).to_be_visible();modal.get_by_role('button',name=label,exact=True).click()
            def send(page,text):
                page.locator('#chat-text').fill(text);page.locator('#chat-text').press('Enter');expect(page.locator('#chat-text')).to_have_value('')
            def row(page,text):return page.locator('.u3-message').filter(has=page.locator('.u3-message-content > p').filter(has_text=text))
            def advance(label):
                hp.get_by_role('button',name='Điều khiển trận',exact=True).click();hp.get_by_role('button',name='Chuyển sang '+label,exact=True).click();confirm(hp,'Chuyển sang '+label);expect(hp.locator('.room-phase')).to_contain_text(label)
            hp.locator('#room-name').fill('Ván tích hợp G1');hp.locator('#room-seats').fill('3');hp.get_by_role('button',name='Tạo sảnh',exact=True).click();hp.locator('.room-topbar').wait_for()
            rid=hp.evaluate("localStorage.getItem('ma-soi-active-room')");rooms.append(rid);base='/api/rooms/'+rid;registry=base.replace('/api/rooms/','/api/v2/rooms/')+'/channels';room=get(host,base)
            for page in pages:
                page.locator('#join-code').fill(room['code']);page.locator('input[type=checkbox]').check();page.get_by_role('button',name='Vào sảnh',exact=True).click();page.locator('#chat-text').wait_for()
            assert len(get(host,base)['members'])==3
            send(pages[0],'Sảnh G1 · xin chào 🐺');expect(row(pages[1],'Sảnh G1 · xin chào 🐺')).to_have_count(1)
            passed('G1-create-join-consent-and-lobby-general-chat-use-real-UI')
            choose(hp,'Role')
            for name,faction,team,quantity in [('Sói G1','Sói','Bầy G1',2),('Tiên Tri G1','Làng','',1)]:
                hp.get_by_role('button',name='+ Thêm role',exact=True).click();editor=hp.locator('.role-dialog[open]');editor.locator('#role-name').fill(name);editor.locator('#role-description').fill('Mô tả đầy đủ: dùng ngày hoặc đêm, quản trò xét. <b>Văn bản</b> 🐺')
                editor.get_by_label('Phe',exact=True).fill(faction);editor.get_by_label('Tiên tri soi ra',exact=True).fill('Ác' if faction=='Sói' else 'Thiện');editor.get_by_label('Đội chat (tùy chọn)',exact=True).fill(team);editor.get_by_label('Loại role',exact=True).select_option('active')
                group=editor.get_by_role('group',name='Pha được gửi yêu cầu tự do',exact=True);group.get_by_role('checkbox',name='ngày',exact=True).check();group.get_by_role('checkbox',name='đêm',exact=True).check();editor.get_by_role('checkbox',name='Được tự mở chat quản trò',exact=True).check()
                editor.get_by_role('button',name='Lưu role',exact=True).click();expect(editor).not_to_be_visible();library=hp.locator('.role-library-row').filter(has=hp.get_by_role('button',name='Chi tiết '+name,exact=True));library.get_by_label('Số bản '+name,exact=True).fill(str(quantity));library.get_by_role('button',name='Lưu số bản',exact=True).click();expect(library.get_by_role('button',name='Lưu số bản',exact=True)).to_be_disabled()
            hp.screenshot(path=str(out/'screenshots/custom-roles-desktop.png'));catalog=get(host,base+'/role-catalog');assert len(catalog['roles'])==2
            passed('G1-custom-role-description-faction-seer-team-phases-and-inline-quantities-all-saved-via-UI')
            choose(hp,'Quản lý','Thông tin phòng');hp.get_by_role('button',name='Cài đặt phòng',exact=True).click();settings=hp.get_by_role('dialog',name='Cài đặt phòng',exact=True);settings.get_by_label('Tiếp tục nhận người chơi',exact=True).uncheck();settings.get_by_role('button',name='Lưu cài đặt',exact=True).click();expect(settings).not_to_be_visible()
            choose(hp,'Role','Phát role');hp.get_by_role('button',name='Phát role ngẫu nhiên',exact=True).click();hp.locator('.distribution-dialog[open]').get_by_role('button',name='Xác nhận phát role',exact=True).click();hp.get_by_role('button',name='Bắt đầu ngày 0',exact=True).click();confirm(hp,'Bắt đầu Ngày 0');expect(hp.locator('.room-phase')).to_contain_text('Ngày 0')
            assignments=get(host,base+'/roles/assignments');wolves=[ids.index(item['user_id']) for item in assignments if item['role']['faction_label']=='Sói'];village=next(ids.index(item['user_id']) for item in assignments if item['role']['faction_label']=='Làng')
            w1,w2=wolves;wp1,wp2,vp=pages[w1-1],pages[w2-1],pages[village-1];a,b=actors[w1],actors[w2]
            for page in pages:expect(page.locator('.room-phase')).to_contain_text('Ngày 0')
            assert not hp.locator('.room-sidebar').get_by_role('button',name='Phát role',exact=True).count()
            choose(wp1,'Role','Role của tôi');expect(wp1.get_by_text('Sói G1',exact=True).first).to_be_visible();choose(wp1,'Chat','general');send(wp1,'Ngày 0 vẫn trò chuyện được')
            passed('G1-close-registration-random-confirm-start-day-zero-and-private-role-without-extra-horizontal-tab')
            # A single viewport fixture also records the desktop/laptop/mobile shell contract.
            for width,height in [(1440,900),(1024,768),(390,844),(320,740)]:
                wp1.set_viewport_size({'width':width,'height':height});expect(wp1.locator('#chat-text')).to_be_in_viewport();data=wp1.evaluate("({width:innerWidth,scrollWidth:document.documentElement.scrollWidth,bodyOverflow:getComputedStyle(document.body).overflow,topbar:document.querySelector('.room-topbar').getBoundingClientRect().height,composerBottom:document.querySelector('.u3-composer').getBoundingClientRect().bottom})")
                assert data['scrollWidth']<=width and data['topbar']<=56 and data['composerBottom']<=height and data['bodyOverflow']=='hidden',data
                assert wp1.locator('.room-topbar nav button').count()==3;metrics.append(data);wp1.screenshot(path=str(out/f'screenshots/chat-{width}.png'))
            wp1.set_viewport_size({'width':1440,'height':900});passed('G2-automated-shell-1440-1024-390-320-measures-three-tabs-header-fixed-composer-and-no-body-overflow')
            # General chat can recover from an offline send without switching identities or losing the draft.
            choose(wp2,'Chat','general');wp1.context.set_offline(True);wp1.locator('#chat-text').fill('Nháp G1 lúc mất mạng');wp1.locator('#chat-text').press('Enter');expect(wp1.get_by_role('alert').first).to_be_visible();expect(wp1.locator('#chat-text')).to_have_value('Nháp G1 lúc mất mạng');send(wp2,'Tin được commit khi bạn mất mạng')
            wp1.context.set_offline(False);expect(row(wp1,'Tin được commit khi bạn mất mạng')).to_have_count(1);wp1.locator('#chat-text').press('Enter');expect(row(wp2,'Nháp G1 lúc mất mạng')).to_have_count(1);expect(wp1.locator('#chat-text')).to_have_value('')
            passed('G3-partial-offline-send-keeps-draft-and-reconnect-recovers-committed-message-without-duplicate')
            def open_vote(mode):
                choose(hp,'Chat','Vote');hp.get_by_role('button',name='Mở vòng vote…',exact=True).click();tool=hp.locator('.vote-tool-dialog[open]');tool.get_by_label('Chế độ phiếu',exact=True).select_option(mode);tool.get_by_role('button',name='Mở vòng vote…',exact=True).click();confirm(hp,'Mở vòng vote');expect(tool).not_to_be_visible()
            def commit(page,target):page.get_by_label('Chọn người hoặc bỏ qua',exact=True).select_option(target);page.get_by_role('button',name='Chốt phiếu',exact=True).click();expect(page.get_by_label('Chọn người hoặc bỏ qua',exact=True)).to_have_value('')
            def decide(text):
                hp.get_by_role('button',name='Đóng vòng vote',exact=True).click();confirm(hp,'Đóng vòng vote');hp.get_by_role('button',name='Tổng hợp / Quyết định…',exact=True).click();tool=hp.locator('.vote-tool-dialog[open]');tool.get_by_label('Kết quả',exact=True).fill(text);tool.get_by_label('Lý do',exact=True).fill('G1 quản trò tự quyết định, không ép đủ phiếu.');tool.get_by_role('button',name='Lưu quyết định',exact=True).click();confirm(hp,'Lưu quyết định');expect(tool.get_by_text('Quyết định đã lưu',exact=True)).to_be_visible();tool.get_by_label('Đóng tổng hợp phiếu',exact=True).click()
            open_vote('public');choose(wp1,'Chat','Vote');choose(wp2,'Chat','Vote');commit(wp1,ids[village]);expect(row(wp2,'vote '+names[village])).to_have_count(1);commit(wp2,'skip');decide('Không loại ai ở Ngày 0');assert all(item['public_is_alive'] for item in get(a,base)['members'])
            hp.screenshot(path=str(out/'screenshots/vote-public.png'));passed('G1-public-vote-skip-missing-ballot-and-confirmed-host-decision-do-not-auto-kill-or-advance')
            advance('Đêm 1');choose(wp1,'Chat','Bầy G1');choose(wp2,'Chat','Bầy G1');send(wp1,'Trao đổi kín Bầy G1');expect(row(wp2,'Trao đổi kín Bầy G1')).to_have_count(1);assert not vp.locator('.room-sidebar .room-entry-name').get_by_text('Bầy G1',exact=True).count()
            choose(wp1,'Chat','Quản trò');wp1.get_by_role('button',name='Yêu cầu dùng role…',exact=True).click();composer=wp1.get_by_role('dialog',name='Yêu cầu dùng role',exact=True);composer.locator('#role-request-text').fill('G1 xin đặt hiệu ứng lên đồng đội');composer.get_by_role('button',name='Gửi yêu cầu',exact=True).click();expect(wp1.locator('.u3-request')).to_have_count(1)
            choose(hp,'Quản lý','Yêu cầu role');hp.locator('.role-request-list').get_by_role('button',name='Xử lý yêu cầu',exact=True).click();review=hp.get_by_role('dialog',name='Xử lý yêu cầu',exact=True);review.get_by_label('Trạng thái',exact=True).select_option('accepted');review.get_by_label('Phản hồi cho người gửi',exact=True).fill('Đã áp hiệu ứng đúng người được chọn');review.get_by_label('Người cần thao tác',exact=True).select_option(ids[w2]);review.get_by_role('button',name='Mở người chơi',exact=True).click();drawer=hp.locator('.host-player-drawer[open]');drawer.get_by_role('button',name='Hiệu ứng',exact=True).click();drawer.get_by_label('Thêm hiệu ứng',exact=True).fill('Hiệu ứng từ yêu cầu G1');drawer.get_by_role('button',name='Thêm hiệu ứng',exact=True).click();expect(drawer).to_contain_text('Hiệu ứng từ yêu cầu G1');drawer.get_by_role('button',name='Đóng',exact=True).click();review.locator('.request-action-option').filter(has_text='Thêm hiệu ứng · '+names[w2]).get_by_role('checkbox').check();review.get_by_role('button',name='Lưu phản hồi',exact=True).click();expect(wp1.locator('.u3-request-reply')).to_contain_text('Đã áp hiệu ứng đúng người được chọn')
            assert not vp.get_by_text('Đã áp hiệu ứng đúng người được chọn',exact=False).count();passed('G1-night-team-chat-and-canonical-DM-request-apply-link-reply-through-shared-drawer-stay-private')
            choose(hp,'Quản lý','Người chơi');hp.locator('.board-player').filter(has_text=names[village]).get_by_role('button',name='Thao tác',exact=True).click();before=get(a,base);drawer.get_by_role('button',name='Giết',exact=True).click();confirm(hp,'Đánh dấu chết');expect(drawer.get_by_role('button',name='Giết',exact=True)).to_be_disabled();after=get(a,base);assert before['version']==after['version'] and before['members']==after['members']
            drawer.get_by_role('button',name='Công bố',exact=True).click();drawer.locator('#public-cause').fill('Sáng nay công bố người đã mất G1');drawer.locator('#publication-timing').select_option('next_phase');drawer.get_by_role('button',name='Hẹn thông báo',exact=True).click();confirm(hp,'Hẹn thông báo');drawer.get_by_role('button',name='Đóng',exact=True).click()
            choose(hp,'Chat','Thông báo');hp.locator('#announcement-send-timing').select_option('next_phase');send(hp,'Bình minh G1 đã đến');assert all(item['public_is_alive'] for item in get(a,base)['members'])
            passed('G1-private-night-death-does-not-change-observer-metadata-and-two-announcements-wait-for-phase-boundary')
            hp.get_by_role('button',name='Điều khiển trận',exact=True).click();hp.get_by_role('button',name='Tạm dừng…',exact=True).click();pause=hp.get_by_role('dialog',name='Tạm dừng trận',exact=True);pause.locator('#pause-reason').fill('G1 kiểm tra thông báo chưa phát');pause.get_by_role('button',name='Tạm dừng',exact=True).click();confirm(hp,'Tạm dừng');expect(hp.locator('.room-phase')).to_contain_text('Tạm dừng');hp.get_by_role('button',name='Tiếp tục trận',exact=True).click();confirm(hp,'Tiếp tục trận');assert len(get(host,base+'/game/events/scheduled'))==2
            advance('Ngày 1');choose(wp2,'Chat','Thông báo');expect(row(wp2,'Bình minh G1 đã đến')).to_have_count(1);expect(row(wp2,'Sáng nay công bố người đã mất G1')).to_have_count(1);assert not next(item for item in get(a,base)['members'] if item['user_id']==ids[village])['public_is_alive'];assert not get(host,base+'/game/events/scheduled')
            passed('G1-pause-resume-do-not-release-schedules-next-day-publishes-once-and-updates-public-roster')
            open_vote('secret');choose(wp1,'Chat','Vote');choose(wp2,'Chat','Vote');expect(wp1.locator('.v4-vote-state')).to_contain_text('Bí mật');expect(wp1.locator('.room-sidebar button').filter(has=wp1.locator('.room-entry-name').get_by_text('Vote',exact=True)).get_by_label('Có tin mới',exact=True)).to_have_count(0)
            snapshot=get(a,registry);version=get(a,base)['version'];commit(wp2,ids[w1]);expect(wp2.locator('.v4-my-ballot')).to_contain_text(names[w1]);wp1.wait_for_timeout(800);assert get(a,registry)==snapshot and get(a,base)['version']==version;assert not row(wp1,'vote '+names[w1]).count();decide('Ghi nhận kết quả phiếu kín')
            passed('G1-secret-vote-hides-choice-count-and-unread-during-game-and-host-decides-without-auto-gameplay')
            hp.get_by_role('button',name='Điều khiển trận',exact=True).click();hp.get_by_role('button',name='Kết thúc trận…',exact=True).click();ending=hp.get_by_role('dialog',name='Kết thúc trận',exact=True);ending.locator('#result-label').fill('G1 hoàn tất ván');ending.locator('#result-reason').fill('Quản trò tự quyết định kết quả kiểm tra.');ending.get_by_role('button',name='Kết thúc và công bố',exact=True).click();confirm(hp,'Kết thúc và công bố');expect(hp.get_by_role('heading',name='G1 hoàn tất ván',exact=True)).to_be_visible();expect(wp1.locator('.room-phase')).to_contain_text('Đã kết thúc')
            choose(wp2,'Chat',names[w1]);expect(wp2.locator('.u3-request-reply')).to_contain_text('Đã áp hiệu ứng đúng người được chọn');assert not wp2.locator('#chat-text').count()
            hp.get_by_role('button',name='Xem nhật ký sau trận',exact=True).click();expect(hp.locator('.transcript-item')).not_to_have_count(0)
            with hp.expect_download() as result:hp.get_by_role('link',name='Tải JSON',exact=True).click()
            exported=json.loads(Path(result.value.path()).read_text());(out/'game-transcript.json').write_text(json.dumps(exported,ensure_ascii=False,indent=2)+'\n')
            events=exported['events'];kinds=[item['kind'] for item in events];assert kinds.count('game.phase_advanced')==2 and kinds.count('game.finished')==1 and kinds.count('role.request_reviewed')==1
            assert len({item['id'] for item in events})==len(events);assert 'Trao đổi kín Bầy G1' in json.dumps(events,ensure_ascii=False);assert 'Ghi nhận kết quả phiếu kín' in json.dumps(events,ensure_ascii=False);assert actors[4].get(base+'/transcript').status_code==403
            hp.screenshot(path=str(out/'screenshots/postgame-transcript.png'));passed('G1-finish-locks-chat-opens-consenting-private-history-and-downloads-complete-unique-transcript-outsider-denied')
            choose(hp,'Quản lý','Kết quả & ván mới');hp.get_by_role('button',name='Bắt đầu trận mới trong sảnh',exact=True).click();confirm(hp,'Bắt đầu ván mới');expect(hp.locator('#chat-text')).to_be_visible();next_id=hp.evaluate("localStorage.getItem('ma-soi-active-room')");rooms.append(next_id);assert next_id!=rid;next_room=get(host,'/api/rooms/'+next_id);assert next_room['code']==room['code'] and len(next_room['members'])==3
            for page in pages:choose(page,'Quản lý');page.get_by_role('button',name='Vào ván hiện tại',exact=True).click();expect(page.locator('#chat-text')).to_have_value('');assert 'Trao đổi kín Bầy G1' not in page.locator('.u3-timeline').inner_text()
            hp.get_by_role('button',name='Menu phòng Ván tích hợp G1',exact=True).click();hp.get_by_role('button',name='Về trang vào làng',exact=True).click();expect(hp.locator('.room-series')).to_have_count(1);assert get(a,base+'/transcript')['total']>=len(events)
            passed('G1-next-round-preserves-audit-and-reuses-lobby-code-roster-roles-with-one-home-card-and-empty-new-chat')
            assert not errors,errors;browser.close()
        (out/'game-results.json').write_text(json.dumps({'scope':'G.1 UI-only game mutations; G.2 viewport measurements and G.3 network-loss subset; Chromium and real PostgreSQL14/HTTP/WebSocket','setup':'Only guest sign-in sessions seeded by HTTP. Every room/game/role/chat/vote/action mutation used browser UI. Read-only API assertions and fixture cleanup are separate.','checks':checks,'page_errors':errors,'viewport_metrics':metrics,'ui_mutation_counts':{method:sum(item['method']==method for item in mutations) for method in ['POST','PATCH','PUT','DELETE']},'ui_mutation_paths':sorted({item['method']+' '+item['path'] for item in mutations})},ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({'g_game_checks_passed':len(checks),'page_errors':errors}),flush=True)
    finally:
        with psycopg.connect(os.environ['DATABASE_URL'].replace('postgresql+psycopg://','postgresql://')) as db:
            for rid in reversed(rooms):db.execute('DELETE FROM rooms WHERE id=%s',(rid,))
            for uid in ids:db.execute('DELETE FROM users WHERE id=%s',(uid,))
        for actor in actors:actor.close()


if __name__=='__main__':main()
