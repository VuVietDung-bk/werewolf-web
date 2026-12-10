"""G.3: owned API/Redis/worker restarts and two independent sessions of one user.

Requires disposable ma_soi_ux2 on localhost:55432. Creates/migrates/drops a
separate database and owns its Redis container, API, worker and preview only.
"""
import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit,urlunsplit,quote
from uuid import UUID,uuid4

import httpx
import psycopg
from psycopg import sql
import redis
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[1];PYTHON=str(ROOT/'.venv/bin/python')
API='http://127.0.0.1:8027';WEB='http://127.0.0.1:4177';REDIS='redis://127.0.0.1:56379/0'
IMAGE='redis:8.0-alpine'


def docker(*args):
    result=subprocess.run(['docker',*args],capture_output=True,text=True,timeout=30)
    if result.returncode:raise RuntimeError(f'Docker {args[0]} failed: {result.stderr[-800:]}')
    return result.stdout.strip()


class Services:
    def __init__(self,env):
        self.env=env;self.processes={};self.files=[];self.redis_started=False
        self.name='ma-soi-g-runtime-'+uuid4().hex[:10]
        self.logdir=Path(tempfile.mkdtemp(prefix='ma-soi-g-runtime-'))
    def launch(self,name,command):
        assert name not in self.processes or self.processes[name].poll() is not None
        log=(self.logdir/(name+'-'+uuid4().hex[:5]+'.log')).open('w');self.files.append(log)
        self.processes[name]=subprocess.Popen(command,cwd=ROOT,env=self.env,stdout=log,stderr=log,start_new_session=True)
    def api(self):self.launch('api',[PYTHON,'-m','uvicorn','app.main:app','--app-dir','backend','--host','127.0.0.1','--port','8027','--ws','websockets-sansio','--no-access-log'])
    def worker(self):self.launch('worker',[PYTHON,'-m','app.outbox_worker'])
    def stop(self,name,hard=False):
        process=self.processes.get(name)
        if process is None or process.poll() is not None:return
        try:os.killpg(process.pid,signal.SIGKILL if hard else signal.SIGTERM)
        except ProcessLookupError:return
        try:process.wait(timeout=6)
        except subprocess.TimeoutExpired:os.killpg(process.pid,signal.SIGKILL);process.wait(timeout=3)
    def start(self):
        docker('image','inspect',IMAGE)
        docker('create','--pull=never','--name',self.name,'--label','ma-soi-test=checkpoint-g','-p','127.0.0.1:56379:6379',IMAGE,'redis-server','--save','','--appendonly','no')
        self.redis_started=True;docker('start',self.name);self.api();self.worker()
        self.launch('preview',['npm','run','preview','--prefix','frontend','--','--host','127.0.0.1','--port','4177','--strictPort'])
    def close(self):
        for name in ('preview','worker','api'):self.stop(name)
        if self.redis_started:docker('rm','-f',self.name)
        for file in self.files:file.close()


def until(predicate,timeout=25,page=None):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if predicate():return
        if page:page.wait_for_timeout(100)
        else:time.sleep(.1)
    raise AssertionError('Condition timed out')


