"""Checkpoint F integrated game: two teams, two DMs, phase rights and public/secret decisions."""
import csv
import json
import os
from io import StringIO
from pathlib import Path
import re
from urllib.parse import urlsplit,quote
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
    actors=[httpx.Client(base_url=API,trust_env=False,timeout=20) for _ in range(6)]
    host=actors[0];ids=[];rid=None;checks=[];errors=[]
    def post(actor,path,**body):
        response=actor.post(path,json=body,headers={'Origin':WEB});assert response.status_code in (200,201),(path,response.status_code,response.text[:300])
        return response.json()
    def command(actor,path,**body):return post(actor,path,client_request_id=str(uuid4()),**body)
    def passed(case):checks.append(case);print('Checkpoint F passed: '+case,flush=True)
    try:
        for index,actor in enumerate(actors):ids.append(post(actor,'/api/auth/guest',display_name=f'Người thử F {index}')['id'])
        room=post(host,'/api/rooms',name='Ván tích hợp checkpoint F',seat_limit=4);rid=room['id'];base='/api/rooms/'+rid
        registry=base.replace('/api/rooms/','/api/v2/rooms/')+'/channels';vote_api=base.replace('/api/rooms/','/api/v2/rooms/')+'/votes'
        for actor in actors[1:5]:post(actor,'/api/rooms/join',code=room['code'],accept_postgame_transcript=True)
        for name,qty,team,kind in [('Sói F',2,'Đội Sói','active'),('Làng F',1,'Đội Làng','active'),('Bị động F',1,'Đội Làng','passive')]:
            post(host,base+'/roles',name=name,description='Điều kiện role giữ trong mô tả.',quantity=qty,faction_label=team,seer_result=team,team_chat_label=team,
                role_kind=kind,request_phases=['night'] if kind=='active' else [],host_contact={'can_initiate':kind=='active','initiate_phases':['night'] if kind=='active' else [],'reply_allowed':True})
        def refs(actor):return actor.get(registry).json()['channels']
        def ref(actor,kind,team=None):return next(item for item in refs(actor) if item['kind']==kind and (team is None or item['team_label']==team))
        def url(item):return registry+'/'+item['id']
        def items(actor,item):
            response=actor.get(url(item)+'/timeline',params={'limit':50});assert response.status_code==200,response.text
            return response.json()['items']
        def advance(body=None):
            current=host.get(base).json()
            body=body or {'client_request_id':str(uuid4()),'expected_phase_type':current['phase_type'],'expected_round_number':current['round_number']}
            post(host,base+'/game/advance',**body);return body
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path='/root/.cache/ms-playwright/chromium-1091/chrome-linux/chrome',args=['--no-sandbox','--disable-dev-shm-usage'])
            pages={};frames={}
            def page_for(actor):
                context=browser.new_context(viewport={'width':1440,'height':900})
                context.add_cookies([{'name':'ma_soi_session','value':actor.cookies['ma_soi_session'],'url':WEB,'httpOnly':True}])
                context.add_init_script("localStorage.setItem('ma-soi-active-room',"+json.dumps(rid)+')')
                page=context.new_page();page.set_default_timeout(15000);frames[page]=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                def socket_open(socket):
                    def receive(data):
                        try:frames[page].append(json.loads(data))
                        except (ValueError,TypeError):pass
                    socket.on('framereceived',receive)
                page.on('websocket',socket_open);page.goto(WEB+'/#chat/general');page.locator('#chat-text').wait_for()
                return page
            lobby=page_for(actors[1])
            def send(page,text):
                box=page.get_by_label('Nội dung tin nhắn',exact=True);box.fill(text);box.press('Enter');expect(box).to_have_value('')
            def row(page,text):return page.locator('.u3-message').filter(has=page.locator('.u3-message-content > p').filter(has_text=text))
            def go(page,route):page.evaluate('(route)=>location.hash=route',route);page.locator('.u3-timeline').wait_for()
            send(lobby,'Chat khi còn ở sảnh')
            response=host.patch(base+'/settings',json={'name':room['name'],'seat_limit':4,'registration_open':False},headers={'Origin':WEB});assert response.status_code==200
            assignments=post(host,base+'/roles/distribute-random');post(host,base+'/game/start')
            by_id={uid:actor for uid,actor in zip(ids,actors)}
            wolves=[row['user_id'] for row in assignments if row['role']['name']=='Sói F'];aid,bid=wolves
            cid=next(row['user_id'] for row in assignments if row['role']['name']=='Làng F')
            did=next(row['user_id'] for row in assignments if row['role']['name']=='Bị động F')
            a,b,c,d=[by_id[uid] for uid in (aid,bid,cid,did)]
            # Reuse the lobby page if its randomized role is one of the tracked actors.
            tracked={aid:a,bid:b,did:d}
            for uid,actor in tracked.items():pages[uid]=lobby if actor is actors[1] else page_for(actor)
            ap,bp,dp=[pages[uid] for uid in (aid,bid,did)]
            expect(ap.locator('.room-channel-header')).to_contain_text('Ngày 0')
            send(ap,'Chat chung Ngày 0');expect(row(bp,'Chat chung Ngày 0')).to_have_count(1)
            for actor in (a,d):
                team=ref(actor,'team');assert not team['capabilities']['send']
                response=actor.post(url(team)+'/messages',json={'client_request_id':str(uuid4()),'text':'Gửi sai pha'},headers={'Origin':WEB});assert response.status_code==403
            passed('F1-lobby-day-zero-common-chat-and-both-teams-readonly-in-day')
            go(dp,'#chat/dm');expect(dp.get_by_label('Nội dung tin nhắn',exact=True)).to_have_count(0)
            assert d.post(base+'/role-requests',json={'client_request_id':str(uuid4()),'text':'Bị động không chủ động'},headers={'Origin':WEB}).status_code==403
            private_a=command(host,base+'/game/players/'+aid+'/private-messages',text='DM riêng cho Sói')
            private_d=command(host,base+'/game/players/'+did+'/private-messages',text='DM riêng cho role bị động')
            go(ap,'#chat/dm');expect(row(ap,'DM riêng cho Sói')).to_have_count(1)
            expect(row(dp,'DM riêng cho role bị động')).to_have_count(1)
            send(dp,'Bị động trả lời quản trò');send(ap,'Sói trả lời quản trò')
            assert not any('DM riêng cho role bị động' in item['text'] for item in items(a,ref(a,'moderator_dm')))
            assert not any('DM riêng cho Sói' in item['text'] for item in items(d,ref(d,'moderator_dm')))
            own_d=ref(d,'moderator_dm');assert b.get(url(own_d)+'/timeline').status_code==404
            target=row(dp,'DM riêng cho role bị động');target.hover();target.get_by_label('Thêm reaction cho tin của Quản trò',exact=True).click()
            dp.get_by_label('Tìm emoji',exact=True).fill('👨‍👩‍👧‍👦');dp.locator('.u3-emoji-dialog [data-emoji]').first.click()
            expect(target.get_by_role('button',name=re.compile('^Reaction 👨‍👩‍👧‍👦:'))).to_have_text('👨‍👩‍👧‍👦1')
            passed('F1-F3-two-scoped-dms-passive-can-reply-but-not-request-and-native-family-emoji-roundtrips')
            advance();go(ap,'#chat/team/'+quote('Đội Sói'));go(bp,'#chat/team/'+quote('Đội Sói'));go(dp,'#chat/team/'+quote('Đội Làng'))
            send(ap,'Tin Sói đêm đầu');expect(row(bp,'Tin Sói đêm đầu')).to_have_count(1)
            send(dp,'Tin Làng trước đổi đội')
            wolf=ref(a,'team','Đội Sói');village=ref(d,'team','Đội Làng')
            assert c.get(url(wolf)+'/timeline').status_code==404 and b.get(url(village)+'/timeline').status_code==404
            assert any(item['text']=='Tin Làng trước đổi đội' for item in items(c,village))
            go(ap,'#chat/dm')
            request=command(a,base+'/role-requests',text='Yêu cầu dùng role trong đêm')
            command(host,base+'/role-requests/'+request['id']+'/review',status='accepted',reply_text='Xác nhận trong DM đúng người')
            expect(ap.locator('.u3-request-reply')).to_contain_text('Xác nhận trong DM đúng người')
            assert not any(item.get('request') for item in items(b,ref(b,'moderator_dm')))
            passed('F1-two-teams-send-at-night-and-active-request-review-stays-in-its-own-dm')
            command(host,base+'/game/players/'+aid+'/actions',action='change_team',text='Đội Làng')
            go(ap,'#chat/team/'+quote('Đội Làng'))
            expect(ap.get_by_label('Nội dung tin nhắn',exact=True)).to_be_visible()
            assert not any(item['text']=='Tin Làng trước đổi đội' for item in items(a,ref(a,'team','Đội Làng')))
            send(bp,'Sói sau khi bạn rời đội');send(dp,'Làng sau khi bạn vào đội')
            expect(row(ap,'Làng sau khi bạn vào đội')).to_have_count(1)
            assert not any(item['text']=='Sói sau khi bạn rời đội' for item in items(a,ref(a,'team','Đội Sói')))
            assert not ref(a,'team','Đội Sói')['capabilities']['send']
            old_source=next(item['source'] for item in items(a,ref(a,'team','Đội Sói')) if item['text']=='Tin Sói đêm đầu')
            assert a.put(url(wolf)+'/items/'+old_source['kind']+'/'+old_source['id']+'/reactions',json={'client_request_id':str(uuid4()),'emoji':'🐺'},headers={'Origin':WEB}).status_code==403
            passed('F1-F3-team-change-keeps-old-recipient-history-no-new-old-team-delivery-or-new-team-backfill')
            response=host.patch(base+'/chat/players/'+aid+'/mute',json={'client_request_id':str(uuid4()),'muted':True,'reason':'Checkpoint F'},headers={'Origin':WEB});assert response.status_code==200
            expect(ap.get_by_label('Nội dung tin nhắn',exact=True)).to_have_count(0)
            assert a.post(url(ref(a,'team','Đội Làng'))+'/messages',json={'client_request_id':str(uuid4()),'text':'Bypass mute'},headers={'Origin':WEB}).status_code==403
            response=host.patch(base+'/chat/players/'+aid+'/mute',json={'client_request_id':str(uuid4()),'muted':False,'reason':'Đã kiểm tra'},headers={'Origin':WEB});assert response.status_code==200
            expect(ap.get_by_label('Nội dung tin nhắn',exact=True)).to_be_visible()
            before=d.get(base).json();catalog_before=d.get(registry).json()
            command(host,base+'/game/players/'+cid+'/actions',action='kill')
            command(host,base+'/game/players/'+cid+'/announce',publish_notice=False,expected_is_alive=False,public_message='Tin sẽ bị nuốt',publish_timing='next_phase')
            command(host,base+'/game/players/'+cid+'/publication-disposition',decision='skip',reason='Role nuốt thông báo')
            assert d.get(base).json()==before and d.get(registry).json()==catalog_before
            assert host.get(base+'/game/events/scheduled').json()==[]
            advance();assert next(member for member in d.get(base).json()['members'] if member['user_id']==cid)['public_is_alive']
            announcements=ref(d,'announcement');assert not any('Tin sẽ bị nuốt' in item['text'] for item in items(d,announcements))
            passed('F1-F6-mute-rechecks-api-and-hidden-death-plus-eaten-schedule-leave-other-public-views-unchanged')
            go(ap,'#chat/vote');go(dp,'#chat/vote')
            public=command(host,base+'/votes',visibility='public')['vote_round_id']
            expect(ap.locator('.v4-vote-state')).to_contain_text('Công khai')
            ap.get_by_label('Chọn người hoặc bỏ qua',exact=True).select_option(bid);ap.get_by_role('button',name='Chốt phiếu',exact=True).click()
            expect(row(dp,'vote Người thử F')).to_have_count(1)
            dp.get_by_label('Chọn người hoặc bỏ qua',exact=True).select_option('skip');dp.get_by_role('button',name='Chốt phiếu',exact=True).click()
            expect(row(ap,'bỏ qua')).to_have_count(1);command(host,base+'/votes/'+public+'/close')
            secret=command(host,base+'/votes',visibility='secret')['vote_round_id']
            expect(ap.locator('.v4-vote-state')).to_contain_text('Bí mật')
            vote_ref=ref(a,'vote');page=a.get(url(vote_ref)+'/timeline',params={'round_id':secret}).json()
            baseline=a.get(base).json()['version'];frame_count=sum(frame.get('type')=='invalidation' for frame in frames[ap])
            for choice in ('target','skip','withdraw'):
                command(c,vote_api+'/'+secret+'/ballots',choice=choice,expected_visibility='secret',**({'target_user_id':aid} if choice=='target' else {}))
            ap.wait_for_timeout(800)
            assert a.get(base).json()['version']==baseline
            assert sum(frame.get('type')=='invalidation' for frame in frames[ap])==frame_count
            assert a.get(url(vote_ref)+'/changes',params={'round_id':secret,'cursor':page['next_changes']}).json()=={'changes':[],'next_changes':page['next_changes'],'has_more':False}
            command(host,base+'/votes/'+secret+'/close')
            passed('F4-F5-same-game-public-then-secret-hidden-dead-player-votes-by-public-life-without-observer-signals')
            command(host,base+'/game/players/'+cid+'/announce',publish_notice=False,expected_is_alive=False)
            assert not next(member for member in d.get(base).json()['members'] if member['user_id']==cid)['public_is_alive']
            literal='Tin thường <img src=x onerror=alert(1)> 👨‍👩‍👧‍👦'
            members=d.get(base).json()['members'];command(host,url(announcements)+'/messages',text=literal)
            assert d.get(base).json()['members']==members
            go(dp,'#chat/announcements');expect(row(dp,literal)).to_have_count(1)
            assert dp.locator('.u3-message-content img,.u3-message-content script').count()==0
            assert not any('đã chết' in item['text'] for item in items(d,announcements))
            passed('F3-F6-roster-only-publication-and-literal-announcement-do-not-change-each-other')
            command(host,base+'/game/players/'+cid+'/actions',action='revive')
            command(host,base+'/game/players/'+cid+'/announce',publish_notice=False,expected_is_alive=True,public_message='Trở lại khi sang đêm',publish_timing='next_phase')
            body=advance();advance(body)
            expect(row(dp,'Trở lại khi sang đêm')).to_have_count(1)
            assert sum(item['text']=='Trở lại khi sang đêm' for item in items(d,announcements))==1
            assert next(member for member in d.get(base).json()['members'] if member['user_id']==cid)['public_is_alive']
            command(host,base+'/game/content/'+private_d['event_id']+'/revisions',action='edit',text='DM riêng đã sửa để kiểm tra audit')
            command(host,base+'/game/content/'+private_d['event_id']+'/revisions',action='delete')
            command(host,base+'/game/finish',result_label='Checkpoint F hoàn tất',result_reason='Ván tích hợp đầy đủ')
            expect(ap.get_by_text('Đã kết thúc · Chỉ đọc',exact=True).first).to_be_visible()
            go(ap,'#chat/dm/'+did)
            deleted=ap.locator('.u3-message').filter(has=ap.get_by_text('Tin nhắn đã xóa',exact=True))
            expect(deleted).to_have_count(1);deleted.locator('summary').click()
            expect(deleted.get_by_text('DM riêng cho role bị động',exact=True)).to_be_visible()
            expect(deleted.get_by_text('DM riêng đã sửa để kiểm tra audit',exact=True)).to_be_visible()
            assert not ap.locator('.u3-react-trigger').count()
            document=a.get(base+'/transcript/export',params={'format':'json'}).json()
            exported=list(csv.DictReader(StringIO(a.get(base+'/transcript/export',params={'format':'csv'}).text)))
            assert [item['id'] for item in document['events']]==[item['id'] for item in exported]
            kinds={item['kind'] for item in document['events']}
            assert {'player.change_team','chat.mute_changed','player.publication_disposition_decided','vote.ballot_published','vote.ballot_submitted','event.scheduled_announcement_cancelled','content.revision_decided'}.issubset(kinds)
            out=ROOT/'docs/checkpoint-f/screenshots';out.mkdir(parents=True,exist_ok=True);ap.screenshot(path=str(out/'postgame-dm-audit.png'))
            passed('F6-F7-scheduled-revival-publishes-once-postgame-unifies-private-audit-and-json-csv-order')
            assert not errors,errors;browser.close()
        result={'scope':'Checkpoint F integrated game: Chromium, HTTP/WebSocket, PostgreSQL14, four players/two teams',
            'checks':[{'case':case,'result':'pass'} for case in checks],'page_errors':errors}
        (ROOT/'docs/checkpoint-f/browser-results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({'checkpoint_f_checks_passed':len(checks),'page_errors':errors}),flush=True)
    finally:
        if rid:
            with psycopg.connect(os.environ['DATABASE_URL'].replace('postgresql+psycopg://','postgresql://')) as db:
                db.execute('DELETE FROM rooms WHERE id=%s',(rid,))
                for uid in ids:db.execute('DELETE FROM users WHERE id=%s',(uid,))
        for actor in actors:actor.close()


if __name__=='__main__':main()
