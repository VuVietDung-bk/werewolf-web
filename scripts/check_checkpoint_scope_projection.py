"""Read-only real-PG comparison: fresh16-column scope rows versus original four ORM entities."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import time
from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import urlsplit,urlunsplit
from uuid import uuid4

import httpx
import psycopg
from psycopg import sql
from sqlalchemy import event,select,update

ROOT=Path(__file__).resolve().parents[1]


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,default=str).encode()).hexdigest()


async def measure(journal):
    from load_checkpoint_g import seed
    from app import live_v2
    import importlib.util
    from sqlalchemy.dialects import postgresql
    candidate_path=ROOT/'docs/checkpoint-g/sql-7-scope-projection-candidate-20261129.py'
    spec=importlib.util.spec_from_file_location('scope_projection_candidate',candidate_path)
    candidate=importlib.util.module_from_spec(spec);spec.loader.exec_module(candidate)
    current_sql_equal=str(live_v2._CURRENT_SCOPE_QUERY.compile(dialect=postgresql.dialect()))==str(candidate._CURRENT_QUERY.compile(dialect=postgresql.dialect()))
    access_sql_equal=str(live_v2._ACCESS_QUERY.compile(dialect=postgresql.dialect()))==str(candidate._ACCESS_QUERY.compile(dialect=postgresql.dialect()))
    assert current_sql_equal and access_sql_equal,'SQLtext/fieldorder/joins must remain identical'

    from app.auth import token_hash,now_utc,POSTGAME_POLICY_VERSION
    from app.db.models import RoomChannel,RoomDeliveryStream,Session,RoomMember
    from app.db.session import session_factory
    from app.main import app
    factory=session_factory();engine=factory.kw['bind'];rooms=await seed(2,25)
    counts={'queries':0,'checkouts':0};record=False
    def before(*args):
        if record:counts['queries']+=1
    def checkout(*args):
        if record:counts['checkouts']+=1
    event.listen(engine.sync_engine,'before_cursor_execute',before);event.listen(engine.sync_engine,'checkout',checkout)
    results=[];fresh=[]
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://localhost:8000',trust_env=False) as client:
            for room in rooms:
                async with factory() as db:
                    common=await db.scalar(select(RoomChannel.id).where(RoomChannel.room_id==room.id,RoomChannel.kind=='common'))
                for index in range(75):
                    actor=room.players[index%25]
                    response=await client.post(f'/api/v2/rooms/{room.id}/channels/{common}/messages',
                        json={'client_request_id':str(uuid4()),'text':f'Parity fixture {index}'},
                        headers={'Origin':'http://localhost:5173','Cookie':f'ma_soi_session={actor.cookie}'})
                    assert response.status_code in (200,201),('fixture message',response.status_code)
        async with factory() as db:
            sessions=dict((await db.execute(select(Session.token_hash,Session.id))).all())
            session_expiry=dict((await db.execute(select(Session.id,Session.expires_at))).all())
            all_heads={(r,u):p for r,u,p in (await db.execute(select(RoomDeliveryStream.room_id,RoomDeliveryStream.user_id,RoomDeliveryStream.position))).all()}
            isolation=(await db.connection()).default_isolation_level
        def connection(actor,cursor=0,session=None):
            return SimpleNamespace(user_id=actor.id,session_id=session or sessions[token_hash(actor.cookie)],cursor=cursor)
        async def decisions(feed,connections,mode,hook=None):
            rows=await feed.load_pending(connections)
            if hook:await hook()
            wanted=[c for c in connections if not rows[c.user_id]]
            access=(await feed.load_access(wanted) if mode=='baseline' else await candidate.load_access(feed,wanted)) if wanted else {}
            output=[]
            for c in connections:
                scope=access.get(c.session_id,(4401,0,None))
                if rows[c.user_id]:
                    async with factory() as db:scope=await (live_v2.current_scope if mode=='baseline' else candidate.current_scope)(db,feed.room_id,c)
                code,head,epoch=scope
                output.append({'user':str(c.user_id),'session':str(c.session_id),'cursor':c.cursor,
                    'code':code,'head':head if code is None else None,'epoch':epoch.hex() if epoch and code is None else None,
                    'eligible_rows':[] if code else [str(r['id']) for r in rows[c.user_id] if c.cursor<r['position']<=head]})
            return output,rows
        for ri,room in enumerate(rooms):
            actors=[room.host,*room.players];feed=live_v2.DeliveryFeed(room.id,room.host.id)
            head=lambda a:all_heads.get((room.id,a.id),0)
            cases=[('one-active',[connection(actors[1])]),('two-active',[connection(a) for a in actors[:2]]),
                ('four-active',[connection(a) for a in actors[:4]]),('eight-active',[connection(a) for a in actors[:8]]),
                ('all-active',[connection(a) for a in actors]),('all-idle',[connection(a,head(a)) for a in actors]),
                ('mixed',[connection(a,head(a) if i%2 else 0) for i,a in enumerate(actors)]),
                ('duplicate-socket-cursors',[connection(actors[1],0),connection(actors[1],head(actors[1])),connection(actors[2])]),
                ('foreign-and-missing-session',[connection(rooms[1-ri].players[0]),connection(actors[1],session=uuid4()),connection(actors[2])]),
                ('wrong-session-user',[connection(actors[1],session=sessions[token_hash(actors[2].cookie)])]),
                ('beyond-head',[connection(a,2**53+7) for a in actors[:2]])]
            for label,connections in cases:
                expected,rows=await decisions(feed,connections,'baseline');actual,_=await decisions(feed,connections,'candidate');assert actual==expected,(ri,label)
                async with factory() as db:
                    for c in connections:
                        assert await live_v2.current_scope(db,room.id,c)==await candidate.current_scope(db,room.id,c),(ri,label,'full-scope-tuple')
                assert await feed.load_access(connections)==await candidate.load_access(feed,connections),(ri,label,'full-batch-tuples')
                times={'baseline':[],'candidate':[]};counters={'baseline':[],'candidate':[]}
                for repeat in range(6):
                    for mode in (('baseline','candidate') if repeat%2==0 else ('candidate','baseline')):
                        counts.update(queries=0,checkouts=0);record=True;began=time.process_time()
                        try:value,_=await decisions(feed,connections,mode)
                        finally:elapsed=(time.process_time()-began)*1000;record=False
                        assert value==expected;times[mode].append(elapsed);counters[mode].append(dict(counts))
                row={'room_index':ri,'case':label,'connections':len(connections),'pending_users':sum(bool(v) for v in rows.values()),
                    'identical':True,'decision_digest':digest(expected),'CPU_ms_samples':times,
                    'CPU_ms_median':{k:statistics.median(v) for k,v in times.items()},'actual_counters':counters}
                results.append(row)
                with journal.open('a') as f:json.dump(row,f);f.write('\n')
                print(json.dumps({'case':f'{ri}:{label}','CPU_ms':row['CPU_ms_median'],'baseline':counters['baseline'][0],'candidate':counters['candidate'][0]}),flush=True)
            # Commit revocation only after pending rows have been loaded. Both
            # branches must freshly observe it; idle checks cannot be skipped.
            target=room.players[0];sid=sessions[token_hash(target.cookie)]
            for kind in ('kick','logout','expiry','consent'):
                for idle in (False,True):
                    async def mutate(restore=False):
                        async with factory() as db:
                            if kind=='kick':await db.execute(update(RoomMember).where(RoomMember.room_id==room.id,RoomMember.user_id==target.id).values(left_at=None if restore else now_utc()))
                            elif kind=='logout':await db.execute(update(Session).where(Session.id==sid).values(revoked_at=None if restore else now_utc()))
                            elif kind=='expiry':await db.execute(update(Session).where(Session.id==sid).values(expires_at=session_expiry[sid] if restore else now_utc()-timedelta(days=1)))
                            else:await db.execute(update(RoomMember).where(RoomMember.room_id==room.id,RoomMember.user_id==target.id).values(consent_version=POSTGAME_POLICY_VERSION if restore else 'probe-revoked'))
                            await db.commit()
                    outputs=[]
                    for mode in ('baseline','candidate'):
                        await mutate(True)
                        value,_=await decisions(feed,[connection(target,head(target) if idle else 0)],mode,mutate)
                        assert value[0]['code']==(4403 if kind in ('kick','consent') else 4401);outputs.append(value)
                        await mutate(True)
                    assert outputs[0]==outputs[1]
                    fresh.append({'room_index':ri,'mutation_after_pending':kind,'idle':idle,'parity':True,'denied_code':outputs[0][0]['code']})
        return {'result':'pass','cases':results,'fresh_revocations':fresh,'isolation_observed':isolation,
            'fixture':{'rooms':2,'players_each':25,'common_sources_each':75},
            'SQLtext_identical':{'current':current_sql_equal,'batch':access_sql_equal},'extra_semantics':await extra_checks(rooms,sessions,session_expiry,live_v2,candidate),
            'limits':['App source unchanged. Candidate selects exactly the same16 mappedcolumns/joins/binds; it creates immutable local tuples instead of ORMentities.',
                'Every lookup is a fresh SQL read. Same ORM autoflush behavior; no authority/object/result cache.',
                'Compare full scope tuples and observable send/close decisions. Denied fields are not exposed on wire.',
                'Six alternating CPU samples retained for every case; sequential SQL microcomparison is not parallel/network/DOM capacity.',
                'Fresh revoke commits between pending and scope reads; all matching proofs and full qualification renew after adoption.']}
    finally:
        event.remove(engine.sync_engine,'before_cursor_execute',before);event.remove(engine.sync_engine,'checkout',checkout);await engine.dispose()



async def extra_checks(rooms,sessions,session_expiry,baseline,candidate):
    from app.auth import token_hash,POSTGAME_POLICY_VERSION,now_utc
    from app.db.models import Room,RoomMember,Session
    from app.db.session import session_factory
    factory=session_factory();room=rooms[0];actor=room.players[0]
    c=SimpleNamespace(user_id=actor.id,session_id=sessions[token_hash(actor.cookie)],cursor=0)
    host=SimpleNamespace(user_id=room.host.id,session_id=sessions[token_hash(room.host.cookie)],cursor=0)
    rows=[]
    async def same(label,rid,who):
        async with factory() as db:
            a=await baseline.current_scope(db,rid,who);b=await candidate.current_scope(db,rid,who)
            assert a==b,(label,a,b)
        rows.append({'case':label,'full_scope_tuple_equal':True,'code':a[0]})
    await same('missing-room',uuid4(),c)
    async with factory() as db:
        empty=Room(owner_user_id=room.host.id,code=uuid4().hex[:12],name='Empty scope',seat_limit=2);db.add(empty);await db.commit();empty_id=empty.id
    await same('owner-without-member-or-stream',empty_id,host)
    await same('nonmember-without-stream',empty_id,c)
    for status in ('open','finished'):
        async with factory() as db:
            await db.execute(update(Room).where(Room.id==room.id).values(status=status))
            await db.execute(update(RoomMember).where(RoomMember.room_id==room.id,RoomMember.user_id==actor.id).values(left_at=now_utc()))
            await db.commit()
        await same('former-consenting-member-'+status,room.id,c)
    async with factory() as db:
        await db.execute(update(Room).where(Room.id==room.id).values(status='open'))
        await db.execute(update(RoomMember).where(RoomMember.room_id==room.id,RoomMember.user_id==actor.id).values(left_at=None));await db.commit()
    for autoflush in (True,False):
        values=[]
        for read in (baseline.current_scope,candidate.current_scope):
            async with factory() as db:
                obj=await db.get(Room,room.id);obj.status='finished'
                if autoflush:value=await read(db,room.id,c)
                else:
                    with db.no_autoflush:value=await read(db,room.id,c)
                values.append(value);await db.rollback()
        assert values[0]==values[1],('autoflush',autoflush)
        rows.append({'case':'autoflush-'+str(autoflush),'full_scope_tuple_equal':True})
    async with factory() as db:
        obj=await db.get(Session,c.session_id);obj.revoked_at=now_utc()
        assert (await candidate.current_scope(db,room.id,c))[0]==4401
        await db.rollback()
    rows.append({'case':'uncommitted-session-revoke-autoflush','denied':True})
    return rows


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    if args.report.exists():p.error('Choose a new report')
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('127.0.0.1','localhost') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':p.error('Owned55432base only')
    name='ma_soi_scope_projection_'+uuid4().hex[:12];env={**os.environ,'DATABASE_URL':urlunsplit(parsed._replace(path='/'+name)),'APP_ENV':'local',
        'DB_POOL_SIZE':'1','DB_MAX_OVERFLOW':'0','APP_ORIGINS':'http://localhost:5173'};os.environ.update(env)
    with psycopg.connect(urlunsplit(parsed._replace(scheme='postgresql',path='/postgres')),autocommit=True) as db:
        db.execute(sql.SQL('CREATE DATABASE {} TEMPLATE template0 ENCODING \'UTF8\'').format(sql.Identifier(name)))
        try:
            subprocess.run([str(ROOT/'.venv/bin/alembic'),'-c','backend/alembic.ini','upgrade','head'],cwd=ROOT,env=env,check=True,capture_output=True)
            from check_checkpoint_sql3_plans import source_hash
            original=source_hash();result=asyncio.run(measure(args.report.with_suffix('.cases.jsonl')));assert source_hash()==original;result['backend_source_sha256']=original
        except Exception as error:result={'result':'fail','error_type':type(error).__name__,'message':str(error)[:300]}
        finally:db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    result['owned_database_dropped']=True;result['test_source_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();result['candidate_sha256']=hashlib.sha256((ROOT/'docs/checkpoint-g/sql-7-scope-projection-candidate-20261129.py').read_bytes()).hexdigest()
    with args.report.open('x') as f:json.dump(result,f,indent=2,default=str);f.write('\n')
    print(json.dumps({'result':result['result'],'cases':len(result.get('cases',[])),'fresh_revocations':len(result.get('fresh_revocations',[])),'error_type':result.get('error_type'),'message':result.get('message')}),flush=True)
    if result['result']!='pass':raise SystemExit(1)


if __name__=='__main__':main()
