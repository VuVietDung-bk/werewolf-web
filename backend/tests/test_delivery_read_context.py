"""Standalone polling reads must restore shared-pool transaction semantics."""
import asyncio
from contextlib import asynccontextmanager
from uuid import UUID

import pytest
from sqlalchemy import event, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import live_v2
from app.auth import POSTGAME_POLICY_VERSION
from app.db.models import Room, RoomMember
from app.db.session import session_factory
from test_chat_timeline import command, match, post
from test_delivery_scope_partition import connection


@asynccontextmanager
async def one_connection_pool(monkeypatch):
    engine = create_async_engine(session_factory().kw['bind'].url,
                                 pool_size=1, max_overflow=0)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(live_v2, 'session_factory', lambda: factory)
    try:
        yield factory
    finally:
        await engine.dispose()


def test_poll_context_is_lazy_fresh_and_tracks_a_replaced_pool(monkeypatch):
    async def run():
        async with one_connection_pool(monkeypatch) as factory:
            first_engine = factory.kw['bind']
            replacement = create_async_engine(first_engine.url, pool_size=1, max_overflow=0)
            checkouts = []

            def checked_out(*_):
                checkouts.append(True)

            event.listen(first_engine.sync_engine.pool, 'checkout', checked_out)
            try:
                async with live_v2._delivery_read_session() as first:
                    assert not first.in_transaction() and not checkouts
                    assert first.bind.sync_engine.pool is first_engine.sync_engine.pool
                    await first.scalar(text('SELECT 1'))
                async with live_v2._delivery_read_session() as second:
                    assert second is not first and not second.in_transaction()
                    assert second.bind.sync_engine.pool is first_engine.sync_engine.pool
                factory.configure(bind=replacement)
                async with live_v2._delivery_read_session() as third:
                    assert not third.in_transaction()
                    assert third.bind.sync_engine.pool is replacement.sync_engine.pool
                    await third.scalar(text('SELECT 1'))
                    driver = (await (await third.connection()).get_raw_connection()).driver_connection
                    assert driver.autocommit
                assert not driver.autocommit and driver.info.transaction_status.name == 'IDLE'
                assert len(checkouts) == 1
            finally:
                factory.configure(bind=first_engine)
                event.remove(first_engine.sync_engine.pool, 'checkout', checked_out)
                await replacement.dispose()
    asyncio.run(run())


def test_poll_read_context_restores_same_connection_for_rollback_and_rr(monkeypatch):
    async def run():
        async with match() as (_clients, _ids, _base, room):
            async with one_connection_pool(monkeypatch) as factory:
                async with live_v2._delivery_read_session() as db:
                    conn = await db.connection()
                    driver = (await conn.get_raw_connection()).driver_connection
                    assert driver.autocommit is True
                    pid = await db.scalar(text('SELECT pg_backend_pid()'))
                async with factory() as db:
                    conn = await db.connection()
                    assert (await conn.get_raw_connection()).driver_connection.autocommit is False
                    assert await db.scalar(text('SELECT pg_backend_pid()')) == pid
                    old_name = await db.scalar(select(Room.name).where(Room.id == room))
                    await db.execute(update(Room).where(Room.id == room).values(name='Must roll back'))
                    await db.rollback()
                async with factory() as db:
                    await db.connection(execution_options={'isolation_level': 'REPEATABLE READ'})
                    assert await db.scalar(text('SHOW transaction_isolation')) == 'repeatable read'
                    assert await db.scalar(text('SELECT pg_backend_pid()')) == pid
                    assert await db.scalar(select(Room.name).where(Room.id == room)) == old_name
                async with factory() as db:
                    assert await db.scalar(text('SHOW transaction_isolation')) == 'read committed'
    asyncio.run(run())


