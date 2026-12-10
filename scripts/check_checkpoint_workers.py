"""Pinned authorization/recovery tests in an owned multiworker fixture."""
import argparse
import base64
import json
import hashlib
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import socket
import subprocess
import time
from types import SimpleNamespace
from urllib.parse import urlsplit,urlunsplit
from uuid import UUID,uuid4

import httpx
import psycopg
from psycopg import sql
from websockets.sync.client import connect
from websockets.exceptions import ConnectionClosed

from run_checkpoint_g_load import ROOT,Services,provenance,API,WEB
from check_connection_budget import inspect_limits,plan
from app.db.pool_config import PoolSettings

ORIGIN='http://localhost:5173'


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--api-workers',type=int,choices=(2,4,8,10,16),default=2)
    parser.add_argument('--api-pool-size',type=int,default=10,help='Retained per-worker pool, overflow0; fixture only')
    parser.add_argument('--outbox-pool-size',type=int,default=10)
    parser.add_argument('--outbox-pool-overflow',type=int,default=10)
    parser.add_argument('--faults',action='store_true',help='SQL.KT3 owned Redis/outbox/API outages and real SQL rollback')
    parser.add_argument('--browser-faults',action='store_true',help='Also recover real browser state after both APIs restart; requires --faults')
    from checkpoint_g_proxy import add_proxy_arguments,validate_proxy_arguments
    add_proxy_arguments(parser)
    args=parser.parse_args()
    validate_proxy_arguments(parser,args)
    api_url='http://127.0.0.1:8029' if args.api_routing=='nginx' else API
    if args.browser_faults and not args.faults:parser.error('--browser-faults requires --faults')
    if args.report.exists():parser.error('Choose a new report')
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('localhost','127.0.0.1') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':parser.error('Use only disposable ma_soi_ux2 at localhost:55432')
    for port in (8028,*([8029] if args.api_routing=='nginx' else []),*(8031+i for i in range(args.api_workers)),56380,*([4178] if args.browser_faults else [])):
        with socket.socket() as s:
            s.settimeout(.2)
            if s.connect_ex(('127.0.0.1',port))==0:parser.error('Owned test port already in use')
    nonce=uuid4().hex[:12];name='ma_soi_load_g_'+nonce
    admin_url=urlunsplit(parsed._replace(scheme='postgresql',path='/postgres'))
    target=urlunsplit(parsed._replace(path='/'+name));direct=target.replace('postgresql+psycopg://','postgresql://',1)
    env={**os.environ,'DATABASE_URL':target,'APP_ENV':'local','APP_ORIGINS':ORIGIN,
        'REDIS_URL':'redis://127.0.0.1:56380/0','PYTHONPATH':str(ROOT/'backend'),
        'CHAT_CURSOR_KEYS':json.dumps({'workers1':base64.b64encode(os.urandom(32)).decode()}),'CHAT_CURSOR_ACTIVE_KEY':'workers1'}
    if args.browser_faults:env.update(CHECKPOINT_G_BROWSER='1',API_PROXY_TARGET=api_url,APP_ORIGINS=ORIGIN+','+WEB)
    api_pool=PoolSettings(args.api_pool_size,0)
    outbox_pool=PoolSettings(args.outbox_pool_size,args.outbox_pool_overflow)
    services=Services(env,nonce,api_pool=api_pool,outbox_pool=outbox_pool,api_workers=args.api_workers,api_routing=args.api_routing,nginx_bin=args.nginx_bin,websocket_routing=args.websocket_routing)
    clients=[];sockets=[];created=False;checks=[];result={'result':'fail'};initial_pids={}
    next_fixture_chat={}
    def passed(case):checks.append({'case':case,'result':'pass'});print('Workers passed: '+case,flush=True)
    def actor(index,cookie=None):
        client=httpx.Client(base_url='http://127.0.0.1:'+str(8030+index),trust_env=False,timeout=8)
        if cookie:client.cookies.set('ma_soi_session',cookie)
        clients.append(client);return client
    def get(client,path,**params):
        response=client.get(path,params=params);assert response.status_code==200,(path,response.status_code,response.text[:150]);return response.json()
    def post(client,path,body=None):
        # This is a functional fixture, not a throughput test. Extra pinned
        # hops must respect the app's unchanged6messages/10seconds guard.
        if args.api_workers>=8 and '/channels/' in path and path.endswith('/messages'):
            key=client.cookies.get('ma_soi_session')
            delay=next_fixture_chat.get(key,0)-time.monotonic()
            if delay>0:time.sleep(delay)
            next_fixture_chat[key]=time.monotonic()+2.05
        response=client.post(path,json=body,headers={'Origin':ORIGIN})
        assert response.status_code in (200,201,204),(path,response.status_code,response.text[:150])
        return response.json() if response.content else None
    def cmd(client,path,**body):return post(client,path,{'client_request_id':str(uuid4()),**body})
    def sync(client,token=None):return get(client,v2+'/sync',**({'cursor':token} if token else {}))
    def snapshot(client):return get(client,v2+'/channels/snapshot')
    def find(snapshot,kind,**props):return next(r for r in snapshot['channels'] if r['kind']==kind and all(r.get(k)==v for k,v in props.items()))
    def ws(index,client,token):
        socket=connect('ws://127.0.0.1:'+str(8030+index)+v2+'/live?cursor='+token,
            origin=ORIGIN,additional_headers={'Cookie':'ma_soi_session='+client.cookies['ma_soi_session']},proxy=None,open_timeout=5)
        sockets.append(socket)
        assert int(socket.response.headers['x-checkpoint-worker-pid'])==services.processes['api' if index==1 else 'api_'+str(index)].pid
        ready=json.loads(socket.recv(timeout=5));assert ready['type']=='ready' and ready['cursor']==token
        return socket
    def safe(value):
        if isinstance(value,dict):
            assert not {'sequence','position','event_id','source_event_id','payload','recipient_ids','policy_epoch'}.intersection(value)
            for item in value.values():safe(item)
        elif isinstance(value,list):
            for item in value:safe(item)
    def frame(socket):
        data=json.loads(socket.recv(timeout=5));safe(data);return data
    def closed(socket,code):
        try:socket.recv(timeout=5)
        except ConnectionClosed as error:assert error.rcvd is not None and error.rcvd.code==code,(code,error)
        else:raise AssertionError('Revoked socket remained open')
    def until(fn):
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            try:
                if fn():return
            except httpx.HTTPError:pass
            time.sleep(.05)
        raise AssertionError('Worker did not become ready')
    try:
        with psycopg.connect(admin_url,autocommit=True) as db:db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        created=True
        with psycopg.connect(direct) as db:budget=plan(inspect_limits(db),api_workers=args.api_workers,api_pool=api_pool,outbox_pool=services.outbox_pool)
        assert budget['result']=='pass'
        subprocess.run([str(ROOT/'.venv/bin/alembic'),'-c','backend/alembic.ini','upgrade','head'],cwd=ROOT,env=env,check=True,capture_output=True)
        if args.browser_faults:subprocess.run(['npm','run','build','--prefix','frontend'],cwd=ROOT,check=True,capture_output=True,timeout=90)
        services.start();initial_pids={k:p.pid for k,p in services.processes.items() if k=='api' or k.startswith('api_')}
        host,a2,b1,outside=actor(1),actor(2),actor(1),actor(2)
        ids=[post(c,'/api/auth/guest',{'display_name':label})['id'] for c,label in zip((host,a2,b1,outside),('Workers host','Workers An','Workers Binh','Workers outsider'))]
        room=post(host,'/api/rooms',{'name':'Cross-worker fixture','seat_limit':2});base='/api/rooms/'+room['id'];v2=base.replace('/api/rooms/','/api/v2/rooms/')
        for c in (a2,b1):post(c,'/api/rooms/join',{'code':room['code'],'accept_postgame_transcript':True})
        post(host,base+'/roles',{'name':'Worker role','description':'Cross-worker rights','faction_label':'Làng','seer_result':'Làng',
            'team_chat_label':'Đội trước','quantity':2,'role_kind':'active','request_phases':['day','night'],
            'host_contact':{'can_initiate':True,'initiate_phases':['day','night'],'reply_allowed':True}})
        r=host.patch(base+'/settings',json={'name':room['name'],'seat_limit':2,'registration_open':False},headers={'Origin':ORIGIN});assert r.status_code==200
        post(host,base+'/roles/distribute-random');post(host,base+'/game/start')
        from app.auth import new_session
        session,cookie=new_session(UUID(ids[1]));sid=uuid4()
        with psycopg.connect(direct) as db:
            db.execute('INSERT INTO sessions(id,user_id,token_hash,expires_at) VALUES(%s,%s,%s,%s)',(sid,UUID(ids[1]),session.token_hash,session.expires_at))
        a1=actor(1,cookie);b2=actor(2,b1.cookies['ma_soi_session']);host2=actor(2,host.cookies['ma_soi_session'])
        assert host.get('/api/health/live').headers['x-checkpoint-worker-pid']!=a2.get('/api/health/live').headers['x-checkpoint-worker-pid']
        passed('two-independent-server-pids-and-two-auth-sessions-for-one-actor')
        fault_evidence=None
        if args.faults:
            from check_checkpoint_faults import run_faults
            fault_evidence=run_faults(SimpleNamespace(**locals()))
            if args.browser_faults:
                from check_checkpoint_fault_browser import run_browser_faults
                fault_evidence['browser']=run_browser_faults(SimpleNamespace(**locals()))
        common=find(snapshot(a1),'common');path=v2+'/channels/'+common['id'];page=get(a1,path+'/timeline')
        token=sync(a1)['next_cursor'];live=ws(2,a1,token)
        intent={'client_request_id':str(uuid4()),'text':'Across workers common'}
        sent=post(host,path+'/messages',intent)
        repeated=post(host2,path+'/messages',intent)
        assert repeated['repeated'] and repeated['id']==sent['id']
        passed('same-request-id-retry-on-another-worker-returns-one-source')
        event=frame(live);assert event['type']=='invalidation'
        changes=get(a2,path+'/changes',cursor=page['next_changes'])
        assert any(row['item']['text']=='Across workers common' for row in changes['changes'])
        assert not sync(a1,event['cursor'])['deliveries']
        post(a1,path+'/read',{'visible_item_id':'chat:'+sent['id']})
        assert common['id'] not in get(a2,v2+'/channels/read-state')['unread_channel_ids']
        live.close();passed('cursor-timeline-delivery-and-read-ack-handoff-across-workers-and-sessions')
        if args.api_workers>=4:
            for index in range(3,args.api_workers+1):
                peer=actor(index,cookie);token=sync(a1)['next_cursor']
                live=ws(index,peer,token)
                sent=cmd(host,path+'/messages',text='Pinned worker hop '+str(index))
                event=frame(live);assert event['type']=='invalidation'
                assert not get(peer,v2+'/sync',cursor=event['cursor'])['deliveries']
                post(peer,path+'/read',{'visible_item_id':'chat:'+sent['id']})
                assert common['id'] not in get(a1,v2+'/channels/read-state')['unread_channel_ids']
                alien=actor(index,outside.cookies['ma_soi_session'])
                assert alien.get(v2+'/sync').status_code==403
                live.close()
            from checkpoint_g_participation import pinned_check
            passed(pinned_check(args.api_workers))
        # Restart only worker2; worker1 continues accepting the shared listener.
        token=sync(b2)['next_cursor'];live=ws(2,b2,token);old_pid=services.processes['api_2'].pid
        services.stop_api(2,hard=True)
        try:live.recv(timeout=5)
        except ConnectionClosed:pass
        else:raise AssertionError('Killed worker socket did not disconnect')
        shared=httpx.Client(base_url=api_url,trust_env=False,timeout=8,cookies=b1.cookies);clients.append(shared)
        r=shared.get(v2+'/sync',params={'cursor':token})
        surviving_pids={p.pid for name,p in services.processes.items() if (name=='api' or name.startswith('api_')) and p.poll() is None}
        assert r.status_code==200 and int(r.headers['x-checkpoint-worker-pid']) in surviving_pids
        services.launch_api(2)
        until(lambda:httpx.get('http://127.0.0.1:8032/api/health/live',trust_env=False,timeout=1).status_code==200)
        assert services.processes['api_2'].pid!=old_pid
        assert not sync(b2,token)['deliveries']
        resumed=ws(2,b2,token);resumed.close()
        passed('worker-sigkill-survivor-recovery-and-restart-preserve-old-opaque-cursor-key-ring')
        vote=cmd(host,base+'/votes',visibility='secret')
        before=snapshot(b2);before_cursor=sync(b1)['next_cursor']
        dm=find(snapshot(host),'moderator_dm',participant_user_id=ids[1])
        cmd(host,v2+'/channels/'+dm['id']+'/messages',text='Private across workers')
        cmd(a2,base+'/votes/'+vote['vote_round_id']+'/ballots',choice='skip')
        cmd(host,base+'/game/players/'+ids[1]+'/actions',action='note',text='Private host note')
        cmd(host,base+'/game/players/'+ids[1]+'/actions',action='kill')
        assert snapshot(b1)==before and snapshot(b2)==before
        assert not sync(b2,before_cursor)['deliveries']
        assert not snapshot(a2)['context']['can_send_common']
        cmd(host,base+'/game/players/'+ids[1]+'/actions',action='revive')
        assert snapshot(a1)['context']['can_send_common']
        passed('secret-vote-dm-note-and-unpublished-death-stay-private-on-both-workers')
        cmd(host,base+'/votes/'+vote['vote_round_id']+'/close')
        cmd(host,base+'/game/advance',expected_phase_type='day',expected_round_number=0)
        if args.faults:
            assert not get(host,base+'/game/events/scheduled')
            announcement=find(snapshot(host),'announcement')
            scheduled=get(host,v2+'/channels/'+announcement['id']+'/timeline')['items']
            assert sum(item['text']=='KT3 restart schedule' for item in scheduled)==1
            passed('KT3-scheduled-notice-survives-outages-and-is-released-once-on-explicit-phase-change')
        old_team=find(snapshot(b1),'team',team_label='Đội trước')
        team_path=v2+'/channels/'+old_team['id']
        cmd(b1,team_path+'/messages',text='Before team change')
        token=sync(a1)['next_cursor'];live=ws(2,a2,token)
        cmd(host,base+'/game/players/'+ids[1]+'/actions',action='change_team',text='Đội sau')
        assert frame(live)=={'type':'resync_required'};closed(live,4409)
        assert a1.get(v2+'/sync',params={'cursor':token}).status_code==409
        cmd(b1,team_path+'/messages',text='After team change')
        team=find(snapshot(a2),'team',team_label='Đội trước');assert not team['capabilities']['send']
        history=get(a1,team_path+'/timeline')['items'];assert any(m['text']=='Before team change' for m in history)
        assert not any(m['text']=='After team change' for m in history)
        passed('cross-worker-team-policy-resync-keeps-old-history-without-new-audience-leak')
        first=ws(2,a1,sync(a1)['next_cursor']);second=ws(1,a2,sync(a2)['next_cursor'])
        post(a1,'/api/auth/logout')
        closed(first,4401);assert snapshot(a2)['channels']
        cmd(host,v2+'/channels/'+dm['id']+'/messages',text='Other auth session still live')
        assert frame(second)['type']=='invalidation'
        passed('revoking-one-session-on-worker1-closes-worker2-socket-only')
        token=sync(a2)['next_cursor']
        # Put kick first in the real room-lock queue, then a player DM whose
        # initial access check still succeeds. Both remain blocked until release.
        waiting_actor=actor(1,a2.cookies['ma_soi_session'])
        pending_id=uuid4()
        assert snapshot(waiting_actor)['context']['can_send_host']
        with ThreadPoolExecutor(max_workers=2) as jobs, psycopg.connect(direct) as blocker:
            blocker.execute('SELECT id FROM rooms WHERE id=%s FOR UPDATE',(UUID(room['id']),))
            with psycopg.connect(direct,autocommit=True) as observer:
                def queued(count):
                    deadline=time.monotonic()+5
                    while time.monotonic()<deadline:
                        actual=observer.execute("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock' AND query LIKE '%%FOR UPDATE%%' AND query LIKE '%%rooms%%'").fetchone()[0]
                        if actual>=count:return
                        time.sleep(.01)
                    raise AssertionError('Expected room-lock waiters did not enter PostgreSQL')
                kick=jobs.submit(cmd,host2,base+'/players/'+ids[1]+'/kick',reason='Cross-worker kick')
                queued(1)
                pending=jobs.submit(waiting_actor.post,v2+'/channels/'+dm['id']+'/messages',
                    json={'client_request_id':str(pending_id),'text':'Must not commit after queued kick'},headers={'Origin':ORIGIN})
                queued(2)
                blocker.commit()
                kick.result(timeout=8)
                rejected=pending.result(timeout=8)
                assert rejected.status_code==403,rejected.text
                assert int(rejected.headers['x-checkpoint-worker-pid'])==services.processes['api'].pid
        with psycopg.connect(direct) as db:
            assert db.execute('SELECT count(*) FROM game_events WHERE client_request_id=%s',(pending_id,)).fetchone()[0]==0
            assert db.execute('SELECT count(*) FROM chat_messages WHERE room_id=%s AND text=%s',
                (UUID(room['id']),'Must not commit after queued kick')).fetchone()[0]==0
        passed('dm-already-waiting-on-worker1-rechecks-worker2-kick-and-creates-no-source')
        closed(second,4403)
        assert a2.get(v2+'/channels/snapshot').status_code==403
        assert a2.get(v2+'/sync',params={'cursor':token}).status_code==403
        assert snapshot(b1)['channels']
        passed('worker2-kick-revokes-worker1-socket-and-blocks-stale-replay')
        post(host,base+'/game/finish',{'result_label':'Done','result_reason':'Cross-worker fixture'})
        expanded=find(snapshot(b2),'moderator_dm',participant_user_id=ids[1]);assert not expanded['capabilities']['send']
        transcript=get(b2,v2+'/channels/'+expanded['id']+'/timeline')['items']
        assert any(item['text']=='Private across workers' for item in transcript)
        assert outside.get(v2+'/channels/snapshot').status_code==403
        passed('postgame-consenting-history-expands-readonly-and-outsider-remains-blocked')
        database_audit=None
        if args.faults:
            def drained():
                with psycopg.connect(direct) as db:
                    return db.execute('SELECT count(*) FROM game_events e JOIN outbox o ON o.event_id=e.id WHERE e.room_id=%s AND o.published_at IS NULL',(UUID(room['id']),)).fetchone()[0]==0
            until(drained)
            with psycopg.connect(direct) as db:
                events,outbox,published=db.execute('SELECT count(e.id),count(o.id),count(o.published_at) FROM game_events e LEFT JOIN outbox o ON o.event_id=e.id WHERE e.room_id=%s',(UUID(room['id']),)).fetchone()
                idle=db.execute("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND state LIKE 'idle in transaction%%'").fetchone()[0]
                assert events>0 and events==outbox==published and idle==0
            database_audit={'events':events,'outbox_rows':outbox,'published_rows':published,'idle_in_transaction':idle}
            assert all(p.poll() is None for p in services.processes.values())
            passed('KT3-final-audit-every-event-has-one-published-outbox-no-idle-transaction-and-all-services-live')
        result={'result':'pass','checks':checks,'api_workers':args.api_workers,'initial_api_pids':initial_pids,
            'fault_evidence':fault_evidence,
            'database_audit':database_audit,
            'final_api_pids':{k:p.pid for k,p in services.processes.items() if k=='api' or k.startswith('api_')},
            'budget':budget,'provenance':provenance(args.browser_faults),'test_source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'limits':['Pinned HTTP/WS use private listeners of the declared processes sharing port8028; not extra replicas.',
                'Controlled two-player functional fixture, not a performance or production-failover claim.',
                'Fault mode exercises SQL.KT3 outages; no production-supervisor or 500-player capacity claim.']}
    except Exception as error:
        result.update(result='fail',checks=checks,error={'type':type(error).__name__,'message':str(error)[:400]})
    finally:
        for live in sockets:
            try:live.close()
            except Exception:pass
        for client in clients:client.close()
        try:services.close()
        finally:
            if created:
                with psycopg.connect(admin_url,autocommit=True) as db:db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
        result['cleanup']={'owned_services_stopped':True,'owned_database_dropped':created,'existing_services_reused':False}
        result['chat_fixture_pacing_seconds']=2.05 if args.api_workers>=8 else 0
        result['api_routing']=args.api_routing
        result['websocket_routing']=args.websocket_routing
        if services.proxy:
            result['edge']=services.proxy.report()
            assert not result['edge']['mutation_requests_with_retry']
        result['log_directory']=str(services.logs)
        args.report.parent.mkdir(parents=True,exist_ok=True)
        with args.report.open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2);f.write('\n')
        print(json.dumps({'result':result['result'],'checks':len(checks),'report':str(args.report)}),flush=True)
    if result['result']!='pass':raise SystemExit(1)


if __name__=='__main__':main()
