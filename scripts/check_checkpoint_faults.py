"""SQL.KT3 fault cases, called only inside the owned cross-worker fixture.

No production route, header, trigger or failure switch is added. PostgreSQL
injection exists only in the freshly created fixture DB and is removed in finally.
"""
import hashlib
import http.client
import json
import os
import signal
import time
from uuid import UUID,uuid4

import psycopg
from psycopg import sql
import redis
from websockets.exceptions import ConnectionClosed

from run_checkpoint_g_load import ROOT,PYTHON,REDIS,docker


def run_faults(f):
    services=f.services
    indices=range(1,services.api_workers+1)
    def query(statement,args=()):
        with psycopg.connect(f.direct) as db:return db.execute(statement,args).fetchall()
    # Reject calling this module against any database other than this run's DB.
    assert query('SELECT current_database()')[0][0]==f.name
    assert f.name=='ma_soi_load_g_'+f.nonce
    def pending():
        return query('SELECT count(*) FROM outbox o JOIN game_events e ON e.id=o.event_id WHERE e.room_id=%s AND o.published_at IS NULL',(f.room['id'],))[0][0]
    def source(text):
        rows=query('SELECT event_id FROM chat_messages WHERE room_id=%s AND text=%s',(f.room['id'],text))
        assert len(rows)==1,(text,rows)
        return rows[0][0]
    def exact(event):
        assert query('SELECT count(*) FROM outbox WHERE event_id=%s',(event,))[0][0]==1
        audience=query('SELECT user_id FROM room_deliveries WHERE source_event_id=%s',(event,))
        assert len(audience)==3 and {str(r[0]) for r in audience}==set(f.ids[:3]),audience
    def fingerprint(upper):
        rows=query('SELECT id,sequence,kind,visibility,payload,created_at,client_request_id FROM game_events WHERE room_id=%s AND sequence<=%s ORDER BY sequence',(f.room['id'],upper))
        return hashlib.sha256(json.dumps(rows,default=str,sort_keys=True).encode()).hexdigest()
    def ready(index):
        try:return f.clients[0].get('http://127.0.0.1:'+str(8030+index)+'/api/health/live',timeout=1).status_code==200
        except Exception:return False
    common=f.find(f.snapshot(f.a1),'common');path=f.v2+'/channels/'+common['id']+'/messages'
    f.until(lambda:pending()==0)
    cache=redis.Redis.from_url(REDIS,decode_responses=True,socket_connect_timeout=1,socket_timeout=1)
    def cache_ready():
        try:return cache.ping()
        except redis.RedisError:return False
    proof={};live=[]
    try:
        # Stop just the owned outbox process. A real WS on each API must still
        # reconcile the committed database delivery without Redis wake-up hints.
        tokens=[f.sync(c)['next_cursor'] for c in (f.a1,f.b2)]
        live=[f.ws(1,f.a1,tokens[0]),f.ws(2,f.b2,tokens[1])]
        worker=services.processes['worker'];old_outbox_pid=worker.pid
        os.killpg(worker.pid,signal.SIGKILL);worker.wait(timeout=5)
        sent=f.cmd(f.host,path,text='KT3 worker offline')
        event=source('KT3 worker offline');exact(event)
        for socket in live:assert f.frame(socket)['type']=='invalidation'
        assert pending()>0 and query('SELECT published_at FROM outbox WHERE event_id=%s',(event,))[0][0] is None
        services.launch('worker',[PYTHON,'-m','app.outbox_worker'],pool=services.outbox_pool)
        f.until(lambda:pending()==0)
        assert services.processes['worker'].pid!=old_outbox_pid
        for socket in live:socket.close()
        live=[]
        f.passed('KT3-outbox-SIGKILL-live-polling-on-both-API-workers-and-restart-drain-exact-audience')

        docker('stop','-t','1',services.name)
        token=f.sync(f.a2)['next_cursor'];live=[f.ws(2,f.a2,token)]
        f.cmd(f.host,path,text='KT3 Redis offline')
        event=source('KT3 Redis offline');exact(event)
        assert f.frame(live[0])['type']=='invalidation'
        f.until(lambda:query('SELECT attempts FROM outbox WHERE event_id=%s',(event,))[0][0]>0)
        assert query('SELECT published_at FROM outbox WHERE event_id=%s',(event,))[0][0] is None
        live[0].close();live=[]
        f.passed('KT3-Redis-down-live-DB-reconciliation-and-failed-publish-keeps-pending-row')

        # Keep a scheduled notice and open vote, then send a command over real
        # HTTP but deliberately never consume its response after DB commit.
        vote=f.cmd(f.host,f.base+'/votes',visibility='secret')
        notices=f.find(f.snapshot(f.host),'announcement')
        f.cmd(f.host,f.v2+'/channels/'+notices['id']+'/messages',text='KT3 restart schedule',publish_timing='next_phase')
        phase=f.get(f.host,f.base)
        token=f.sync(f.a2)['next_cursor']
        live=[f.ws(index,f.a1 if index%2 else f.a2,token) for index in indices]
        intent={'client_request_id':str(uuid4()),'text':'KT3 unconsumed ACK'}
        connection=http.client.HTTPConnection('127.0.0.1',8031,timeout=5)
        try:
            connection.request('POST',path,body=json.dumps(intent),headers={
                'Origin':f.ORIGIN if hasattr(f,'ORIGIN') else 'http://localhost:5173',
                'Content-Type':'application/json','Cookie':'ma_soi_session='+f.host.cookies['ma_soi_session']})
            f.until(lambda:len(query('SELECT id FROM game_events WHERE client_request_id=%s',(UUID(intent['client_request_id']),)))==1)
        finally:connection.close()
        event=source(intent['text']);exact(event)
        upper=query('SELECT max(sequence) FROM game_events WHERE room_id=%s',(f.room['id'],))[0][0]
        original=fingerprint(upper)
        old_pids={key:p.pid for key,p in services.processes.items() if key=='api' or key.startswith('api_')}
        for index in indices:services.stop_api(index,hard=True)
        # Drain any pre-crash invalidation before requiring the transport close.
        for socket in live:
            deadline=time.monotonic()+5
            while True:
                try:socket.recv(timeout=max(.01,deadline-time.monotonic()))
                except ConnectionClosed:break
                assert time.monotonic()<deadline,'Killed API socket stayed open'
        live=[]
        for index in indices:services.launch_api(index)
        for index in indices:f.until(lambda:ready(index))
        assert all(services.processes[key].pid!=pid for key,pid in old_pids.items())
        repeated=f.post(f.host2,path,intent)
        assert repeated['repeated']
        assert fingerprint(upper)==original
        current=f.get(f.host2,f.base)
        assert all(current[k]==phase[k] for k in ('status','phase_type','round_number'))
        assert any(v['id']==vote['vote_round_id'] and v['status']=='open' for v in f.get(f.host,f.v2+'/votes')['items'])
        assert len(f.get(f.host,f.base+'/game/events/scheduled'))==1
        replay=f.sync(f.a2,token);assert len(replay['deliveries'])==1 and not replay['has_more']
        resumed=f.ws(2,f.a2,replay['next_cursor']);resumed.close()
        assert not f.sync(f.a1,replay['next_cursor'])['deliveries']
        common_page=f.get(f.a1,f.v2+'/channels/'+common['id']+'/timeline')
        item=next(row for row in common_page['items'] if row['text']==intent['text'])
        f.post(f.a1,f.v2+'/channels/'+common['id']+'/read',{'visible_item_id':item['id']})
        read_before=query('SELECT position FROM channel_reads WHERE room_id=%s AND user_id=%s AND channel_id=%s',(f.room['id'],f.ids[1],common['id']))[0][0]
        older=next(row for row in common_page['items'] if row['text']=='KT3 worker offline')
        f.post(f.a2,f.v2+'/channels/'+common['id']+'/read',{'visible_item_id':older['id']})
        assert query('SELECT position FROM channel_reads WHERE room_id=%s AND user_id=%s AND channel_id=%s',(f.room['id'],f.ids[1],common['id']))[0][0]==read_before
        assert common['id'] not in f.get(f.a2,f.v2+'/channels/read-state')['unread_channel_ids']
        f.cmd(f.host,f.base+'/votes/'+vote['vote_round_id']+'/close')
        proof['restart']={'initial_api_pids':old_pids,'replacement_api_pids':{k:services.processes[k].pid for k in old_pids},
            'journal_upper_bound':upper,'journal_before_sha256':original,'journal_after_sha256':fingerprint(upper),
            'response_unconsumed_after_db_commit':True,'read_position_did_not_regress':True}
        f.passed('KT3-all-API-SIGKILL-with-Redis-down-lost-ACK-retry-cursor-phase-vote-schedule-and-monotonic-read')

        # Each restarted API needs a real v2 socket before its lazy subscriber
        # is expected to exist. Reopening only worker2 would prove only one.
        current_token=f.sync(f.a1)['next_cursor']
        live=[f.ws(index,f.a1 if index%2 else f.a2,current_token) for index in indices]
        docker('start',services.name)
        f.until(cache_ready);f.until(lambda:pending()==0)
        f.until(lambda:cache.pubsub_numsub('ma-soi:room-events')[0][1]>=services.api_workers)
        before=query('SELECT count(*) FROM room_deliveries WHERE room_id=%s',(f.room['id'],))[0][0]
        sequence=query('SELECT sequence FROM game_events WHERE id=%s',(event,))[0][0]
        hint=json.dumps({'room_id':f.room['id'],'sequence':sequence})
        for _ in range(3):cache.publish('ma-soi:room-events',hint)
        time.sleep(.6)
        assert query('SELECT count(*) FROM room_deliveries WHERE room_id=%s',(f.room['id'],))[0][0]==before
        assert fingerprint(upper)==original;exact(event)
        proof['redis']={'api_subscribers_after_restart':cache.pubsub_numsub('ma-soi:room-events')[0][1],
            'pending_after_recovery':pending(),'duplicate_hints':3,'delivery_rows_unchanged':True}
        for socket in live:socket.close()
        live=[]
        f.passed('KT3-Redis-restart-resubscribes-all-workers-drains-outbox-and-duplicate-hints-create-no-delivery')

        # Force an actual PostgreSQL error when this intent inserts its outbox,
        # after the event is flushed. Nothing from the transaction may survive.
        bad_id=uuid4();bad_text='KT3 injected SQL failure'
        before_streams=query('SELECT user_id,position,policy_epoch FROM room_delivery_streams WHERE room_id=%s ORDER BY user_id',(f.room['id'],))
        with psycopg.connect(f.direct,autocommit=True) as db:
            db.execute(sql.SQL("CREATE FUNCTION kt3_fail_outbox() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF EXISTS (SELECT 1 FROM game_events WHERE id=NEW.event_id AND client_request_id={}) THEN RAISE EXCEPTION 'KT3 owned outbox failure'; END IF; RETURN NEW; END $$").format(sql.Literal(bad_id)))
            try:
                db.execute('CREATE TRIGGER kt3_fail_outbox BEFORE INSERT ON outbox FOR EACH ROW EXECUTE FUNCTION kt3_fail_outbox()')
                response=f.host.post(path,json={'client_request_id':str(bad_id),'text':bad_text},headers={'Origin':'http://localhost:5173'})
                assert response.status_code==500,response.text[:200]
                assert query('SELECT count(*) FROM game_events WHERE client_request_id=%s',(bad_id,))[0][0]==0
                assert query('SELECT count(*) FROM chat_messages WHERE room_id=%s AND text=%s',(f.room['id'],bad_text))[0][0]==0
                assert query('SELECT user_id,position,policy_epoch FROM room_delivery_streams WHERE room_id=%s ORDER BY user_id',(f.room['id'],))==before_streams
            finally:
                db.execute('DROP TRIGGER IF EXISTS kt3_fail_outbox ON outbox');db.execute('DROP FUNCTION kt3_fail_outbox()')
        success=f.post(f.host2,path,{'client_request_id':str(bad_id),'text':bad_text})
        assert not success['repeated'];exact(source(bad_text))
        f.until(lambda:pending()==0)
        f.until(lambda:query("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND state LIKE 'idle in transaction%%'")[0][0]==0)
        assert all(p.poll() is None for p in services.processes.values())
        proof['rollback']={'expected_HTTP_status':500,'failed_intent_events':0,'failed_intent_chat_sources':0,
            'delivery_streams_unchanged':True,'retry_other_worker_new_single_source':True,'idle_in_transaction_after':0}
        proof['test_source_sha256']=hashlib.sha256((ROOT/'scripts/check_checkpoint_faults.py').read_bytes()).hexdigest()
        f.passed('KT3-real-SQL-error-rolls-back-source-event-outbox-and-stream-position-retry-on-other-worker-succeeds')
        return proof
    finally:
        for socket in live:socket.close()
        cache.close()
