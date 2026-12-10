"""ACK source folding cannot replace receipt proofs or post-wait authority."""
import asyncio
from uuid import UUID

import pytest
from sqlalchemy import event,select,text,update

from app import auth,chat_reads
from app.chat_access import load_authenticated_chat_access
from app.db.models import ChannelRead,ChatMessage,RoomDelivery,RoomMember
from app.db.session import session_factory
from test_chat_timeline import match,command,ORIGIN
from test_channels import catalog,find,v2,addressed


async def send(host,base,ref,body):
    response=await addressed(host,base,ref,command(text=body))
    assert response.status_code==200
    return response.json()['id']


async def receipt_position(db,rid,uid,source):
    return await db.scalar(select(RoomDelivery.position).join(ChatMessage,
        ChatMessage.event_id==RoomDelivery.source_event_id).where(RoomDelivery.room_id==rid,
            RoomDelivery.user_id==uid,ChatMessage.room_id==rid,ChatMessage.id==UUID(source)))


def test_common_ack_uses_one_initial_read_and_keeps_actor_scoped_exact_prefix():
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,b,*_=clients
            ref=find(await catalog(a,base),'common');cid=UUID(ref['id']);url=v2(base)+'/'+ref['id']+'/read'
            first=await send(host,base,ref,'First visible source')
            second=await send(host,base,ref,'Later unread source')
            engine=session_factory().kw['bind'];statements=[]
            def capture(_c,_cu,sql,_p,_ctx,_many):statements.append(sql)
            event.listen(engine.sync_engine,'before_cursor_execute',capture)
            try:
                response=await a.post(url,json={'visible_item_id':'chat:'+first},headers={'Origin':ORIGIN})
            finally:event.remove(engine.sync_engine,'before_cursor_execute',capture)
            assert response.status_code==204 and response.content==b'' and len(statements)==3
            async with session_factory()() as db:
                marker=await db.get(ChannelRead,(rid,UUID(ids[1]),cid))
                assert marker.position==await receipt_position(db,rid,UUID(ids[1]),first)
                assert marker.position<await receipt_position(db,rid,UUID(ids[1]),second)
            assert (await b.post(url,json={'visible_item_id':'chat:'+second},headers={'Origin':ORIGIN})).status_code==204
            async with session_factory()() as db:
                a_marker=await db.get(ChannelRead,(rid,UUID(ids[1]),cid))
                b_marker=await db.get(ChannelRead,(rid,UUID(ids[2]),cid))
                assert a_marker.position==await receipt_position(db,rid,UUID(ids[1]),first)
                assert b_marker.position==await receipt_position(db,rid,UUID(ids[2]),second)
            # A rejected body uses the original auth/error boundary and no source read.
            statements.clear();event.listen(engine.sync_engine,'before_cursor_execute',capture)
            try:
                invalid=await a.post(url,json={'visible_item_id':'chat:'+first,'extra':True},headers={'Origin':ORIGIN})
            finally:event.remove(engine.sync_engine,'before_cursor_execute',capture)
            assert invalid.status_code==422 and len(statements)==1
    asyncio.run(run())


@pytest.mark.parametrize('revocation',('left','consent'))
def test_ack_blocked_on_checkpoint_rechecks_authority_and_rolls_back(revocation):
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,*_=clients;uid=UUID(ids[1])
            ref=find(await catalog(a,base),'common');cid=UUID(ref['id']);url=v2(base)+'/'+ref['id']+'/read'
            source=await send(host,base,ref,'A real delivered prefix')
            factory=session_factory();engine=factory.kw['bind']
            async with factory() as db:
                db.add(ChannelRead(room_id=rid,user_id=uid,channel_id=cid,position=0));await db.commit()
            entered=asyncio.Event();task=None
            def insertion(_c,_cu,sql,_p,_ctx,_many):
                if sql.lstrip().upper().startswith('INSERT INTO CHANNEL_READS'):entered.set()
            event.listen(engine.sync_engine,'before_cursor_execute',insertion)
            try:
                async with factory() as locker:
                    await locker.execute(select(ChannelRead).where(ChannelRead.room_id==rid,
                        ChannelRead.user_id==uid,ChannelRead.channel_id==cid).with_for_update())
                    task=asyncio.create_task(a.post(url,json={'visible_item_id':'chat:'+source},headers={'Origin':ORIGIN}))
                    await asyncio.wait_for(entered.wait(),2)
                    async with factory() as db:
                        blocked=0
                        for _ in range(200):
                            await db.execute(text('SELECT pg_stat_clear_snapshot()'))
                            blocked=await db.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock' AND query ILIKE 'INSERT INTO channel_reads%';"))
                            if blocked:break
                            await asyncio.sleep(.005)
                        assert blocked,'Request never reached the DB row lock'
                        await db.execute(update(RoomMember).where(RoomMember.room_id==rid,RoomMember.user_id==uid).values(
                            **({'left_at':auth.now_utc()} if revocation=='left' else {'consent_version':'revoked'})))
                        await db.commit()
                    await locker.commit()
                response=await asyncio.wait_for(task,3)
                assert response.status_code==403
                async with factory() as db:
                    assert (await db.get(ChannelRead,(rid,uid,cid))).position==0
            finally:
                event.remove(engine.sync_engine,'before_cursor_execute',insertion)
                if task and not task.done():task.cancel();await asyncio.gather(task,return_exceptions=True)
    asyncio.run(run())


def test_direct_service_with_generic_authenticated_scope_keeps_legacy_source_fallback():
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,*_=clients;uid=UUID(ids[1]);ref=find(await catalog(a,base),'common');cid=UUID(ref['id'])
            source=await send(host,base,ref,'Generic service caller')
            async with session_factory()() as db:
                scope=await load_authenticated_chat_access(db,rid,a.cookies.get(auth.COOKIE_NAME),channel_id=cid)
                response=await chat_reads.acknowledge_read(rid,cid,chat_reads.ReadInput(visible_item_id='chat:'+source),scope=scope,db=db)
                assert response.status_code==204
                marker=await db.get(ChannelRead,(rid,uid,cid))
                assert marker.position==await receipt_position(db,rid,uid,source)
    asyncio.run(run())
