"""Real-PG prototype for one-query authenticated chat access; app stays unchanged."""
import argparse,asyncio,hashlib,importlib.util,json,os,statistics,subprocess,time
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit,urlunsplit
from uuid import uuid4
import psycopg
from psycopg import sql
from sqlalchemy import event,inspect,select,update
from sqlalchemy.dialects import postgresql
ROOT=Path(__file__).resolve().parents[1]


def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,default=str).encode()).hexdigest()


def normalized(value):
    user,access=value
    def entity(obj):
        return None if obj is None else {c.key:getattr(obj,c.key) for c in inspect(type(obj)).columns}
    return {'user':entity(user),'actor_id':access.actor_id,
        **{key:entity(getattr(access,key)) for key in ('room','member','snapshot','assignment','state','mute','resolved_channel')},
        'resolved_channel_id':access.resolved_channel_id,'is_host':access.is_host,'is_muted':access.is_muted,
        'role':access.role_state[0] if access.role_state else None}


async def measure(journal):
    from load_checkpoint_g import seed
    from app.auth import lookup_session,token_hash,now_utc,POSTGAME_POLICY_VERSION,_SESSION_LOOKUP
    from app.chat_access import load_chat_access,_ACCESS_QUERY,_CHANNEL_ACCESS_QUERY
    from app.channels import resolve_channel
    from app.db.models import Room,RoomMember,RoomChannel,Session
    from app.db.session import session_factory
    from fastapi import HTTPException
    path=ROOT/'docs/checkpoint-g/sql-7-auth-access-candidate-20261129.py'
    spec=importlib.util.spec_from_file_location('combined_access',path);candidate=importlib.util.module_from_spec(spec);spec.loader.exec_module(candidate)
    factory=session_factory();engine=factory.kw['bind'];rooms=await seed(2,25)
    counts={'queries':0,'checkouts':0};record=False
    def before(*args):
        if record:counts['queries']+=1
    def checkout(*args):
        if record:counts['checkouts']+=1
    event.listen(engine.sync_engine,'before_cursor_execute',before);event.listen(engine.sync_engine,'checkout',checkout)
    async def baseline(db,rid,token,cid):
        identity=await lookup_session(db,token)
        if identity is None:raise HTTPException(status_code=401,detail='Phiên không hợp lệ hoặc đã hết hạn')
        user=identity[0];return user,await load_chat_access(db,rid,user.id,channel_id=cid)
    rows=[];semantics=[];plans=[]
    try:
        async with factory() as db:
            channels=(await db.scalars(select(RoomChannel))).all()
            sessions=dict((await db.execute(select(Session.token_hash,Session.id))).all())
            original_expiry=dict((await db.execute(select(Session.id,Session.expires_at))).all())
        async def execute(mode,rid,token,cid,repeatable=False,*,timed=False):
            nonlocal record
            counts.update(queries=0,checkouts=0);record=timed;start=time.process_time()
            value=None;error=None
            try:
                async with factory() as db:
                    if repeatable:await db.connection(execution_options={'isolation_level':'REPEATABLE READ'})
                    try:
                        value=await (baseline(db,rid,token,cid) if mode=='baseline' else candidate.authenticated_access(db,rid,token,channel_id=cid))
                    except HTTPException as e:error={'status':e.status_code,'detail':e.detail}
                    elapsed=(time.process_time()-start)*1000;record=False
                    output=error or {'status':200,'values':normalized(value)}
                    if value and cid:
                        try:ref=await resolve_channel(db,rid,cid,value[0],access=value[1]);output['channel']=ref.model_dump(mode='json')
                        except HTTPException as e:output['channel_error']={'status':e.status_code,'detail':e.detail}
                return output,elapsed,dict(counts)
            finally:record=False
        async def case(label,rid,token,cid=None,rr=False):
            a,_,_=await execute('baseline',rid,token,cid,rr);b,_,_=await execute('candidate',rid,token,cid,rr);assert a==b,label
            times={'baseline':[],'candidate':[]};counters={'baseline':[],'candidate':[]}
            for repeat in range(6):
                for mode in (('baseline','candidate') if repeat%2==0 else ('candidate','baseline')):
                    value,cpu,count=await execute(mode,rid,token,cid,rr,timed=True);assert value==a,label
                    times[mode].append(cpu);counters[mode].append(count)
            old,new=counters['baseline'][0],counters['candidate'][0]
            assert all(c==old for c in counters['baseline']) and all(c==new for c in counters['candidate'])
            assert old['checkouts']==new['checkouts'] and new['queries']<=old['queries']
            if a['status'] in (200,403,404):assert old['queries']==2 and new['queries']==1
            row={'case':label,'repeatable_read':rr,'status':a['status'],'capability_status':a.get('channel_error',{}).get('status'),
                'identical_all_values_and_capabilities':True,'output_digest':digest(a),'CPU_ms_samples':times,
                'CPU_ms_median':{m:statistics.median(v) for m,v in times.items()},'actual_counters':counters}
            rows.append(row)
            with journal.open('a') as f:json.dump(row,f);f.write('\n')
            print(json.dumps({k:row[k] for k in ('case','status','CPU_ms_median')}),flush=True)
        for ri,room in enumerate(rooms):
            own=[c for c in channels if c.room_id==room.id];foreign=next(c.id for c in channels if c.room_id!=room.id)
            selected=[None,*[c.id for c in own if c.kind in ('common','team')],next(c.id for c in own if c.kind=='moderator_dm'),uuid4(),foreign]
            for label,actor in [('host',room.host),('player',room.players[0]),('other-player',room.players[1]),('outsider',rooms[1-ri].players[0])]:
                for ci,cid in enumerate(selected):await case(f'{ri}:{label}:channel{ci}',room.id,actor.cookie,cid)
            for token,label in [(None,'missingcookie'),('invalid-cookie','invalidcookie')]:
                for rid,key in [(room.id,'existingroom'),(uuid4(),'missingroom')]:await case(f'{ri}:{label}:{key}',rid,token)
            await case(f'{ri}:validcookie-missingroom',uuid4(),room.players[0].cookie)
            await case(f'{ri}:snapshot-RR',room.id,room.players[0].cookie,rr=True)
            target=room.players[0];sid=sessions[token_hash(target.cookie)]
            for change in ('revoked','expired','left','badconsent','finished-left'):
                async with factory() as db:
                    if change=='revoked':await db.execute(update(Session).where(Session.id==sid).values(revoked_at=now_utc()))
                    elif change=='expired':await db.execute(update(Session).where(Session.id==sid).values(expires_at=now_utc()-timedelta(days=1)))
                    elif change=='left':await db.execute(update(RoomMember).where(RoomMember.room_id==room.id,RoomMember.user_id==target.id).values(left_at=now_utc()))
                    elif change=='badconsent':await db.execute(update(RoomMember).where(RoomMember.room_id==room.id,RoomMember.user_id==target.id).values(consent_version='revoked'))
                    else:
                        await db.execute(update(Room).where(Room.id==room.id).values(status='finished'))
                        await db.execute(update(RoomMember).where(RoomMember.room_id==room.id,RoomMember.user_id==target.id).values(left_at=now_utc()))
                    await db.commit()
                await case(f'{ri}:{change}',room.id,target.cookie,selected[1])
                if change in ('revoked','expired'):await case(f'{ri}:{change}-missingroom',uuid4(),target.cookie)
                async with factory() as db:
                    await db.execute(update(Session).where(Session.id==sid).values(revoked_at=None,expires_at=original_expiry[sid]))
                    await db.execute(update(RoomMember).where(RoomMember.room_id==room.id,RoomMember.user_id==target.id).values(left_at=None,consent_version=POSTGAME_POLICY_VERSION))
                    await db.execute(update(Room).where(Room.id==room.id).values(status='playing'));await db.commit()
            # Real server work for both fixed SQL graphs; scrub all predicates.
            for actor in (room.host,room.players[0]):
                params={'auth_token_hash':token_hash(actor.cookie),'auth_checked_at':now_utc(),'chat_access_actor_id':actor.id,
                    'chat_access_room_id':room.id,'chat_access_channel_id':selected[1],'joined_access_room':room.id,'joined_access_channel':selected[1]}
                for with_channel in (False,True):
                    querysets={'baseline':[_SESSION_LOOKUP,_CHANNEL_ACCESS_QUERY if with_channel else _ACCESS_QUERY],
                        'candidate':[candidate._CHANNEL_QUERY if with_channel else candidate._QUERY]}
                    measured={}
                    async with factory() as db:
                        connection=await db.connection()
                        for mode,queries in querysets.items():
                            results=[]
                            for query in queries:
                                statement='EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) '+str(query.compile(dialect=postgresql.dialect()))
                                plan=(await connection.exec_driver_sql(statement,params)).scalar_one()[0]
                                node=plan['Plan'];assert node['Actual Rows']<=1
                                results.append({'execution_ms':plan['Execution Time'],'planning_ms':plan['Planning Time'],
                                    'actual_rows':node['Actual Rows'],'shared_hit_blocks':node.get('Shared Hit Blocks',0),'shared_read_blocks':node.get('Shared Read Blocks',0)})
                            measured[mode]=results
                    plans.append({'room_index':ri,'actor':'host' if actor is room.host else 'player','channel':with_channel,'plans':measured})
        return {'result':'pass','cases':rows,'EXPLAIN_work':plans,'fixture':{'rooms':2,'players_each':25},
            'limits':['Prototype only; app source unchanged. Full returned ORM column values and channel capability/error responses compared on committed fixtures.',
                'Six alternating CPU samples retained; no network/parallel/DOM/scale approval. Query timing includes decoding, not just DB CPU.',
                'Invalid cookie is401 before room errors. Actor comes from validated session; optional relations use full bound keys and never multiply rows.',
                'SnapshotRR set before combined authentication/read. Final ACK fresh recheck and command lock/recheck paths remain unchanged.']}
    finally:
        event.remove(engine.sync_engine,'before_cursor_execute',before);event.remove(engine.sync_engine,'checkout',checkout);await engine.dispose()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    if args.report.exists():p.error('Choose a new report')
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('127.0.0.1','localhost') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':p.error('Owned55432base only')
    name='ma_soi_auth_access_'+uuid4().hex[:12];env={**os.environ,'DATABASE_URL':urlunsplit(parsed._replace(path='/'+name)),'APP_ENV':'local',
        'DB_POOL_SIZE':'1','DB_MAX_OVERFLOW':'0','APP_ORIGINS':'http://localhost:5173'};os.environ.update(env)
    with psycopg.connect(urlunsplit(parsed._replace(scheme='postgresql',path='/postgres')),autocommit=True) as db:
        db.execute(sql.SQL('CREATE DATABASE {} TEMPLATE template0 ENCODING \'UTF8\'').format(sql.Identifier(name)))
        try:
            subprocess.run([str(ROOT/'.venv/bin/alembic'),'-c','backend/alembic.ini','upgrade','head'],cwd=ROOT,env=env,check=True,capture_output=True)
            from check_checkpoint_sql3_plans import source_hash
            original=source_hash();result=asyncio.run(measure(args.report.with_suffix('.cases.jsonl')));assert source_hash()==original;result['backend_source_sha256']=original
        except Exception as error:result={'result':'fail','error_type':type(error).__name__,'message':str(error)[:300]}
        finally:db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    result['owned_database_dropped']=True;result['test_source_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with args.report.open('x') as f:json.dump(result,f,indent=2,default=str);f.write('\n')
    print(json.dumps({'result':result['result'],'cases':len(result.get('cases',[])),'error_type':result.get('error_type'),'message':result.get('message')}),flush=True)
    if result['result']!='pass':raise SystemExit(1)


if __name__=='__main__':main()
