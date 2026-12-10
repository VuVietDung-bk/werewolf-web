"""Real-PG prototype for content-free per-room hints; app publisher unchanged."""
import argparse,asyncio,hashlib,json,os,subprocess
from pathlib import Path
from urllib.parse import urlsplit,urlunsplit
from uuid import uuid4

import psycopg
from psycopg import sql
import redis.asyncio as redis
from sqlalchemy import select,update,delete

ROOT=Path(__file__).resolve().parents[1]


class Publisher:
    def __init__(self,fail_on=None,hold=False):
        self.messages=[];self.calls=0;self.fail_on=fail_on;self.hold=hold;self.entered=asyncio.Event();self.release=asyncio.Event()
    async def publish(self,channel,value):
        self.calls+=1
        if self.calls==self.fail_on:raise redis.ConnectionError('Controlled unavailable Redis')
        data=json.loads(value);assert set(data)=={'room_id','sequence'} and 'not-for-redis' not in value
        self.messages.append((channel,data));self.entered.set()
        if self.hold:await self.release.wait()
        await asyncio.sleep(.001)
        return 0


async def candidate(db,client):
    from app.db.models import Outbox,GameEvent
    from app.outbox_worker import BATCH_SIZE,CHANNEL
    from app.auth import now_utc
    async with db.begin():
        rows=(await db.execute(select(Outbox,GameEvent).join(GameEvent,GameEvent.id==Outbox.event_id)
            .where(Outbox.published_at.is_(None)).order_by(Outbox.created_at,Outbox.id)
            .limit(BATCH_SIZE).with_for_update(of=Outbox,skip_locked=True))).all()
        groups={}
        for pending,event in rows:groups.setdefault(event.room_id,[]).append((pending,event))
        count=0
        for room,group in groups.items():
            for pending,event in group:pending.attempts+=1
            try:await client.publish(CHANNEL,json.dumps({'room_id':str(room),'sequence':max(event.sequence for _,event in group)},separators=(',',':')))
            except (redis.RedisError,OSError,asyncio.TimeoutError):return count,True
            stamp=now_utc()
            for pending,event in group:pending.published_at=stamp;count+=1
        return count,False


def sha(value):return hashlib.sha256(json.dumps(value,sort_keys=True,default=str).encode()).hexdigest()


