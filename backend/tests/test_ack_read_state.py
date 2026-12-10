"""Optional ACK replies must preserve exact prefixes and fresh actor authority."""
import asyncio
from datetime import timedelta
from uuid import UUID

from fastapi import HTTPException, Request
import pytest
from sqlalchemy import delete, event, select, text, update

from app import auth, chat_reads
from app.chat_access import load_authenticated_chat_access
from app.db.models import ChannelRead, ChatMessage, Room, RoomDelivery, RoomMember, Session
from app.db.session import session_factory
from app.main import app
from test_chat_timeline import command, match, ORIGIN, post
from test_channels import addressed, catalog, find, v2


async def send(host, base, ref, value):
    response = await addressed(host, base, ref, command(text=value))
    assert response.status_code == 200
    return response.json()['id']


def test_optional_reply_keeps_exact_prefix_actor_private_badges_and_three_statements():
    async def run():
        async with match() as (clients, ids, base, rid):
            host, a, b, *_ = clients
            common = find(await catalog(a, base), 'common')
            first = await send(host, base, common, 'First visible prefix')
            second = await send(host, base, common, 'Later unread arrival')
            await post(host, base + f'/game/players/{ids[2]}/private-messages', command(text='Only B'))
            other_dm = find(await catalog(b, base), 'moderator_dm')['id']
            async with session_factory()() as db:
                version = await db.scalar(select(Room.version).where(Room.id == rid))
            queries = []

            def capture(_c, _cu, sql, _p, _ctx, _many):
                queries.append(sql)

            engine = session_factory().kw['bind'].sync_engine
            event.listen(engine, 'before_cursor_execute', capture)
            try:
                response = await a.post(v2(base) + '/' + common['id'] + '/read',
                    params={'include_read_state': 'true'}, json={'visible_item_id': 'chat:' + first},
                    headers={'Origin': ORIGIN})
            finally:
                event.remove(engine, 'before_cursor_execute', capture)
            assert response.status_code == 200 and len(queries) == 3
            assert set(response.json()) == {'unread_channel_ids'}
            assert common['id'] in response.json()['unread_channel_ids']
            assert other_dm not in response.json()['unread_channel_ids']
            assert response.headers['cache-control'] == 'no-store'
            assert response.json() == (await a.get(v2(base) + '/read-state')).json()
            async with session_factory()() as db:
                marker = await db.get(ChannelRead, (rid, UUID(ids[1]), UUID(common['id'])))
                positions = dict((await db.execute(select(ChatMessage.id, RoomDelivery.position)
                    .join(RoomDelivery, RoomDelivery.source_event_id == ChatMessage.event_id)
                    .where(RoomDelivery.room_id == rid, RoomDelivery.user_id == UUID(ids[1]),
                        ChatMessage.id.in_([UUID(first), UUID(second)])))).all())
                assert marker.position == positions[UUID(first)] < positions[UUID(second)]
                assert await db.get(ChannelRead, (rid, UUID(ids[2]), UUID(common['id']))) is None
                assert await db.scalar(select(Room.version).where(Room.id == rid)) == version
            response = await a.post(v2(base) + '/' + common['id'] + '/read',
                params={'include_read_state': 'true'}, json={'visible_item_id': 'chat:' + second}, headers={'Origin': ORIGIN})
            assert response.status_code == 200 and common['id'] not in response.json()['unread_channel_ids']
    asyncio.run(run())


def test_default204_and_direct_service_without_transport_request_still_work():
    async def run():
        async with match() as (clients, _ids, base, rid):
            host, a, *_ = clients
            common = find(await catalog(a, base), 'common')
            source = await send(host, base, common, 'Default compatibility')
            body = chat_reads.ReadInput(visible_item_id='chat:' + source)
            response = await a.post(v2(base) + '/' + common['id'] + '/read',
                params={'include_read_state': 'false'}, json=body.model_dump(mode='json'), headers={'Origin': ORIGIN})
            assert response.status_code == 204 and response.content == b''
            async with session_factory()() as db:
                scope = await load_authenticated_chat_access(db, rid, a.cookies.get(auth.COOKIE_NAME),
                                                             channel_id=UUID(common['id']))
                response = await chat_reads.acknowledge_read(rid, UUID(common['id']), body, scope=scope, db=db)
                assert response.status_code == 204 and response.body == b''
    asyncio.run(run())


@pytest.mark.parametrize('early', ['finished', 'no-delivery'])
def test_optional_mode_keeps_early204_fallback_without_creating_a_checkpoint(early):
    async def run():
        async with match() as (clients, ids, base, rid):
            host, a, *_ = clients
            common = find(await catalog(a, base), 'common')
            source = await send(host, base, common, 'Early successful fallback')
            async with session_factory()() as db:
                if early == 'finished':
                    await db.execute(update(Room).where(Room.id == rid).values(status='finished'))
                else:
                    eid = await db.scalar(select(ChatMessage.event_id).where(ChatMessage.id == UUID(source)))
                    await db.execute(delete(RoomDelivery).where(RoomDelivery.room_id == rid,
                        RoomDelivery.user_id == UUID(ids[1]), RoomDelivery.source_event_id == eid))
                await db.commit()
            response = await a.post(v2(base) + '/' + common['id'] + '/read', params={'include_read_state': 'true'},
                json={'visible_item_id': 'chat:' + source}, headers={'Origin': ORIGIN})
            assert response.status_code == 204 and not response.content
            assert (await a.get(v2(base) + '/read-state')).status_code == 200
            async with session_factory()() as db:
                assert await db.get(ChannelRead, (rid, UUID(ids[1]), UUID(common['id']))) is None
    asyncio.run(run())


