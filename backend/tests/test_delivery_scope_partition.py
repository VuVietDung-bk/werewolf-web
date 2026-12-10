"""Pending sockets must keep fresh scope checks; idle revocation cannot disappear."""
import asyncio
from datetime import timedelta
from types import SimpleNamespace
from uuid import UUID,uuid4

import pytest
from sqlalchemy import event,select,update

from app import live_v2
from app.auth import COOKIE_NAME,now_utc,token_hash
from app.chat_cursors import cursor_codec
from app.db.models import RoomMember,Session
from app.db.session import session_factory
from app.room_sync import LIVE_SCOPE
from test_chat_timeline import command,match,post


class Sink:
    def __init__(self):self.frames=[];self.code=None
    async def send_json(self,value):self.frames.append(value)
    async def close(self,code):self.code=code


async def connection(room,client,user):
    user=UUID(user)
    async with session_factory()() as db:
        sid=await db.scalar(select(Session.id).where(Session.token_hash==token_hash(client.cookies.get(COOKIE_NAME))))
        code,head,epoch=await live_v2.current_scope(db,room,SimpleNamespace(user_id=user,session_id=sid))
    assert code is None
    token=cursor_codec().encode(room,user,LIVE_SCOPE,'room_live',epoch,created=head,updated=0)
    return live_v2.DeliveryConnection(Sink(),user,sid,head,token,epoch)


@pytest.mark.parametrize('include_idle',[False,True])
def test_active_private_delivery_uses_fresh_scope_without_redundant_batch_and_keeps_idle_audience(include_idle):
    async def run():
        async with match() as (clients,ids,base,room):
            a=await connection(room,clients[1],ids[1]);b=await connection(room,clients[2],ids[2])
            feed=live_v2.DeliveryFeed(room,UUID(ids[0]));feed.connections={a,b} if include_idle else {a}
            await post(clients[0],base+f'/game/players/{ids[1]}/private-messages',command(text='Only A'))
            observations=[];engine=session_factory().kw['bind'].sync_engine
            def before(conn,cursor,statement,params,context,many):observations.append((statement,dict(params)))
            event.listen(engine,'before_cursor_execute',before)
            try:await feed.poll_once()
            finally:event.remove(engine,'before_cursor_execute',before)
            assert len(observations)==(3 if include_idle else 2)
            batches=[p for _,p in observations if any(k.startswith('scope_sessions') for k in p)]
            current=[p for _,p in observations if 'scope_session' in p]
            assert len(batches)==int(include_idle) and len(current)==1
            if include_idle:assert {v for p in batches for k,v in p.items() if k.startswith('scope_sessions')}=={b.session_id}
            assert current[0]['scope_user']==a.user_id and current[0]['scope_session']==a.session_id
            assert len(a.websocket.frames)==1 and a.websocket.frames[0]['type']=='invalidation' and a.websocket.code is None
            assert not b.websocket.frames and b.websocket.code is None
    asyncio.run(run())


@pytest.mark.parametrize('pending',[False,True])
@pytest.mark.parametrize('revocation',['logout','expiry','kick','consent','missing-session','wrong-session-user'])
def test_idle_and_pending_scope_remain_fresh_after_pending_load(monkeypatch,pending,revocation):
    async def run():
        async with match() as (clients,ids,base,room):
            a=await connection(room,clients[1],ids[1]);other=await connection(room,clients[2],ids[2])
            feed=live_v2.DeliveryFeed(room,UUID(ids[0]));feed.connections={a}
            if pending:await post(clients[0],base+f'/game/players/{ids[1]}/private-messages',command(text='Must not reach revoked actor'))
            original=feed.load_pending
            async def revoke_after_pending(connections):
                rows=await original(connections)
                assert bool(rows[a.user_id]) is pending
                if revocation=='missing-session':a.session_id=uuid4()
                elif revocation=='wrong-session-user':a.session_id=other.session_id
                else:
                    async with session_factory()() as db:
                        if revocation=='logout':await db.execute(update(Session).where(Session.id==a.session_id).values(revoked_at=now_utc()))
                        elif revocation=='expiry':await db.execute(update(Session).where(Session.id==a.session_id).values(expires_at=now_utc()-timedelta(days=1)))
                        elif revocation=='kick':await db.execute(update(RoomMember).where(RoomMember.room_id==room,RoomMember.user_id==a.user_id).values(left_at=now_utc()))
                        else:await db.execute(update(RoomMember).where(RoomMember.room_id==room,RoomMember.user_id==a.user_id).values(consent_version='revoked-in-test'))
                        await db.commit()
                return rows
            monkeypatch.setattr(feed,'load_pending',revoke_after_pending)
            await feed.poll_once()
            assert a not in feed.connections and a.websocket.code==(4403 if revocation in ('kick','consent') else 4401)
            assert not a.websocket.frames  # No private rows, head, epoch or cursor are exposed on denial.
    asyncio.run(run())


def test_duplicate_user_sockets_keep_individual_fresh_scope_and_cursor_without_batch_scope():
    async def run():
        async with match() as (clients,ids,base,room):
            older=await connection(room,clients[1],ids[1])
            await post(clients[0],base+f'/game/players/{ids[1]}/private-messages',command(text='Older socket only'))
            newer=await connection(room,clients[1],ids[1]);assert newer.cursor>older.cursor
            feed=live_v2.DeliveryFeed(room,UUID(ids[0]));feed.connections={older,newer}
            observations=[];engine=session_factory().kw['bind'].sync_engine
            def before(conn,cursor,statement,params,context,many):observations.append(dict(params))
            event.listen(engine,'before_cursor_execute',before)
            try:await feed.poll_once()
            finally:event.remove(engine,'before_cursor_execute',before)
            assert len(observations)==3 and sum('scope_session' in p for p in observations)==2
            assert not any(any(k.startswith('scope_sessions') for k in p) for p in observations)
            assert len(older.websocket.frames)==1 and not newer.websocket.frames
            assert older.websocket.code is newer.websocket.code is None and older.cursor==newer.cursor
    asyncio.run(run())


def test_missing_scope_never_authorizes_an_idle_socket(monkeypatch):
    async def run():
        async with match() as (clients,ids,base,room):
            a=await connection(room,clients[1],ids[1]);feed=live_v2.DeliveryFeed(room,UUID(ids[0]));feed.connections={a}
            def forbidden():raise AssertionError('Idle missing scope must deny without another DB read')
            monkeypatch.setattr(live_v2,'session_factory',forbidden)
            await feed.send_pending(a,[],None)
            assert a.websocket.code==4401 and not a.websocket.frames and a not in feed.connections
    asyncio.run(run())