async def measure():
    from load_checkpoint_g import seed
    from app.db.models import Outbox,GameEvent,RoomDelivery,Session
    from app.db.session import session_factory
    from app.db.events import append_event
    from app.auth import token_hash
    from app.live import RoomFeed,Connection
    from app.outbox_worker import publish_batch,CHANNEL
    factory=session_factory();rooms=await seed(4,4);results=[]
    async def create(count,room_count):
        async with factory() as db:
            await db.execute(delete(GameEvent));await db.commit()
            for i in range(count):
                room=rooms[i%room_count]
                await append_event(db,room.id,room.host.id,'room.probe_hint','room',{'secret':'not-for-redis','index':i})
            await db.commit()
    async def ledger():
        async with factory() as db:
            events=[dict(r) for r in (await db.execute(select(GameEvent.__table__).order_by(GameEvent.id))).mappings()]
            deliveries=[dict(r) for r in (await db.execute(select(RoomDelivery.__table__).order_by(RoomDelivery.id))).mappings()]
            count=len((await db.scalars(select(Outbox.id))).all())
        assert count==len(events)
        return sha((events,deliveries)),len(events),len(deliveries)
    async def state():
        async with factory() as db:return [dict(r) for r in (await db.execute(select(Outbox.id,Outbox.attempts,Outbox.published_at,GameEvent.room_id,GameEvent.sequence)
            .join(GameEvent,GameEvent.id==Outbox.event_id).order_by(Outbox.id))).mappings()]
    async def reset():
        async with factory() as db:await db.execute(update(Outbox).values(attempts=0,published_at=None));await db.commit()
    async def call(fn,client):
        async with factory() as db:return await fn(db,client)
    async def replay():
        frames=[]
        class Socket:
            async def send_json(self,frame):frames.append(frame)
        for room in rooms:
            async with factory() as db:sid=await db.scalar(select(Session.id).where(Session.token_hash==token_hash(room.host.cookie)))
            feed=RoomFeed(room.id,room.host.id);feed.connections.add(Connection(Socket(),room.host.id,sid,0))
            for _ in range(20):
                if not await feed.poll_once():break
            else:raise AssertionError('Unboundedreplay')
        return sorted((r['event_id'],r['sequence']) for r in frames)
    async def covered(client,rows):
        maxima={}
        for channel,data in client.messages:
            assert channel==CHANNEL
            maxima[data['room_id']]=max(maxima.get(data['room_id'],-1),data['sequence'])
        assert all(r['sequence']<=maxima.get(str(r['room_id']),-1) for r in rows if r['published_at'] is not None)
    try:
        for label,count,room_count in (('one-room100',100,1),('four-room100',100,4),('batch-bound101',101,1)):
            await create(count,room_count);before=await ledger();expected=await replay();modes={}
            for mode,fn in (('baseline',publish_batch),('coalesced',candidate)):
                await reset();client=Publisher();first=await call(fn,client);assert first==(min(100,count),False)
                after_first=await state();assert sum(r['published_at'] is not None for r in after_first)==min(100,count)
                await covered(client,after_first)
                second=await call(fn,client);assert second==(max(0,count-100),False)
                final=await state();assert all(r['published_at'] is not None and r['attempts']==1 for r in final)
                assert await call(fn,client)==(0,False);assert await ledger()==before and await replay()==expected
                assert len(expected)==count
                modes[mode]={'first_published_rows':first[0],'second_published_rows':second[0],'Redis_packets':client.calls,'journal_and_deliveries_digest':before[0],'replayed_sources':len(expected)}
            assert modes['coalesced']['Redis_packets']==(room_count if count<=100 else 2)
            results.append({'case':label,'modes':modes,'identical_durable_ledger_and_DB_replay':True})
            print(json.dumps(results[-1]),flush=True)
        for fail_on in (1,2):
            await create(100,4);before=await ledger();modes={}
            for mode,fn in (('baseline',publish_batch),('coalesced',candidate)):
                await reset();client=Publisher(fail_on=fail_on);published,failed=await call(fn,client);assert failed
                initial=await state();assert sum(r['published_at'] is not None for r in initial)==published
                await covered(client,initial);client.fail_on=None
                retried,failed=await call(fn,client);assert not failed and published+retried==100
                final=await state();assert all(r['published_at'] is not None and r['attempts']>=1 for r in final)
                await covered(client,final);assert await ledger()==before
                modes[mode]={'published_before_failure':published,'published_on_retry':retried,'retry_attempted_rows':sum(r['attempts']>1 for r in final),'Redis_packets_attempted':client.calls}
            results.append({'case':f'fail-packet{fail_on}-then-retry','modes':modes,'all_rows_covered_after_retry':True})
            print(json.dumps(results[-1]),flush=True)
        await create(100,4);before=await ledger()
        for mode,fn in (('baseline',publish_batch),('coalesced',candidate)):
            await reset();client=Publisher(hold=True);task=asyncio.create_task(call(fn,client))
            await asyncio.wait_for(client.entered.wait(),3);task.cancel()
            try:await task
            except asyncio.CancelledError:pass
            else:raise AssertionError('Cancellation swallowed')
            rows=await state();assert all(r['published_at'] is None and r['attempts']==0 for r in rows)
            client.hold=False;assert await call(fn,client)==(100,False)
            assert await ledger()==before;assert all(r['published_at'] is not None for r in await state())
            results.append({'case':mode+'-cancel-after-hint-before-ACK','all_row_updates_rolled_back':True,'durable_ledger_unchanged':True,'retry_published_rows':100})
        await create(201,4);before=await ledger()
        for mode,fn in (('baseline',publish_batch),('coalesced',candidate)):
            await reset();client=Publisher(hold=True)
            first=asyncio.create_task(call(fn,client));await asyncio.wait_for(client.entered.wait(),3)
            second=asyncio.create_task(call(fn,client));await asyncio.sleep(.05);client.hold=False;client.release.set()
            values=await asyncio.gather(first,second);assert sorted(n for n,failed in values)==[100,100] and not any(failed for _,failed in values)
            assert await call(fn,client)==(1,False);rows=await state()
            assert all(r['published_at'] is not None and r['attempts']==1 for r in rows)
            assert await ledger()==before;assert len(await replay())==201
            results.append({'case':mode+'-two-workers-SKIPLOCKED','first_two_published_rows':values,'final_published_rows':1,'all201rows_once_attempted_and_durable':True,'Redis_packets':client.calls})
            print(json.dumps(results[-1]),flush=True)
        return {'result':'pass','cases':results,'limits':['App publisher unchanged; only testlocalcandidate runs. OwnedPG, realjournal/outbox/delivery rows; controlledRedis coroutine, not measurednetworklatency.',
            'DBreplay covers everyevent regardlesspublisherhints. Redis packetscanbe fewer and maxsequencecanmovebackward acrossSKIPLOCKEDbatches; listeners onlywake and DBcursor neverrewinds.',
            'Failureattempts count eachrow covered byitsgroup attempt; groupedfirst/partialfailure rowcounts intentionallydiffer, no failurewaived.','Needs fullbackend/schema/fault/browser/sourceproof andactualgates after any adoption.']}
    finally:await factory.kw['bind'].dispose()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    if args.report.exists():p.error('Choose a new report')
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('127.0.0.1','localhost') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':p.error('Owned55432base only')
    name='ma_soi_coalesce_'+uuid4().hex[:12];env={**os.environ,'DATABASE_URL':urlunsplit(parsed._replace(path='/'+name)),'APP_ENV':'local','DB_POOL_SIZE':'4','DB_MAX_OVERFLOW':'0'};os.environ.update(env)
    with psycopg.connect(urlunsplit(parsed._replace(scheme='postgresql',path='/postgres')),autocommit=True) as db:
        db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        try:
            subprocess.run([str(ROOT/'.venv/bin/alembic'),'-c','backend/alembic.ini','upgrade','head'],cwd=ROOT,env=env,check=True,capture_output=True)
            from check_checkpoint_sql3_plans import source_hash
            before=source_hash();result=asyncio.run(measure());assert source_hash()==before;result['backend_source_sha256']=before
        except Exception as error:result={'result':'fail','error_type':type(error).__name__,'message':str(error)[:300]}
        finally:db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    result.update(owned_database_dropped=True,test_source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    with args.report.open('x') as f:json.dump(result,f,indent=2,default=str);f.write('\n')
    print(json.dumps({'result':result['result'],'cases':len(result.get('cases',[])),'error_type':result.get('error_type'),'message':result.get('message')}),flush=True)
    if result['result']!='pass':raise SystemExit(1)


if __name__=='__main__':main()