@pytest.mark.parametrize('revocation', ['left', 'consent', 'logout', 'expiry'])
def test_optional_atomic_reply_rechecks_after_real_upsert_wait_and_rolls_back(revocation):
    async def run():
        async with match() as (clients, ids, base, rid):
            host, a, *_ = clients
            common = find(await catalog(a, base), 'common')
            cid, uid = UUID(common['id']), UUID(ids[1])
            source = await send(host, base, common, 'Awaited atomic acknowledgement')
            factory = session_factory()
            async with factory() as db:
                db.add(ChannelRead(room_id=rid, user_id=uid, channel_id=cid, position=0))
                await db.commit()
            entered = asyncio.Event()

            def insertion(_c, _cu, sql, _p, _ctx, _many):
                if sql.lstrip().upper().startswith('INSERT INTO CHANNEL_READS'):
                    entered.set()

            engine = factory.kw['bind'].sync_engine
            event.listen(engine, 'before_cursor_execute', insertion)
            task = None
            try:
                async with factory() as locker:
                    await locker.execute(select(ChannelRead).where(ChannelRead.room_id == rid,
                        ChannelRead.user_id == uid, ChannelRead.channel_id == cid).with_for_update())
                    task = asyncio.create_task(a.post(v2(base) + '/' + common['id'] + '/read',
                        params={'include_read_state': 'true'}, json={'visible_item_id': 'chat:' + source}, headers={'Origin': ORIGIN}))
                    await asyncio.wait_for(entered.wait(), 3)
                    async with factory() as writer:
                        blocked = 0
                        for _ in range(300):
                            await writer.execute(text('SELECT pg_stat_clear_snapshot()'))
                            blocked = await writer.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock' AND query ILIKE 'INSERT INTO channel_reads%'"))
                            if blocked:
                                break
                            await asyncio.sleep(.005)
                        assert blocked, 'ACK never reached the actual database row lock'
                        if revocation in ('left', 'consent'):
                            values = {'left_at': auth.now_utc()} if revocation == 'left' else {'consent_version': 'revoked'}
                            await writer.execute(update(RoomMember).where(RoomMember.room_id == rid,
                                RoomMember.user_id == uid).values(**values))
                        else:
                            values = {'revoked_at': auth.now_utc()} if revocation == 'logout' else {'expires_at': auth.now_utc()-timedelta(days=1)}
                            await writer.execute(update(Session).where(Session.token_hash == auth.token_hash(
                                a.cookies.get(auth.COOKIE_NAME))).values(**values))
                        await writer.commit()
                    await locker.commit()
                response = await asyncio.wait_for(task, 5)
                assert response.status_code == (403 if revocation in ('left', 'consent') else 401)
                assert set(response.json()) == {'detail'}
                async with factory() as db:
                    assert (await db.get(ChannelRead, (rid, uid, cid))).position == 0
            finally:
                event.remove(engine, 'before_cursor_execute', insertion)
                if task and not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
    asyncio.run(run())


def test_optional_service_reply_cannot_use_a_different_cookie_actor():
    async def run():
        async with match() as (clients, ids, base, rid):
            host, a, b, *_ = clients
            common = find(await catalog(a, base), 'common')
            source = await send(host, base, common, 'Actor identity cannot change mid-ACK')
            cid = UUID(common['id'])
            request = Request({'type': 'http', 'headers': [(b'cookie',
                f'{auth.COOKIE_NAME}={b.cookies.get(auth.COOKIE_NAME)}'.encode())]})
            async with session_factory()() as db:
                scope = await load_authenticated_chat_access(db, rid, a.cookies.get(auth.COOKIE_NAME), channel_id=cid)
                with pytest.raises(HTTPException) as error:
                    await chat_reads.acknowledge_read(rid, cid, chat_reads.ReadInput(visible_item_id='chat:' + source),
                        scope=scope, db=db, request=request, include_read_state=True)
                assert error.value.status_code == 401
            async with session_factory()() as db:
                assert await db.get(ChannelRead, (rid, UUID(ids[1]), cid)) is None
    asyncio.run(run())


def test_openapi_keeps_default204_and_documents_only_the_optional_badge_reply():
    schema = app.openapi()
    operation = schema['paths']['/api/v2/rooms/{room_id}/channels/{channel_id}/read']['post']
    assert '204' in operation['responses'] and '200' in operation['responses']
    option = next(p for p in operation['parameters'] if p['name'] == 'include_read_state')
    assert option['in'] == 'query' and option['schema']['default'] is False
    assert set(schema['components']['schemas']['ChannelReadState']['properties']) == {'unread_channel_ids'}