def test_all_three_polling_reads_use_autocommit_and_keep_actor_boundaries(monkeypatch):
    async def run():
        async with match() as (clients, ids, base, room):
            active = await connection(room, clients[1], ids[1])
            idle = await connection(room, clients[2], ids[2])
            await post(clients[0], base + f'/game/players/{ids[1]}/private-messages',
                       command(text='Active actor only'))
            async with one_connection_pool(monkeypatch) as factory:
                engine = factory.kw['bind'].sync_engine
                observations = []

                def before(conn, _cursor, _statement, params, _context, _many):
                    observations.append((conn.connection.driver_connection.autocommit, dict(params)))

                event.listen(engine, 'before_cursor_execute', before)
                try:
                    feed = live_v2.DeliveryFeed(room, UUID(ids[0]))
                    feed.connections = {active, idle}
                    await feed.poll_once()
                finally:
                    event.remove(engine, 'before_cursor_execute', before)
                assert len(observations) == 3
                assert all(autocommit for autocommit, _ in observations)
                current = [p for _, p in observations if 'scope_session' in p]
                assert len(current) == 1 and current[0]['scope_user'] == active.user_id
                batches = [p for _, p in observations if any(k.startswith('scope_sessions') for k in p)]
                assert len(batches) == 1
                assert {v for p in batches for k, v in p.items() if k.startswith('scope_sessions')} == {idle.session_id}
                assert len(active.websocket.frames) == 1 and not idle.websocket.frames
    asyncio.run(run())


def test_duplicate_socket_rechecks_after_other_socket_sends_and_revokes(monkeypatch):
    async def run():
        async with match() as (clients, ids, base, room):
            early = await connection(room, clients[1], ids[1])
            late = await connection(room, clients[1], ids[1])
            await post(clients[0], base + f'/game/players/{ids[1]}/private-messages',
                       command(text='Must not reach revoked socket'))
            feed = live_v2.DeliveryFeed(room, UUID(ids[0]))
            feed.connections = {early, late}
            pending = await feed.load_pending([early, late])
            release = asyncio.Event()
            original_scope = live_v2.current_scope
            original_send = early.websocket.send_json

            async def ordered_scope(db, rid, actor):
                if actor is late:
                    await release.wait()
                return await original_scope(db, rid, actor)

            async def send_and_revoke(frame):
                await original_send(frame)
                async with session_factory()() as writer:
                    await writer.execute(update(RoomMember).where(RoomMember.room_id == room,
                        RoomMember.user_id == early.user_id).values(consent_version=POSTGAME_POLICY_VERSION + '-revoked'))
                    await writer.commit()
                release.set()

            monkeypatch.setattr(live_v2, 'current_scope', ordered_scope)
            monkeypatch.setattr(early.websocket, 'send_json', send_and_revoke)
            await asyncio.wait_for(asyncio.gather(
                feed.send_pending(early, pending[early.user_id], None),
                feed.send_pending(late, pending[late.user_id], None)), 3)
            assert len(early.websocket.frames) == 1
            assert late.websocket.code == 4403 and not late.websocket.frames
    asyncio.run(run())


@pytest.mark.parametrize('failure', ['sql-error', 'cancel'])
def test_failed_or_cancelled_poll_read_returns_usable_transactional_pool(monkeypatch, failure):
    async def run():
        observer_factory = session_factory()
        async with one_connection_pool(monkeypatch) as factory:
            if failure == 'sql-error':
                with pytest.raises(DBAPIError) as caught:
                    async with live_v2._delivery_read_session() as db:
                        await db.execute(text('SELECT 1/0'))
                assert caught.value.orig.sqlstate == '22012'
            else:
                backend_pid = asyncio.get_running_loop().create_future()

                async def sleeping():
                    async with live_v2._delivery_read_session() as db:
                        backend_pid.set_result(await db.scalar(text('SELECT pg_backend_pid()')))
                        await db.execute(text('SELECT pg_sleep(30)'))

                task = asyncio.create_task(sleeping())
                try:
                    pid = await asyncio.wait_for(backend_pid, 3)
                    async with observer_factory() as observer:
                        for _ in range(300):
                            await observer.execute(text('SELECT pg_stat_clear_snapshot()'))
                            waiting = await observer.scalar(text(
                                "SELECT wait_event FROM pg_stat_activity WHERE pid=:pid"), {'pid': pid})
                            if waiting == 'PgSleep':
                                break
                            await asyncio.sleep(.005)
                        assert waiting == 'PgSleep'
                    task.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await task
                finally:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
            async with factory() as db:
                conn = await db.connection()
                assert (await conn.get_raw_connection()).driver_connection.autocommit is False
                assert await db.scalar(text('SELECT 1')) == 1
                assert await db.scalar(text('SHOW transaction_isolation')) == 'read committed'
    asyncio.run(run())
