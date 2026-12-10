"""Durable rows and DB replay survive fewer room wakeup packets and lost ACKs."""
import asyncio,json
from contextlib import asynccontextmanager
from uuid import uuid4

import redis.asyncio as redis
from sqlalchemy import select

from app.auth import new_session
from app.db.events import append_event
from app.db.models import GameEvent,Outbox,Room,User
from app.db.session import session_factory
from app.live import RoomFeed,Connection
from app.outbox_worker import CHANNEL,publish_batch


class Publisher:
    def __init__(self,fail_on=None,hold=False,delay=0):
        self.fail_on=fail_on;self.hold=hold;self.delay=delay;self.attempted=[];self.sent=[]
        self.entered=asyncio.Event();self.release=asyncio.Event()
    async def publish(self,channel,value):
        message=json.loads(value);assert channel==CHANNEL and set(message)=={'room_id','sequence'}
        assert 'must-not-reach-Redis' not in value
        self.attempted.append(message)
        if len(self.attempted)==self.fail_on:raise redis.ConnectionError('Controlled failed roomhint')
        self.sent.append(message);self.entered.set()
        if self.hold:await self.release.wait()
        if self.delay:await asyncio.sleep(self.delay)
        return 0


@asynccontextmanager
async def sources(count,room_count):
    owners=[];rooms=[];sessions=[];events=[]
    async with session_factory()() as db:
        for i in range(room_count):
            user=User(display_name='Outbox grouped hint fixture');db.add(user);await db.flush()
            session,_=new_session(user.id);db.add(session)
            room=Room(owner_user_id=user.id,code=uuid4().hex[:12],name='Grouped hints',seat_limit=2);db.add(room);await db.flush()
            owners.append(user.id);rooms.append(room.id);sessions.append(session.id)
        for i in range(count):
            n=i%room_count;event=await append_event(db,rooms[n],owners[n],'room.coalesced_fixture','room',{'secret':'must-not-reach-Redis'})
            events.append((event.id,event.room_id,event.sequence))
        await db.commit()
    try:yield rooms,owners,sessions,events
    finally:
        async with session_factory()() as db:
            for rid in rooms:await db.delete(await db.get(Room,rid))
            await db.commit()
            for uid in owners:await db.delete(await db.get(User,uid))
            await db.commit()


async def drain(publisher):
    async with session_factory()() as db:return await publish_batch(db,publisher)


async def state(rooms):
    async with session_factory()() as db:
        return (await db.execute(select(Outbox.attempts,Outbox.published_at,GameEvent.room_id,GameEvent.sequence)
            .join(GameEvent,GameEvent.id==Outbox.event_id).where(GameEvent.room_id.in_(rooms)))).all()


class Sink:
    def __init__(self):self.frames=[]
    async def send_json(self,frame):self.frames.append(frame)


async def replay(rid,uid,sid):
    sink=Sink();feed=RoomFeed(rid,uid);feed.connections.add(Connection(sink,uid,sid,0))
    for _ in range(10):
        if not await feed.poll_once():break
    else:raise AssertionError('Replay did not drain')
    return feed,sink


def test_room_hint_covers_all_claimed_rows_and_retains_every_replay_source():
    async def run():
        async with sources(100,4) as (rooms,owners,sessions,events):
            client=Publisher();assert await drain(client)==(100,False)
            assert len(client.sent)==4
            expected={str(rid):max(seq for _,room,seq in events if room==rid) for rid in rooms}
            assert {message['room_id']:message['sequence'] for message in client.sent}==expected
            assert all(attempts==1 and published is not None for attempts,published,_,_ in await state(rooms))
            for rid,uid,sid in zip(rooms,owners,sessions):
                feed,sink=await replay(rid,uid,sid)
                assert [(frame['event_id'],frame['sequence']) for frame in sink.frames]==[(str(eid),seq) for eid,room,seq in events if room==rid]
                feed.wake.set();assert await feed.poll_once()==0
            assert await drain(client)==(0,False) and len(client.sent)==4
    asyncio.run(run())


def test_coalescing_keeps100row_batch_limit_even_when_publishing_one_packet():
    async def run():
        async with sources(101,1) as (rooms,owners,sessions,events):
            client=Publisher();assert await drain(client)==(100,False)
            rows=await state(rooms);covered=[r for r in rows if r.published_at is not None]
            assert len(covered)==100 and len(client.sent)==1
            assert client.sent[0]['sequence']==max(row.sequence for row in covered)
            # Published flags and hintsequence do not limit committed DB replay.
            feed,sink=await replay(rooms[0],owners[0],sessions[0]);assert len(sink.frames)==101
            assert await drain(client)==(1,False)
            assert all(attempts==1 and published is not None for attempts,published,_,_ in await state(rooms))
            feed.wake.set();assert await feed.poll_once()==0 and len(sink.frames)==101
            assert len(client.sent)==2
    asyncio.run(run())


