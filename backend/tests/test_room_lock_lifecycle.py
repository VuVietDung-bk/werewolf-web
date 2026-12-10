"""Controlled room-lock contention is separate from query/pool timing."""
import asyncio
from contextvars import ContextVar
from time import perf_counter
from uuid import UUID

from sqlalchemy import event,func,select,text

from app.db.models import GameEvent,Outbox,Room,RoomDelivery
from app.db.session import session_factory
from test_chat_timeline import match,post,command,ORIGIN
from test_channels import catalog,find,v2


async def observe_room_locks():
    observations=[];factory=session_factory();engine=factory.kw['bind'].sync_engine
    label=ContextVar('sql4_lock_label',default=None);lock_sql={}
    def before(connection,cursor,statement,parameters,context,many):
        if label.get() and 'FOR UPDATE' in statement and 'rooms' in statement:
            context.sql4_lock=(label.get(),perf_counter())
    def after(connection,cursor,statement,parameters,context,many):
        if hasattr(context,'sql4_lock'):
            tag,start=context.sql4_lock;lock_sql.setdefault(tag,[]).append(round((perf_counter()-start)*1000,3))
    event.listen(engine,'before_cursor_execute',before);event.listen(engine,'after_cursor_execute',after)
    try:
        async with match() as one:
            async with match() as two:
                specs=[]
                for index,(clients,ids,base,rid) in enumerate((one,two)):
                    vote=await post(clients[0],base+'/votes',command(visibility='secret'))
                    common=find(await catalog(clients[0],base),'common')
                    for kind,actor,path,body in [
                        ('chat',clients[0],v2(base)+'/'+common['id']+'/messages',command(text='Lock probe chat')),
                        ('vote',clients[1],base+'/votes/'+vote['vote_round_id']+'/ballots',command(choice='skip')),
                        ('note',clients[0],base+'/game/players/'+ids[1]+'/actions',command(action='note',text='Lock probe note')),
                    ]:specs.append((index,kind,actor,path,body))
                tasks=[];results=[]
                async def issue(spec):
                    index,kind,actor,path,body=spec;key=f'room-{index}:{kind}';token=label.set(key);start=perf_counter()
                    try:
                        response=await actor.post(path,json=body,headers={'Origin':ORIGIN})
                        assert response.status_code==200,(kind,response.status_code,response.text)
                        results.append({'case':key,'http_service_ms':round((perf_counter()-start)*1000,3)})
                    finally:label.reset(token)
                async with factory() as blocker:
                    blocker_pid=await blocker.scalar(text('SELECT pg_backend_pid()'))
                    await blocker.execute(select(Room.id).where(Room.id==one[3]).with_for_update())
                    try:
                        tasks=[asyncio.create_task(issue(spec)) for spec in specs]
                        # A separate observer owns its own session: these are DB
                        # lock waiters, not requests still in the SQLAlchemy queue.
                        async with factory() as observer:
                            deadline=perf_counter()+4;peak_waiters=0;sample=[]
                            while perf_counter()<deadline:
                                await observer.execute(text('SELECT pg_stat_clear_snapshot()'))
                                sample=(await observer.execute(text("SELECT wait_event,pg_blocking_pids(pid) AS blockers FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock'"))).all()
                                peak_waiters=max(peak_waiters,len(sample))
                                if len(sample)>=3:break
                                await asyncio.sleep(.01)
                            assert len(sample)>=3,('Missing actual PostgreSQL lock waiters',sample)
                        # Commands in another room complete while the first room
                        # remains deliberately locked, proving isolation by room.
                        await asyncio.wait_for(asyncio.gather(*tasks[3:]),3)
                        assert not any(task.done() for task in tasks[:3])
                        await asyncio.sleep(.1)
                        await blocker.rollback()
                        await asyncio.wait_for(asyncio.gather(*tasks[:3]),4)
                        observations.append({'case':'chat-vote-note-same-room-versus-another-room',
                            'observed_pg_lock_waiters':peak_waiters,'blocker_seen':any(blocker_pid in row.blockers for row in sample),
                            'other_room_completed_before_release':3,'controlled_hold_after_detection_ms':100})
                    finally:
                        await blocker.rollback()
                        for task in tasks:
                            if not task.done():task.cancel()
                        await asyncio.gather(*tasks,return_exceptions=True)
                request_ids=[UUID(spec[4]['client_request_id']) for spec in specs]
                async with factory() as db:
                    sources=(await db.scalars(select(GameEvent).where(GameEvent.client_request_id.in_(request_ids)))).all()
                    assert len(sources)==6
                    for source in sources:
                        assert await db.scalar(select(func.count()).select_from(Outbox).where(Outbox.event_id==source.id))==1
                        recipients=(await db.scalars(select(RoomDelivery.user_id).where(RoomDelivery.source_event_id==source.id))).all()
                        assert len(recipients)=={'chat.sent':4,'vote.ballot_submitted':2,'player.note':1}[source.kind]
                    assert engine.pool.checkedout()==1  # Only this observer session.
                observations.append({'case':'six-intents-atomic-event-outbox-exact-audience','events':6,'outbox_rows':6,
                    'deliveries_by_kind':{'chat':4,'secret_vote':2,'note':1}})
                assert engine.pool.checkedout()==0
                return {'checks':observations,'http_commands':results,'room_lock_statement_ms':lock_sql,
                    'limits':['Controlled lock fixture, not a production p95/p99 or pool benchmark.',
                              'FOR UPDATE timings include round trip and event-loop scheduling; actual PostgreSQL lock waits are independently observed.',
                              'No lock is removed; repeated in-transaction room locks are retained.']}
    finally:
        event.remove(engine,'before_cursor_execute',before);event.remove(engine,'after_cursor_execute',after)


def test_room_locks_serialize_same_room_without_blocking_another_room():
    rows=asyncio.run(observe_room_locks())
    assert rows['checks'][0]['blocker_seen']
