"""Temporal/pool probes for the readonly delivery-session candidate only."""
import asyncio
from uuid import uuid4

from sqlalchemy import select,text,update
from sqlalchemy.exc import DBAPIError


async def verify(candidate,rooms,factory,sessions,token_hash):
    from app import live_v2
    from app.auth import now_utc,POSTGAME_POLICY_VERSION
    from app.chat_cursors import cursor_codec
    from app.db.models import Room,RoomMember,Session
    from types import SimpleNamespace
    normal_scope=live_v2.current_scope;feed_class=candidate.candidate_feed();checks=[]
    room=rooms[0];actor=room.players[0];sid=sessions[token_hash(actor.cookie)]
    probe=SimpleNamespace(user_id=actor.id,session_id=sid,cursor=0)
    codec=cursor_codec()

    class Socket:
        def __init__(self,label='only',hook=None):self.label=label;self.hook=hook;self.frames=[];self.closed=[]
        async def send_json(self,frame):
            self.frames.append(frame)
            if self.hook:
                hook=self.hook;self.hook=None;await hook()
        async def close(self,code):self.closed.append(code)
    async def build(socket):
        async with factory() as db:code,head,epoch=await normal_scope(db,room.id,probe)
        assert code is None
        token=codec.encode(room.id,actor.id,live_v2.LIVE_SCOPE,'room_live',epoch,created=0,updated=0)
        return live_v2.DeliveryConnection(socket,actor.id,sid,0,token,epoch),epoch,head
    def normalized(socket,epoch):
        frames=[]
        for frame in socket.frames:
            item={k:v for k,v in frame.items() if k!='cursor'}
            if 'cursor' in frame:item['position']=codec.decode(frame['cursor'],room.id,actor.id,live_v2.LIVE_SCOPE,'room_live',epoch).created
            frames.append(item)
        return {'frames':frames,'closed':socket.closed}

    # Real send_pending, including opaque cursor and delivery payload parity.
    outputs=[]
    for cls in (live_v2.DeliveryFeed,feed_class):
        socket=Socket();connection,epoch,head=await build(socket);feed=cls(room.id,room.host.id);feed.connections.add(connection)
        pending=await feed.load_pending([connection]);await feed.send_pending(connection,pending[actor.id],None)
        result=normalized(socket,epoch);assert len(result['frames'])==1 and not result['closed']
        assert result['frames'][0]['position']<=head
        outputs.append(result)
    assert outputs[0]==outputs[1]
    checks.append({'case':'actualsend/cursor/deliveryparity','pass':True})

    # Delay only the second socket's authoritative read. Commit revocation from
    # the first send, and ensure the second socket cannot reuse its actor's scope.
    for name,cls in (('baseline',live_v2.DeliveryFeed),('candidate',feed_class)):
        release=asyncio.Event()
        async def revoke():
            async with factory() as db:
                await db.execute(update(RoomMember).where(RoomMember.room_id==room.id,RoomMember.user_id==actor.id).values(consent_version='revoked'))
                await db.commit()
            release.set()
        early=Socket('early',revoke);late=Socket('late');c1,epoch,_=await build(early);c2,_,_=await build(late)
        feed=cls(room.id,room.host.id);feed.connections.update((c1,c2));pending=await feed.load_pending([c1,c2])
        namespace=cls.send_pending.__globals__;saved=namespace['current_scope']
        async def ordered(db,rid,connection):
            if connection.websocket.label=='late':await release.wait()
            return await normal_scope(db,rid,connection)
        namespace['current_scope']=ordered
        try:
            await asyncio.wait_for(asyncio.gather(feed.send_pending(c1,pending[actor.id],None),feed.send_pending(c2,pending[actor.id],None)),3)
            assert len(early.frames)==1 and not early.closed and late.closed==[4403] and not late.frames
            checks.append({'case':name+'-duplicateactor-freshpersocket','late_code':4403,'early_frames':1,'late_frames':0,'pass':True})
        finally:
            namespace['current_scope']=saved;release.set()
            async with factory() as db:
                await db.execute(update(RoomMember).where(RoomMember.room_id==room.id,RoomMember.user_id==actor.id).values(consent_version=POSTGAME_POLICY_VERSION));await db.commit()

    # A committed lifecycle change after reading pending must resync the oldtoken.
    outputs=[]
    for name,cls in (('baseline',live_v2.DeliveryFeed),('candidate',feed_class)):
        socket=Socket();connection,epoch,_=await build(socket);feed=cls(room.id,room.host.id);feed.connections.add(connection)
        pending=await feed.load_pending([connection])
        async with factory() as db:await db.execute(update(Room).where(Room.id==room.id).values(status='finished'));await db.commit()
        try:
            await feed.send_pending(connection,pending[actor.id],None)
            assert socket.frames==[{'type':'resync_required'}] and socket.closed==[4409]
            outputs.append(normalized(socket,epoch))
        finally:
            async with factory() as db:await db.execute(update(Room).where(Room.id==room.id).values(status='playing'));await db.commit()
    assert outputs[0]==outputs[1];checks.append({'case':'epochchange-after-pending','code':4409,'pass':True})

    # Statements can retain plans, never authorization or result rows.
    async with candidate.delivery_read_session() as db:
        connection=await db.connection();raw=await connection.get_raw_connection();driver=raw.driver_connection
        for _ in range(8):assert (await normal_scope(db,room.id,probe))[0] is None
        prepared=await db.scalar(text('SELECT count(*) FROM pg_prepared_statements'))
        threshold=driver.prepare_threshold
        if threshold is not None:assert prepared>0
        async with factory() as writer:
            await writer.execute(update(Session).where(Session.id==sid).values(revoked_at=now_utc()));await writer.commit()
        assert (await normal_scope(db,room.id,probe))[0]==4401
    async with factory() as writer:await writer.execute(update(Session).where(Session.id==sid).values(revoked_at=None));await writer.commit()
    checks.append({'case':'preparedplans-still-fresh-session','prepare_threshold':threshold,'prepared_plan_count':prepared,'revoked_code':4401,'pass':True})

    # An actual failed statement cannot leave the shared pool in autocommit or
    # an aborted transaction. Deliberate probe errors never qualify load gates.
    failure=None
    try:
        async with candidate.delivery_read_session() as db:await db.execute(text('SELECT 1/0'))
    except DBAPIError as error:failure=getattr(error.orig,'sqlstate',None)
    assert failure=='22012'
    async with factory() as db:
        connection=await db.connection();raw=await connection.get_raw_connection()
        assert raw.driver_connection.autocommit is False
        assert (await db.execute(text('SELECT 1'))).scalar_one()==1
    checks.append({'case':'SQLerror-pool-recovery','expected_SQLSTATE':'22012','pass':True})

    async def sleeping():
        async with candidate.delivery_read_session() as db:await db.execute(text('SELECT pg_sleep(30)'))
    task=asyncio.create_task(sleeping())
    try:
        async with factory() as observer:
            sleeping_now=0
            for _ in range(300):
                await observer.execute(text('SELECT pg_stat_clear_snapshot()'))
                sleeping_now=await observer.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid() AND wait_event='PgSleep'"))
                if sleeping_now:break
                await asyncio.sleep(.005)
            assert sleeping_now,'No actual PgSleep query observed'
        task.cancel()
        try:await task
        except asyncio.CancelledError:pass
        else:raise AssertionError('Cancelled read returned success')
        async with factory() as db:
            connection=await db.connection();raw=await connection.get_raw_connection();assert raw.driver_connection.autocommit is False
            assert (await db.execute(text('SELECT 1'))).scalar_one()==1
        checks.append({'case':'actual-query-cancel-pool-recovery','propagated_CancelledError':True,'pass':True})
    finally:
        if not task.done():task.cancel()
        await asyncio.gather(task,return_exceptions=True)
    return checks
