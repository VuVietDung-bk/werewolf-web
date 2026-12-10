"""SQL.2 real-browser regressions in a fresh owned DB/API/Redis/worker/preview."""
import argparse
import base64
import json
import os
from pathlib import Path
import socket
import subprocess
import time
from urllib.parse import urlsplit,urlunsplit,parse_qs,urlencode
from uuid import uuid4

import httpx
import psycopg
from psycopg import sql
from playwright.sync_api import sync_playwright,expect,Error as BrowserError
from run_checkpoint_g_load import ROOT,PYTHON,Services,provenance,file_fingerprint,API,WEB,REDIS


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--api-workers',type=int,choices=(1,2,4,8,10,16),default=1)
    parser.add_argument('--api-pool-size',type=int,help='Override retained fixture pool, overflow0; app defaults stay unchanged')
    parser.add_argument('--outbox-pool-size',type=int,default=10)
    parser.add_argument('--outbox-pool-overflow',type=int,default=10)
    parser.add_argument('--extended',action='store_true',help='SQL.KT2 cross-feature metadata/receipt and real corrupted-cursor regressions')
    parser.add_argument('--ack-replies',action='store_true',help='Verify native ACK/read-state reply and 204 fallback on the actual production UI')
    from checkpoint_g_proxy import add_proxy_arguments,validate_proxy_arguments
    add_proxy_arguments(parser)
    args=parser.parse_args()
    validate_proxy_arguments(parser,args)
    api_url='http://127.0.0.1:8029' if args.api_routing=='nginx' else API
    if args.api_workers in (4,8,10,16) and args.api_pool_size is None:
        parser.error('Four/eight/ten/sixteen workers require an explicit retained pool size, overflow0')
    if args.report.exists():parser.error('Choose a new report; existing evidence is never overwritten')
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('localhost','127.0.0.1') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':parser.error('Use disposable ma_soi_ux2 at localhost:55432 only')
    for port in (8028,*([8029] if args.api_routing=='nginx' else []),4178,56380,*(8031+i for i in range(args.api_workers))):
        with socket.socket() as s:
            s.settimeout(.2)
            if s.connect_ex(('127.0.0.1',port))==0:parser.error(f'Port {port} already in use')
    nonce=uuid4().hex[:12];name='ma_soi_load_g_'+nonce
    admin_url=urlunsplit(parsed._replace(scheme='postgresql',path='/postgres'))
    url=urlunsplit(parsed._replace(path='/'+name))
    env={**os.environ,'DATABASE_URL':url,'APP_ENV':'local','APP_ORIGINS':WEB,'REDIS_URL':REDIS,
         'API_PROXY_TARGET':api_url,'CHECKPOINT_G_BROWSER':'1','PYTHONPATH':str(ROOT/'backend'),
         'CHAT_CURSOR_KEYS':json.dumps({'sql2test':base64.b64encode(os.urandom(32)).decode()}),'CHAT_CURSOR_ACTIVE_KEY':'sql2test'}
    from app.db.pool_config import PoolSettings
    api_pool=PoolSettings(args.api_pool_size,0) if args.api_pool_size is not None else PoolSettings(10,0) if args.api_workers==2 else None
    outbox_pool=PoolSettings(args.outbox_pool_size,args.outbox_pool_overflow)
    services=Services(env,nonce,api_workers=args.api_workers,api_pool=api_pool,outbox_pool=outbox_pool,api_routing=args.api_routing,nginx_bin=args.nginx_bin,websocket_routing=args.websocket_routing);created=False;checks=[];errors=[];requests=[];ids=[];rid=None;page=None
    actors=[httpx.Client(base_url=api_url,trust_env=False,timeout=10) for _ in range(3)];host,a,b=actors
    result={'result':'fail'}
    def passed(case):checks.append({'case':case,'result':'pass'});print('SQL.2 browser passed: '+case,flush=True)
    def post(actor,path,**body):
        r=actor.post(path,json=body or None,headers={'Origin':WEB});assert r.status_code in (200,201),(path,r.status_code,r.text[:200]);return r.json()
    def cmd(actor,path,**body):return post(actor,path,client_request_id=str(uuid4()),**body)
    def get(actor,path):
        r=actor.get(path);assert r.status_code==200,(path,r.status_code);return r.json()
    def until(fn,timeout=12):
        end=time.monotonic()+timeout
        while not fn():
            if time.monotonic()>end:raise AssertionError('Browser state did not converge')
            page.wait_for_timeout(80)
    def send(text):return cmd(host,base+'/chat/messages',channel='common',text=text)
    def release(item):
        route,response=item
        try:route.fulfill(response=response)
        except BrowserError:pass  # Browser already aborted the obsolete generation.
    try:
        with psycopg.connect(admin_url,autocommit=True) as admin:admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        created=True
        from check_connection_budget import inspect_limits,plan
        with psycopg.connect(url.replace('postgresql+psycopg://','postgresql://',1)) as db:
            budget=plan(inspect_limits(db),api_workers=args.api_workers,
                        api_pool=services.api_pool,outbox_pool=services.outbox_pool)
        if budget['result']!='pass':raise RuntimeError('Fixture connection budget exceeds available slots')
        subprocess.run([str(ROOT/'.venv/bin/alembic'),'-c','backend/alembic.ini','upgrade','head'],env=env,check=True,capture_output=True)
        services.start()
        for actor,label in zip(actors,['Host SQL2','An SQL2','Bình SQL2']):ids.append(post(actor,'/api/auth/guest',display_name=label)['id'])
        room=post(host,'/api/rooms',name='SQL2 fixture',seat_limit=2);rid=room['id'];base='/api/rooms/'+rid;v2='/api/v2/rooms/'+rid+'/channels'
        for actor in (a,b):post(actor,'/api/rooms/join',code=room['code'],accept_postgame_transcript=True)
        post(host,base+'/roles',name='SQL2 role',description='Metadata behavior fixture',faction_label='Làng',seer_result='Làng',quantity=2,
            role_kind='active',request_phases=['day','night'],host_contact={'can_initiate':True,'initiate_phases':['day','night'],'reply_allowed':True})
        assert host.patch(base+'/settings',json={'name':room['name'],'seat_limit':2,'registration_open':False},headers={'Origin':WEB}).status_code==200
        post(host,base+'/roles/distribute-random');post(host,base+'/game/start')
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path='/root/.cache/ms-playwright/chromium-1091/chrome-linux/chrome',args=['--no-sandbox','--disable-dev-shm-usage'])
            def new_page(route='#chat/general',mobile=False,actor=a):
                context=browser.new_context(viewport={'width':390,'height':844} if mobile else {'width':1440,'height':900})
                context.add_cookies([{'name':'ma_soi_session','value':actor.cookies['ma_soi_session'],'url':WEB,'httpOnly':True}])
                context.add_init_script("localStorage.setItem('ma-soi-active-room',"+json.dumps(rid)+')')
                context.add_init_script('window.__sql2Sockets=[];window.__sql2DropWS=false;const NativeSocket=window.WebSocket;window.WebSocket=class extends NativeSocket{constructor(...args){if(window.__sql2DropWS)throw Error("test offline");super(...args);window.__sql2Sockets.push(this)}}')
                p=context.new_page();p.set_default_timeout(12000)
                p.on('pageerror',lambda error:errors.append(str(error)))
                def requested(r):
                    item={'method':r.method,'path':urlsplit(r.url).path}
                    if r.method=='POST' and item['path'].endswith('/read'):
                        item['read']=r.post_data_json
                        item['include_read_state']=parse_qs(urlsplit(r.url).query).get('include_read_state')==['true']
                    requests.append(item)
                p.on('request',requested)
                p.goto(WEB+'/'+route);p.locator('.room-live-state[data-state=live]').wait_for();return p
            page=new_page();page.locator('#chat-text').wait_for()
            mobile=new_page(mobile=True);mobile.locator('#chat-text').wait_for()
            assert not any(r['path'].endswith('/chat/context') or r['path']==v2 for r in requests)
            for p in (page,mobile):assert p.evaluate('window.__sql2Sockets.filter(s=>s.readyState===1).length')==1
            mobile.close()
            # Actual production policy: ordinary known content at slowmode0
            # patches badges. Three separately anchored events must not each
            # reconstruct the catalog. Allow one unchanged6s fallback poll.
            before_snapshot=sum(r['path']==v2+'/snapshot' for r in requests)
            before_reads=sum(r['path']==v2+'/read-state' for r in requests)
            for index,actor in enumerate((a,b,a)):
                text=f'SQL badge-only known common {index}'
                cmd(actor,base+'/chat/messages',channel='common',text=text)
                page.get_by_text(text,exact=True).wait_for(timeout=3000)
                page.wait_for_timeout(350)
            metadata_selection={'ordinary_events':3,
                'snapshot_requests':sum(r['path']==v2+'/snapshot' for r in requests)-before_snapshot,
                'read_state_requests':sum(r['path']==v2+'/read-state' for r in requests)-before_reads}
            assert metadata_selection['snapshot_requests']<=1,metadata_selection
            assert metadata_selection['read_state_requests']>0,metadata_selection
            passed('desktop-mobile-use-snapshot-without-legacy-paired-rpcs-and-one-socket-each')
            if args.ack_replies:
                # Synchronize against a real unchanged fallback poll. This
                # leaves almost six seconds before its next tick, so a quiet
                # ACK window cannot be confused with periodic metadata work.
                common=next(c for c in get(a,v2)['channels'] if c['kind']=='common')
                badge=page.locator('.room-sidebar').get_by_role('button',name='general',exact=False).get_by_label('Có tin mới')
                ack_path=v2+'/'+common['id']+'/read'
                def quiet_snapshot():
                    response=page.wait_for_event('response',predicate=lambda r:urlsplit(r.url).path==v2+'/snapshot' and r.status==200,timeout=9000)
                    response.body()
                    page.evaluate('()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
                def metadata_since(index):
                    return [r for r in requests[index:] if r['method']=='GET' and r['path'] in (v2+'/snapshot',v2+'/read-state')]
                def show_modal():
                    page.evaluate('const d=document.createElement("dialog");d.id="ack-proof-modal";document.body.append(d);d.showModal()')
                def close_modal():
                    page.evaluate('document.querySelector("#ack-proof-modal").close();document.querySelector("#ack-proof-modal").remove()')
                show_modal()
                cmd(b,base+'/chat/messages',channel='common',text='Native ACK reply clears the actual badge')
                page.get_by_text('Native ACK reply clears the actual badge',exact=True).wait_for()
                expect(badge).to_have_count(1)
                quiet_snapshot();start=len(requests)
                with page.expect_response(lambda r:urlsplit(r.url).path==ack_path and r.request.method=='POST') as native:
                    close_modal()
                response=native.value;response.body()
                assert response.status==200 and parse_qs(urlsplit(response.url).query).get('include_read_state')==['true']
                payload=response.json();assert set(payload)=={'unread_channel_ids'} and common['id'] not in payload['unread_channel_ids']
                expect(badge).to_have_count(0)
                page.wait_for_timeout(700)
                assert not metadata_since(start),metadata_since(start)
                passed('ACK-native200-applies-read-state-to-real-badge-without-extra-metadata-RPC')
                show_modal()
                cmd(b,base+'/chat/messages',channel='common',text='ACK204 retains the bounded read-state fallback')
                page.get_by_text('ACK204 retains the bounded read-state fallback',exact=True).wait_for()
                expect(badge).to_have_count(1)
                quiet_snapshot();downgraded=[]
                def reply204(route):
                    actual=route.fetch()
                    assert actual.status==200
                    downgraded.append(actual.json())
                    route.fulfill(status=204,headers={'content-length':'0'},body='')
                pattern_ack='**'+ack_path+'*'
                page.route(pattern_ack,reply204);start=len(requests)
                with page.expect_response(lambda r:urlsplit(r.url).path==v2+'/read-state' and r.status==200) as fallback:
                    close_modal()
                fallback.value.body()
                expect(badge).to_have_count(0)
                page.wait_for_timeout(700);page.unroute(pattern_ack,reply204)
                calls=metadata_since(start)
                assert len(downgraded)==1 and len(calls)==1 and calls[0]['path']==v2+'/read-state',(downgraded,calls)
                passed('ACK204-from-committed-backend-triggers-one-fallback-RPC-and-clears-real-badge')
            if args.extended:
                # Separate DM/death effects must not alter another player's metadata.
                bob=new_page('#chat/dm',actor=b)
                before=get(a,v2+'/snapshot')
                cmd(host,base+f'/game/players/{ids[2]}/private-messages',text='SQL3 private to Bob')
                bob.get_by_text('SQL3 private to Bob',exact=True).wait_for()
                cmd(host,base+f'/game/players/{ids[2]}/actions',action='kill')
                assert next(m for m in get(a,base)['members'] if m['user_id']==ids[2])['public_is_alive']
                assert get(a,v2+'/snapshot')==before
                cmd(host,base+f'/game/players/{ids[2]}/actions',action='revive')
                bob.close();passed('KT2-dm-and-unpublished-death-do-not-change-unrelated-player-metadata')
                refs=get(a,v2+'/snapshot')['channels'];vote=next(c for c in refs if c['kind']=='vote')
                public=cmd(host,base+'/votes',visibility='public')
                cmd(b,'/api/v2/rooms/'+rid+'/votes/'+public['vote_round_id']+'/ballots',choice='skip',expected_visibility='public')
                page.evaluate("location.hash='#chat/vote'")
                public_item=next(item for item in get(a,v2+'/'+vote['id']+'/timeline')['items'] if item['author']['id']==ids[2])
                page.locator('.u3-message[data-item-key="'+public_item['id']+'"]').wait_for()
                cmd(host,base+'/votes/'+public['vote_round_id']+'/close')
                secret=cmd(host,base+'/votes',visibility='secret')
                latest=get(a,v2+'/'+vote['id']+'/timeline')['items'][-1]['text']
                page.get_by_text(latest,exact=True).wait_for()
                until(lambda:vote['id'] not in get(a,v2+'/read-state')['unread_channel_ids'])
                snapshot=get(a,v2+'/snapshot');items=get(a,v2+'/'+vote['id']+'/timeline')['items']
                cmd(b,'/api/v2/rooms/'+rid+'/votes/'+secret['vote_round_id']+'/ballots',choice='skip',expected_visibility='secret')
                assert get(a,v2+'/snapshot')==snapshot
                assert get(a,v2+'/'+vote['id']+'/timeline')['items']==items
                cmd(host,base+'/votes/'+secret['vote_round_id']+'/close')
                passed('KT2-public-vote-renders-and-secret-ballot-does-not-change-peer-metadata-or-timeline')
                notice=next(c for c in refs if c['kind']=='announcement')
                sent=cmd(host,v2+'/'+notice['id']+'/messages',text='SQL3 public notice')
                page.evaluate("location.hash='#chat/announcements'")
                page.get_by_text('SQL3 public notice',exact=True).wait_for()
                until(lambda:notice['id'] not in get(a,v2+'/read-state')['unread_channel_ids'])
                cmd(host,v2+f"/{notice['id']}/items/announcement/{sent['id']}/revisions",action='delete')
                expect(page.get_by_text('SQL3 public notice',exact=True)).to_have_count(0)
                passed('KT2-notice-creation-deletion-and-visible-read-badge-stay-in-sync')
                old=send('SQL3 older source');new=send('SQL3 newest source')
                common=next(c for c in refs if c['kind']=='common');sources=get(a,v2+'/'+common['id']+'/timeline')['items']
                first=next(i for i in sources if i['text']=='SQL3 older source')['source']['id']
                last=next(i for i in sources if i['text']=='SQL3 newest source')['source']['id']
                page.evaluate("location.hash='#chat/general'");page.get_by_text('SQL3 newest source',exact=True).wait_for()
                until(lambda:common['id'] not in get(a,v2+'/read-state')['unread_channel_ids'])
                path=v2+'/'+common['id']+'/items/chat/'
                cmd(host,path+first+'/revisions',action='edit',text='SQL3 edited older source')
                assert any(i['text']=='SQL3 edited older source' for i in get(a,v2+'/'+common['id']+'/timeline')['items']), 'Edit missing in server snapshot'
                page.locator('.u3-message-content > p').filter(has_text='SQL3 edited older source').wait_for()
                r=a.put(api_url+path+first+'/reactions',json={'client_request_id':str(uuid4()),'emoji':'👍'},headers={'Origin':WEB});assert r.status_code==200
                state=next(c for c in get(a,v2+'/snapshot')['channels'] if c['id']==common['id'])
                assert not state['unread'] and state['last_activity_id']=='chat:'+last
                cmd(host,path+last+'/revisions',action='delete')
                expect(page.get_by_text('SQL3 newest source',exact=True)).to_have_count(0)
                state=next(c for c in get(a,v2+'/snapshot')['channels'] if c['id']==common['id'])
                assert not state['unread'] and state['last_activity_id']=='chat:'+first
                passed('KT2-edit-reaction-delete-keep-creation-unread-and-latest-source-fallback')
                for index in range(40):
                    cmd(host,base+f'/game/players/{ids[1]}/private-messages',text=f'SQL3 history {index:02d} · '+'Nội dung để cuộn. '*25)
                page.evaluate("location.hash='#chat/dm'");page.locator('#chat-text').wait_for()
                request=cmd(a,base+'/role-requests',text='SQL3 role request')
                page.get_by_text('SQL3 role request',exact=True).wait_for()
                key='role_request:'+request['id']
                def receipts():return {r['read'].get('read_receipt') for r in requests if r.get('read',{}).get('visible_item_id')==key}
                until(lambda:len(receipts())>=1)
                cmd(host,base+'/role-requests/'+request['id']+'/review',status='accepted',reply_text='SQL3 reviewed')
                page.locator('.u3-request-reply').filter(has_text='SQL3 reviewed').wait_for()
                until(lambda:len(receipts())>=2)
                assert None not in receipts()
                passed('KT2-role-request-review-acks-new-receipt-version-in-real-dom')
                timeline=page.locator('.u3-timeline')
                loaded=int(timeline.get_attribute('data-loaded-count'))
                timeline.evaluate('(root)=>{root.scrollTop=0;root.dispatchEvent(new Event("scroll"))}')
                page.get_by_role('button',name='Xem tin cũ hơn',exact=True).click()
                until(lambda:int(timeline.get_attribute('data-loaded-count'))>loaded)
                timeline.evaluate('(root)=>{root.scrollTop=0;root.dispatchEvent(new Event("scroll"))}')
                page.locator('.u3-message-content > p').filter(has_text='SQL3 history 00').wait_for()
                loaded=int(timeline.get_attribute('data-loaded-count'))
                cmd(host,base+f'/game/players/{ids[1]}/private-messages',text='SQL3 unseen arrival below history')
                until(lambda:int(timeline.get_attribute('data-loaded-count'))>loaded)
                dm=next(c for c in get(a,v2+'/snapshot')['channels'] if c['kind']=='moderator_dm')
                unseen=dm['last_activity_id'];assert dm['unread']
                page.wait_for_timeout(700)
                assert dm['id'] in get(a,v2+'/read-state')['unread_channel_ids']
                assert not any(r.get('read',{}).get('visible_item_id')==unseen for r in requests)
                passed('KT2-scroll-loads-older-history-without-acking-new-unseen-arrival')
                page.evaluate("location.hash='#chat/general'")
                page.locator('.u3-message-content > p').filter(has_text='SQL3 edited older source').wait_for()
                page.locator('#chat-text').fill('SQL3 draft survives cursor resync')
                corrupt=[]
                def corrupt_once(route):
                    if corrupt:route.continue_();return
                    query=parse_qs(urlsplit(route.request.url).query);token=query['cursor'][0]
                    query['cursor']=[token[:30]+('A' if token[30]!='A' else 'B')+token[31:]]
                    response=route.fetch(url=urlsplit(route.request.url)._replace(query=urlencode(query,doseq=True)).geturl())
                    assert response.status==409 and response.json()['detail']['code']=='chat_resync_required'
                    corrupt.append(True);route.fulfill(response=response)
                before_timeline=sum(r['path'].endswith('/timeline') for r in requests)
                page.route('**/channels/*/changes*',corrupt_once)
                until(lambda:bool(corrupt),timeout=8)
                until(lambda:sum(r['path'].endswith('/timeline') for r in requests)>before_timeline)
                page.locator('.u3-message-content > p').filter(has_text='SQL3 edited older source').wait_for()
                expect(page.locator('#chat-text')).to_have_value('SQL3 draft survives cursor resync')
                page.unroute('**/channels/*/changes*',corrupt_once)
                passed('KT2-real-corrupted-cursor-resyncs-fresh-history-and-preserves-draft')
            held=[];pattern='**'+v2+'/snapshot'
            def hold_once(route):
                if not held:held.append((route,route.fetch()))
                else:route.continue_()
            page.route(pattern,hold_once)
            # Hold a real full fallback snapshot before sending: timeline
            # freshness must remain independent even with that RPC in flight.
            until(lambda:bool(held))
            send('Timeline independent of slow metadata')
            page.get_by_text('Timeline independent of slow metadata',exact=True).wait_for(timeout=3000)
            assert held
            passed('selected-timeline-renders-while-metadata-response-is-held')
            # This snapshot allows sending. Revoke while it is pending: the new
            # urgent request must not wait for it, and its late result is inert.
            mute=base+'/chat/players/'+ids[1]+'/mute'
            r=host.patch(mute,json={'client_request_id':str(uuid4()),'muted':True,'reason':'Authority race'},headers={'Origin':WEB});assert r.status_code==200
            expect(page.locator('#chat-text')).to_have_count(0,timeout=4000)
            until(lambda:any(r['path']==v2+'/snapshot' for r in requests))
            page.wait_for_timeout(300);release(held[0]);page.wait_for_timeout(300)
            assert page.locator('#chat-text').count()==0
            page.unroute(pattern,hold_once)
            r=host.patch(mute,json={'client_request_id':str(uuid4()),'muted':False,'reason':'Restore'},headers={'Origin':WEB});assert r.status_code==200
            page.locator('#chat-text').wait_for()
            passed('urgent-mute-aborts-stale-snapshot-and-late-response-cannot-enable-send')
            # Read a visible prefix in one tab; the other tab sits in a DM and
            # learns the server checkpoint through the bounded fallback snapshot.
            second=new_page('#chat/dm')
            page.evaluate('const d=document.createElement("dialog");d.id="sql2-modal";document.body.append(d);d.showModal()')
            send('Unread until actually visible')
            common=next(c for c in get(a,v2)['channels'] if c['kind']=='common')
            until(lambda:common['id'] in get(a,v2+'/read-state')['unread_channel_ids'])
            until(lambda:second.locator('.room-sidebar').get_by_role('button',name='general',exact=False).get_by_label('Có tin mới').count()>0)
            page.evaluate('document.querySelector("#sql2-modal").close()')
            until(lambda:common['id'] not in get(a,v2+'/read-state')['unread_channel_ids'])
            until(lambda:second.locator('.room-sidebar').get_by_role('button',name='general',exact=False).get_by_label('Có tin mới').count()==0,timeout=10)
            assert any(r['path']==v2+'/read-state' for r in requests)
            second.close();passed('modal-visible-prefix-ack-read-state-and-two-tabs-converge-without-full-ack-refresh')
            # Fail closed on metadata errors and recover by bounded polling.
            page.route(pattern,lambda route:route.fulfill(status=503,json={'detail':'SQL2 metadata offline'}))
            send('Force metadata failure')
            page.locator('.chat-panel .form-message').filter(has_text='SQL2 metadata offline').wait_for()
            assert page.locator('#chat-text').count()==0
            page.unroute(pattern);page.locator('#chat-text').wait_for(timeout=9000)
            passed('snapshot-failure-removes-stale-controls-and-six-second-poll-recovers')
            page.evaluate('window.__sql2DropWS=true;for(const s of window.__sql2Sockets)s.close()')
            page.wait_for_timeout(300);send('Fallback without websocket hints')
            page.get_by_text('Fallback without websocket hints',exact=True).wait_for(timeout=10000)
            page.evaluate('window.__sql2DropWS=false');page.locator('.room-live-state[data-state=live]').wait_for(timeout=12000)
            assert page.evaluate('window.__sql2Sockets.filter(s=>s.readyState===1).length')==1
            passed('websocket-loss-keeps-timeline-polling-and-reconnects-one-live-socket')
            post(host,base+'/game/advance',expected_phase_type='day',expected_round_number=0)
            expect(page.locator('#chat-text')).to_have_count(0,timeout=4000)
            post(host,base+'/game/advance',expected_phase_type='night',expected_round_number=1)
            page.locator('#chat-text').wait_for(timeout=4000)
            passed('phase-changes-refresh-permissions-without-waiting-for-normal-metadata-debounce')
            # Keep an old finished room response pending while React switches to
            # its next lobby. The new room must keep its own composer/draft.
            post(host,base+'/game/finish',result_label='Done',result_reason='Room generation')
            if args.extended:
                expect(page.locator('.room-phase')).to_contain_text('Đã kết thúc')
                page.evaluate("location.hash='#chat/dm/"+ids[2]+"'")
                page.locator('.u3-message-content > p').filter(has_text='SQL3 private to Bob').wait_for()
                assert not page.locator('#chat-text').count()
                assert all(not c['capabilities']['send'] for c in get(a,v2+'/snapshot')['channels'])
                passed('KT2-finished-room-expands-private-history-to-consenting-members-and-stays-read-only')
            nxt=post(host,base+'/game/next');next_id=nxt['id']
            page.reload();page.locator('.room-live-state[data-state=live]').wait_for()
            old_held=[]
            def hold_old(route):old_held.append((route,route.fetch()))
            page.route(pattern,hold_old)
            page.get_by_role('button',name='Menu phòng SQL2 fixture',exact=True).click()
            page.get_by_role('button',name='Cập nhật phòng',exact=True).click();page.keyboard.press('Escape')
            until(lambda:bool(old_held))
            page.get_by_role('button',name='Menu phòng SQL2 fixture',exact=True).click()
            page.get_by_role('button',name='Về trang vào làng',exact=True).click()
            page.locator('.room-series > button').click()
            page.locator('#chat-text').wait_for();page.locator('#chat-text').fill('Draft in new room')
            assert page.evaluate("localStorage.getItem('ma-soi-active-room')")==next_id
            for item in old_held:release(item)
            page.unroute(pattern);page.wait_for_timeout(300)
            expect(page.locator('#chat-text')).to_have_value('Draft in new room')
            assert page.get_by_text('Timeline independent of slow metadata',exact=True).count()==0
            passed('switch-room-aborts-old-metadata-and-keeps-new-room-draft-and-audience')
            cmd(host,'/api/rooms/'+next_id+'/players/'+ids[1]+'/kick',reason='Revoke browser')
            page.get_by_text('Bạn không còn quyền vào phòng này.',exact=True).wait_for(timeout=6000)
            assert page.locator('.room-topbar').count()==0
            passed('kick-clears-room-controls-and-stops-old-room-work')
            assert not errors,errors
            result={'result':'pass','checks':checks,'page_errors':errors,'requests':requests,'provenance':provenance(True),'api_workers':args.api_workers,
                'metadata_refresh_selection':metadata_selection,
                'api_pool':services.api_pool.report(),'aggregate_api_pool_ceiling':args.api_workers*services.api_pool.ceiling,
                'budget':budget,
                'api_processes':{key:p.pid for key,p in services.processes.items() if key=='api' or key.startswith('api_')},
                    'browser_script_sha256':file_fingerprint([Path(__file__).resolve()])}
            browser.close()
    except Exception as error:
        result={'result':'fail','checks':checks,'error':str(error)[:1200],'page_errors':errors,'requests':requests}
        if page is not None:
            try:
                result['browser_diagnostics']={'url':page.url,'body':page.locator('body').inner_text(timeout=1500)[-18000:]}
                page.screenshot(path=str(args.report.with_suffix('.png')))
            except BrowserError:pass
        raise
    finally:
        services.close()
        for actor in actors:actor.close()
        if created:
            with psycopg.connect(admin_url,autocommit=True) as admin:admin.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
        result['api_routing']=args.api_routing
        result['websocket_routing']=args.websocket_routing
        if services.proxy:
            result['edge']=services.proxy.report()
            assert not result['edge']['mutation_requests_with_retry']
        result['cleanup']={'owned_database_dropped':created,'owned_services_stopped':True}
        args.report.parent.mkdir(parents=True,exist_ok=True);args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({'result':result['result'],'groups':len(checks),'report':str(args.report)}),flush=True)

if __name__=='__main__':main()