def test_failed_second_room_hint_preserves_partial_success_and_all_pending_groups():
    async def run():
        async with sources(12,3) as (rooms,owners,sessions,events):
            client=Publisher(fail_on=2);published,failed=await drain(client);assert failed and published==4
            successful={message['room_id'] for message in client.sent};attempted={message['room_id'] for message in client.attempted}
            for tries,stamp,rid,seq in await state(rooms):
                assert tries==int(str(rid) in attempted)
                assert (stamp is not None)==(str(rid) in successful)
            client.fail_on=None;assert await drain(client)==(8,False)
            assert all(stamp is not None and tries>=1 for tries,stamp,_,_ in await state(rooms))
            assert len(client.sent)==3
    asyncio.run(run())


def test_lost_publish_ack_rolls_back_flags_and_duplicate_retry_hint_never_duplicates_DB_replay():
    async def run():
        async with sources(5,1) as (rooms,owners,sessions,events):
            client=Publisher(hold=True);task=asyncio.create_task(drain(client))
            try:
                await asyncio.wait_for(client.entered.wait(),2);task.cancel()
                try:await task
                except asyncio.CancelledError:pass
                else:raise AssertionError('Cancelled publisher returned success')
                assert all(tries==0 and stamp is None for tries,stamp,_,_ in await state(rooms))
                feed,sink=await replay(rooms[0],owners[0],sessions[0]);assert len(sink.frames)==5
                client.hold=False;assert await drain(client)==(5,False)
                assert len(client.sent)==2 and client.sent[0]==client.sent[1]
                feed.wake.set();assert await feed.poll_once()==0 and len(sink.frames)==5
                assert all(tries==1 and stamp is not None for tries,stamp,_,_ in await state(rooms))
            finally:
                client.release.set()
                if not task.done():task.cancel()
                await asyncio.gather(task,return_exceptions=True)
    asyncio.run(run())


def test_two_publishers_skip_locked_rows_and_preserve_201_unique_outbox_sources():
    async def run():
        async with sources(201,4) as (rooms,owners,sessions,events):
            client=Publisher(hold=True,delay=.01);first=asyncio.create_task(drain(client))
            second=None
            try:
                await asyncio.wait_for(client.entered.wait(),2);second=asyncio.create_task(drain(client))
                await asyncio.sleep(.05);client.hold=False;client.release.set()
                results=await asyncio.gather(first,second)
                assert sorted(n for n,failed in results)==[100,100] and not any(failed for _,failed in results)
                assert await drain(client)==(1,False)
                assert all(tries==1 and stamp is not None for tries,stamp,_,_ in await state(rooms))
                assert len(await state(rooms))==201 and len(client.sent)<=9
            finally:
                client.release.set()
                tasks=[first,*([second] if second else [])]
                for task in tasks:
                    if not task.done():task.cancel()
                await asyncio.gather(*tasks,return_exceptions=True)
    asyncio.run(run())



def test_same_room_skiplocked_partition_can_publish_backward_hints_without_replay_loss():
    async def run():
        async with sources(3,1) as (rooms,owners,sessions,events):
            client=Publisher()
            async with session_factory()() as locker:
                # A competing worker owns only the oldest row. Keep the real
                # default100 limit; SQL must skip this row, not block or lose it.
                locked=await locker.scalar(select(Outbox.event_id).join(GameEvent,
                    GameEvent.id==Outbox.event_id).where(GameEvent.room_id==rooms[0],
                        GameEvent.sequence==1).with_for_update(of=Outbox))
                assert locked==events[0][0]
                async with session_factory()() as other:
                    assert await publish_batch(other,client,rooms[0])==(2,False)
                assert [hint['sequence'] for hint in client.sent]==[3]
                await locker.rollback()
            async with session_factory()() as first:
                assert await publish_batch(first,client,rooms[0])==(1,False)
            assert client.sent==[{'room_id':str(rooms[0]),'sequence':3},
                                 {'room_id':str(rooms[0]),'sequence':1}]
            assert all(tries==1 and stamp is not None for tries,stamp,_,_ in await state(rooms))
            feed,sink=await replay(rooms[0],owners[0],sessions[0])
            assert [(frame['event_id'],frame['sequence']) for frame in sink.frames]==[
                (str(eid),seq) for eid,_rid,seq in events]
            feed.wake.set()
            assert await feed.poll_once()==0 and len(sink.frames)==3
    asyncio.run(run())