def main():
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('127.0.0.1','localhost') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':raise SystemExit('Use disposable ma_soi_ux2 on localhost:55432 only')
    for port in (8027,4177,56379):
        with socket.socket() as connection:
            connection.settimeout(.3)
            if connection.connect_ex(('127.0.0.1',port))==0:raise SystemExit(f'Port {port} in use; refusing to reuse another service')
    dbname='ma_soi_runtime_g_'+uuid4().hex[:10]
    admin_url=urlunsplit(parsed._replace(scheme='postgresql',path='/postgres'))
    db_url=urlunsplit(parsed._replace(scheme='postgresql',path='/'+dbname))
    key=base64.b64encode(os.urandom(32)).decode()
    env={**os.environ,'DATABASE_URL':db_url.replace('postgresql://','postgresql+psycopg://',1),'APP_ENV':'local','APP_ORIGINS':WEB,'REDIS_URL':REDIS,'API_PROXY_TARGET':API,'PYTHONPATH':str(ROOT/'backend'),'CHAT_CURSOR_KEYS':json.dumps({'runtime1':key}),'CHAT_CURSOR_ACTIVE_KEY':'runtime1'}
    services=Services(env);cache=redis.Redis.from_url(REDIS,decode_responses=True,socket_connect_timeout=1,socket_timeout=1)
    actors=[httpx.Client(base_url=API,trust_env=False,timeout=15) for _ in range(4)];host,a,b,outsider=actors
    checks=[];errors=[];ids=[];rid=None;database_created=False;out=ROOT/'docs/checkpoint-g';out.mkdir(exist_ok=True)
    def passed(case):checks.append({'case':case,'result':'pass'});print('G runtime passed: '+case,flush=True)
    def query(statement,args=()):
        with psycopg.connect(db_url) as db:return db.execute(statement,args).fetchall()
    def post(actor,path,**body):
        response=actor.post(path,json=body or None,headers={'Origin':WEB});assert response.status_code in (200,201,204),(path,response.status_code,response.text[:250]);return response.json() if response.content else None
    def command(actor,path,**body):return post(actor,path,client_request_id=str(uuid4()),**body)
    def get(actor,path,**params):
        response=actor.get(path,params=params);assert response.status_code==200,(path,response.status_code,response.text[:250]);return response.json()
    def api_ready():
        try:return host.get('/api/health/live',timeout=1).status_code==200
        except httpx.HTTPError:return False
    def web_ready():
        try:return httpx.get(WEB,timeout=1,trust_env=False).status_code==200
        except httpx.HTTPError:return False
    def heartbeat():
        try:return cache.get('ma-soi:outbox-worker-heartbeat') is not None
        except redis.RedisError:return False
    def pending():return query('SELECT count(*) FROM outbox o JOIN game_events e ON e.id=o.event_id WHERE e.room_id=%s AND o.published_at IS NULL',(rid,))[0][0]
    def source(text):
        rows=query('SELECT event_id FROM chat_messages WHERE room_id=%s AND text=%s',(rid,text));assert len(rows)==1,(text,rows);return rows[0][0]
    def fingerprint(upper):
        rows=query('SELECT id,sequence,kind,visibility,payload,created_at,client_request_id FROM game_events WHERE room_id=%s AND sequence<=%s ORDER BY sequence',(rid,upper))
        return hashlib.sha256(json.dumps(rows,default=str,sort_keys=True).encode()).hexdigest()
    try:
        with psycopg.connect(admin_url,autocommit=True) as admin:admin.execute(sql.SQL('CREATE DATABASE {} TEMPLATE template0 ENCODING \'UTF8\'').format(sql.Identifier(dbname)))
        database_created=True
        result=subprocess.run([str(ROOT/'.venv/bin/alembic'),'-c','backend/alembic.ini','upgrade','head'],cwd=ROOT,env=env,capture_output=True,text=True,timeout=60);assert result.returncode==0,result.stderr[-1200:]
        services.start();until(api_ready);until(web_ready);until(heartbeat)
        for actor,name in zip(actors,['Runtime G host','Runtime G An','Runtime G Bình','Runtime G outsider']):ids.append(post(actor,'/api/auth/guest',display_name=name)['id'])
        room=post(host,'/api/rooms',name='Restart G.3',seat_limit=2);rid=room['id'];base='/api/rooms/'+rid;v2=base.replace('/api/rooms/','/api/v2/rooms/');catalog_url=v2+'/channels'
        for actor in (a,b):post(actor,'/api/rooms/join',code=room['code'],accept_postgame_transcript=True)
        post(host,base+'/roles',name='Role runtime G',description='Dùng để diễn tập phục hồi.',faction_label='Làng',seer_result='Làng',team_chat_label='Đội trước',quantity=2,role_kind='active',request_phases=['day','night'],host_contact={'can_initiate':True,'initiate_phases':['day','night']})
        assert host.patch(base+'/settings',json={'name':room['name'],'seat_limit':2,'registration_open':False},headers={'Origin':WEB}).status_code==200
        post(host,base+'/roles/distribute-random');command(host,base+'/game/start')
        os.environ.update({key:env[key] for key in ('DATABASE_URL','APP_ENV','APP_ORIGINS','REDIS_URL','CHAT_CURSOR_KEYS','CHAT_CURSOR_ACTIVE_KEY')})
        async def second_session():
            from app.auth import new_session
            from app.db.session import session_factory
            factory=session_factory();session,token=new_session(UUID(ids[1]))
            async with factory() as db:db.add(session);await db.commit();session_id=str(session.id)
            await factory.kw['bind'].dispose();return session_id,token
        second_id,second_cookie=asyncio.run(second_session());a2=httpx.Client(base_url=API,trust_env=False,timeout=15);a2.cookies.set('ma_soi_session',second_cookie);actors.append(a2)
        session_ids=query('SELECT id FROM sessions WHERE user_id=%s AND revoked_at IS NULL',(ids[1],))
        assert len(session_ids)==2 and second_id in {str(row[0]) for row in session_ids}
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path='/root/.cache/ms-playwright/chromium-1091/chrome-linux/chrome',args=['--no-sandbox','--disable-dev-shm-usage'])
            frames={}
            def page_for(actor):
                context=browser.new_context(viewport={'width':1440,'height':900});context.add_cookies([{'name':'ma_soi_session','value':actor.cookies['ma_soi_session'],'url':WEB,'httpOnly':True}]);context.add_init_script("localStorage.setItem('ma-soi-active-room',"+json.dumps(rid)+')')
                context.add_init_script('window.__runtimeSockets=[];const NativeSocket=window.WebSocket;window.WebSocket=class extends NativeSocket {constructor(...args){super(...args);window.__runtimeSockets.push(this)}}')
                page=context.new_page();page.set_default_timeout(20000);page.on('pageerror',lambda error:errors.append(str(error)));frames[page]=[]
                page.on('websocket',lambda ws:ws.on('framereceived',lambda data:frames[page].append(json.loads(data))))
                page.goto(WEB+'/#chat/general');page.locator('.room-live-state[data-state=live]').wait_for();return page
            ap=page_for(a);a2p=page_for(a2);bp=page_for(b)
            def row(page,text):return page.locator('.u3-message').filter(has=page.locator('.u3-message-content > p').filter(has_text=text))
            def send(page,text):page.locator('#chat-text').fill(text);page.locator('#chat-text').press('Enter');expect(page.locator('#chat-text')).to_have_value('')
            def live_one(page):page.locator('.room-live-state[data-state=live]').wait_for();assert page.evaluate('window.__runtimeSockets.filter(socket=>socket.readyState===1).length')==1
            send(ap,'Runtime baseline');expect(row(a2p,'Runtime baseline')).to_have_count(1);expect(row(bp,'Runtime baseline')).to_have_count(1);until(lambda:pending()==0,page=ap)
            for page in (ap,a2p):live_one(page)
            until(lambda:cache.pubsub_numsub('ma-soi:room-events')[0][1]>=1,page=ap)
            passed('two-independent-auth-sessions-of-same-user-share-one-source-with-one-live-socket-per-browser')
            services.stop('worker',hard=True);send(ap,'Worker offline commit');expect(row(a2p,'Worker offline commit')).to_have_count(1);expect(row(bp,'Worker offline commit')).to_have_count(1);assert pending()>0
            event=source('Worker offline commit');assert query('SELECT published_at FROM outbox WHERE event_id=%s',(event,))[0][0] is None
            services.worker();until(lambda:pending()==0,page=ap);assert row(a2p,'Worker offline commit').count()==1
            passed('worker-SIGKILL-does-not-block-commit-or-live-DB-polling-restart-drains-outbox-without-duplicate-source')
            docker('stop','-t','2',services.name);send(ap,'Redis offline commit');expect(row(a2p,'Redis offline commit')).to_have_count(1);expect(row(bp,'Redis offline commit')).to_have_count(1)
            event=source('Redis offline commit');until(lambda:query('SELECT attempts FROM outbox WHERE event_id=%s',(event,))[0][0]>0,page=ap);assert query('SELECT published_at FROM outbox WHERE event_id=%s',(event,))[0][0] is None
            passed('redis-outage-keeps-chat-and-socket-polling-alive-failed-publish-remains-pending-for-retry')
            vote=command(host,base+'/votes',visibility='secret')
            notices=get(host,catalog_url)['channels'];announcement=next(item for item in notices if item['kind']=='announcement')
            command(host,catalog_url+'/'+announcement['id']+'/messages',text='Lịch sống sót qua restart',publish_timing='next_phase')
            attempts=[]
            def lose_ack(route):
                attempts.append(route.request.post_data_json['client_request_id']);response=route.fetch();assert response.status==200;route.abort()
            ap.route('**/channels/*/messages',lose_ack);ap.locator('#chat-text').fill('ACK mất trước API crash');ap.locator('#chat-text').press('Enter');expect(ap.get_by_role('alert').first).to_be_visible();expect(ap.locator('#chat-text')).to_have_value('ACK mất trước API crash');ap.unroute('**/channels/*/messages',lose_ack)
            expect(row(a2p,'ACK mất trước API crash')).to_have_count(1)
            upper=query('SELECT max(sequence) FROM game_events WHERE room_id=%s',(rid,))[0][0];original=fingerprint(upper)
            key_name=f'ma-soi-room-live-v2:{rid}:{ids[1]}';old_cursor=a2p.evaluate('key=>sessionStorage.getItem(key)',key_name);assert old_cursor
            services.stop('api',hard=True);assert not api_ready();assert fingerprint(upper)==original
            services.api();until(api_ready)
            for page in (ap,a2p,bp):live_one(page)
            assert get(a2,v2+'/sync',cursor=old_cursor)['next_cursor'];assert fingerprint(upper)==original
            current=get(host,base);assert current['phase_type']=='day' and current['round_number']==0 and current['status']=='playing'
            assert len(get(host,base+'/game/events/scheduled'))==1 and get(host,v2+'/votes')['items'][0]['status']=='open'
            expect(ap.locator('#chat-text')).to_have_value('ACK mất trước API crash');ap.on('request',lambda req:attempts.append(req.post_data_json['client_request_id']) if req.method=='POST' and req.url.endswith('/messages') else None)
            ap.locator('#chat-text').press('Enter');expect(ap.locator('#chat-text')).to_have_value('');assert attempts[0]==attempts[-1];source('ACK mất trước API crash');expect(row(a2p,'ACK mất trước API crash')).to_have_count(1);assert fingerprint(upper)==original
            passed('API-SIGKILL-and-restart-with-redis-still-down-preserve-auth-cursor-phase-vote-schedule-and-lost-ACK-idempotency')
            for page in (ap,a2p):page.get_by_role('button',name='Quản lý',exact=True).click()
            ap.wait_for_timeout(1000);cursor=get(a,v2+'/sync')['next_cursor'];snapshot=get(a,catalog_url);room_version=get(a,base)['version'];counts=[len(frames[page]) for page in (ap,a2p)]
            command(host,base+f'/game/players/{ids[2]}/private-messages',text='B private during Redis outage');command(b,base+'/role-requests',text='B private request during recovery');command(b,base+'/votes/'+vote['vote_round_id']+'/ballots',choice='skip')
            ap.wait_for_timeout(1000);changes=get(a,v2+'/sync',cursor=cursor);assert changes=={'deliveries':[],'next_cursor':cursor,'has_more':False};assert get(a,catalog_url)==snapshot and get(a,base)['version']==room_version
            assert [len(frames[page]) for page in (ap,a2p)]==counts
            assert outsider.get(v2+'/sync',params={'cursor':cursor}).status_code==403
            passed('after-restart-two-sessions-do-not-observe-other-player-DM-request-secret-vote-or-opaque-metadata')
            docker('start',services.name);until(heartbeat,page=ap);until(lambda:pending()==0,page=ap);until(lambda:cache.pubsub_numsub('ma-soi:room-events')[0][1]>=1,page=ap)
            for page in (ap,a2p):page.get_by_role('button',name='Chat',exact=True).click();expect(row(page,'Redis offline commit')).to_have_count(1)
            event=source('Redis offline commit');sequence=query('SELECT sequence FROM game_events WHERE id=%s',(event,))[0][0]
            delivered=query('SELECT count(*) FROM room_deliveries WHERE source_event_id=%s',(event,))[0][0]
            hint=json.dumps({'room_id':rid,'sequence':sequence});cache.publish('ma-soi:room-events',hint);cache.publish('ma-soi:room-events',hint);ap.wait_for_timeout(900)
            assert query('SELECT count(*) FROM room_deliveries WHERE source_event_id=%s',(event,))[0][0]==delivered
            for page in (ap,a2p):expect(row(page,'Redis offline commit')).to_have_count(1)
            passed('redis-restart-recovers-worker-and-subscriber-pending-outbox-drains-duplicate-hints-do-not-duplicate-delivery')
            command(host,base+'/votes/'+vote['vote_round_id']+'/close');command(host,base+'/game/advance',expected_phase_type='day',expected_round_number=0)
            notices=get(host,catalog_url)['channels'];announcement=next(item for item in notices if item['kind']=='announcement');timeline=get(host,catalog_url+'/'+announcement['id']+'/timeline')
            assert sum(item['text']=='Lịch sống sót qua restart' for item in timeline['items'])==1 and not get(host,base+'/game/events/scheduled')
            passed('scheduled-announcement-survives-all-outages-and-releases-once-only-at-explicit-next-phase')
            for page in (ap,a2p,bp):page.evaluate("location.hash='#chat/team/"+quote('Đội trước')+"'");page.locator('#chat-text').wait_for()
            send(bp,'Lịch sử đội trước');expect(row(ap,'Lịch sử đội trước')).to_have_count(1);expect(row(a2p,'Lịch sử đội trước')).to_have_count(1)
            command(host,base+f'/game/players/{ids[1]}/actions',action='change_team',text='Đội sau')
            for page in (ap,a2p):expect(page.locator('#chat-text')).to_have_count(0);expect(row(page,'Lịch sử đội trước')).to_have_count(1)
            send(bp,'Đội cũ sau khi đổi quyền');ap.wait_for_timeout(800)
            for page in (ap,a2p):assert not row(page,'Đội cũ sau khi đổi quyền').count()
            passed('team-change-after-restart-resyncs-both-sessions-old-team-readonly-no-future-old-team-content')
            post(a,'/api/auth/logout');expect(ap.get_by_role('alert')).to_contain_text('Phiên đăng nhập đã hết hạn');assert not ap.locator('.room-layout').count();live_one(a2p);assert get(a2,base)['id']==rid
            passed('revoking-one-auth-session-clears-only-that-browser-other-session-of-same-user-remains-authorized')
            command(host,base+f'/players/{ids[1]}/kick',reason='Kết thúc diễn tập runtime G')
            expect(a2p.get_by_role('alert')).to_contain_text('Bạn không còn quyền vào phòng này');assert not a2p.locator('.room-layout').count();assert a2p.evaluate('window.__runtimeSockets.filter(socket=>socket.readyState===1).length')==0
            assert a2p.evaluate('key=>sessionStorage.getItem(key)',key_name) is None and a2.get(v2+'/sync',params={'cursor':old_cursor}).status_code==403;live_one(bp)
            passed('kick-revokes-room-across-remaining-session-clears-cursor-socket-and-blocks-old-replay-token')
            until(lambda:pending()==0,page=bp);assert fingerprint(upper)==original
            totals=query('SELECT count(*),count(*) FILTER(WHERE o.published_at IS NOT NULL) FROM game_events e JOIN outbox o ON o.event_id=e.id WHERE e.room_id=%s',(rid,))[0];assert totals[0]==totals[1]
            forbidden={'sequence','position','event_id','source_event_id','payload','recipient_ids','policy_epoch'}
            def safe(value):
                if isinstance(value,dict):
                    assert not forbidden.intersection(value)
                    for child in value.values():safe(child)
                elif isinstance(value,list):
                    for child in value:safe(child)
            for page in (ap,a2p,bp):
                for frame in frames[page]:safe(frame)
            assert not errors,errors;browser.close();passed('source-journal-fingerprint-unchanged-all-outbox-published-and-browser-frames-contain-no-numeric-or-secret-fields')
        (out/'runtime-results.json').write_text(json.dumps({'scope':'G.3 actual owned API and worker SIGKILL, dedicated Redis container stop/start; real PostgreSQL14/Chromium/HTTP/WebSocket v2','checks':checks,'page_errors':errors,'independent_auth_sessions_for_one_user':2,'cursor_keys_reused_across_API_restart':True,'redis_image':IMAGE,'redis_version':cache.info('server')['redis_version'],'redis_image_id':docker('inspect','--format','{{.Image}}',services.name),'redis_subscriber_reconnected':True,'source_journal_fingerprint_preserved':True,'journal_snapshot':{'event_upper_bound':upper,'before_sha256':original,'after_sha256':fingerprint(upper)},'outbox':{'total':totals[0],'published':totals[1]},'services':'Own disposable DB, API :8027, preview :4177, Redis :56379; no existing app service stopped','limits':['Duplicate Redis hints injected explicitly to exercise replay tolerance; not a deterministic crash between PUBLISH and DB commit.','Local recovery test, not 500-player performance or production failover.']},ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({'runtime_checks_passed':len(checks),'page_errors':errors}),flush=True)
    finally:
        cache.close()
        for actor in actors:actor.close()
        try:services.close()
        finally:
            if database_created:
                with psycopg.connect(admin_url,autocommit=True) as admin:admin.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(dbname)))
        print('Owned runtime services and disposable database cleaned. Logs: '+str(services.logdir),flush=True)


if __name__=='__main__':main()
