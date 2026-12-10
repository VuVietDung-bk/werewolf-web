"""Last-socket shutdown drains real reads without blocking reconnects."""
import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from sqlalchemy import event, text

from app import live, live_v2
from app.db.session import session_factory


@asynccontextmanager
async def pending_read(hub_type, delay):
    factory = session_factory()
    engine = factory.kw['bind']
    entered = asyncio.Event()
    errors, invalidations = [], []

    def before(conn, cursor, statement, parameters, context, many):
        if statement.startswith('SELECT pg_sleep('):
            entered.set()

    def failed(context):
        errors.append(type(context.original_exception).__name__)

    def invalidated(connection, record, exception):
        invalidations.append(type(exception).__name__)

    class ReadFeed(live.RoomFeed):
        async def poll_once(self):
            async with factory() as db:
                await db.execute(text('SELECT pg_sleep(:delay)'), {'delay': delay})
            return 0

    event.listen(engine.sync_engine, 'before_cursor_execute', before)
    event.listen(engine.sync_engine, 'handle_error', failed)
    event.listen(engine.sync_engine, 'invalidate', invalidated)
    hub, room_id, connection = hub_type(), uuid4(), object()
    feed = ReadFeed(room_id, uuid4())
    feed.connections.add(connection)
    hub.feeds[room_id] = feed
    feed.task = asyncio.create_task(feed.run())
    try:
        await asyncio.wait_for(entered.wait(), 2)
        yield hub, room_id, connection, feed, engine, errors, invalidations
    finally:
        if not feed.task.done():
            feed.task.cancel()
        await asyncio.gather(feed.task, return_exceptions=True)
        event.remove(engine.sync_engine, 'before_cursor_execute', before)
        event.remove(engine.sync_engine, 'handle_error', failed)
        event.remove(engine.sync_engine, 'invalidate', invalidated)
        await engine.dispose()


@pytest.mark.parametrize('hub_type', [live.LiveHub, live_v2.DeliveryHub])
def test_last_socket_drains_postgres_read_without_invalidating_pool(hub_type):
    async def run():
        async with pending_read(hub_type, .1) as (hub, rid, connection, feed, engine, errors, invalidations):
            await asyncio.wait_for(hub.remove(rid, connection), 2)
            assert feed.task.done() and not feed.task.cancelled()
            assert not errors and not invalidations
            assert not hub.feeds and hub.listener is None
            assert engine.sync_engine.pool.checkedout() == 0
            async with session_factory()() as db:
                assert await db.scalar(text('SELECT 1')) == 1
    asyncio.run(run())


def test_disconnect_drain_allows_reconnect_and_keeps_new_feed_and_listener(monkeypatch):
    monkeypatch.setenv('REDIS_URL', '')
    async def run():
        entered, release_old, release_new = asyncio.Event(), asyncio.Event(), asyncio.Event()

        class PausingFeed(live.RoomFeed):
            async def poll_once(self):
                entered.set()
                await release_old.wait()
                return 0

        async def new_feed_run(self):
            await release_new.wait()

        monkeypatch.setattr(live_v2.DeliveryFeed, 'run', new_feed_run)
        hub, rid, host = live_v2.DeliveryHub(), uuid4(), uuid4()
        old_connection, new_connection = object(), object()
        old = PausingFeed(rid, host)
        old.connections.add(old_connection)
        hub.feeds[rid] = old
        old.task = asyncio.create_task(old.run())
        old_listener = asyncio.create_task(asyncio.Event().wait())
        hub.listener = old_listener
        await entered.wait()
        removal = asyncio.create_task(hub.remove(rid, old_connection))
        new_listener = None
        try:
            await asyncio.sleep(0)
            assert not removal.done()
            await asyncio.wait_for(hub.add(rid, host, new_connection), .2)
            new = hub.feeds[rid]
            assert new is not old and new_connection in new.connections
            new_listener = asyncio.create_task(asyncio.Event().wait())
            hub.listener = new_listener
            release_old.set()
            await asyncio.wait_for(removal, 1)
            assert hub.feeds[rid] is new and hub.listener is new_listener
            assert old_listener.cancelled() and not old.task.cancelled()
            release_new.set()
            await asyncio.wait_for(hub.remove(rid, new_connection), 1)
            assert not hub.feeds and hub.listener is None
            assert new_listener.cancelled()
        finally:
            release_old.set()
            release_new.set()
            tasks = [old.task, old_listener, removal]
            tasks += [feed.task for feed in hub.feeds.values() if feed.task is not None]
            if new_listener is not None:
                tasks.append(new_listener)
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    asyncio.run(run())


def test_stuck_read_is_cancelled_after_bounded_disconnect_grace(monkeypatch):
    monkeypatch.setattr(live, 'FEED_DRAIN_TIMEOUT_SECONDS', .01)
    async def run():
        async with pending_read(live_v2.DeliveryHub, 30) as (hub, rid, connection, feed, engine, errors, _):
            await asyncio.wait_for(hub.remove(rid, connection), 2)
            assert feed.task.cancelled() and errors == ['CancelledError']
            assert not hub.feeds and engine.sync_engine.pool.checkedout() == 0
            async with session_factory()() as db:
                assert await db.scalar(text('SELECT 1')) == 1
    asyncio.run(run())


def test_cancelling_disconnect_cleans_up_feed_and_db_lease():
    async def run():
        async with pending_read(live_v2.DeliveryHub, 30) as (hub, rid, connection, feed, engine, errors, _):
            removal = asyncio.create_task(hub.remove(rid, connection))
            await asyncio.sleep(0)
            assert connection not in feed.connections
            removal.cancel()
            with pytest.raises(asyncio.CancelledError):
                await removal
            assert feed.task.cancelled() and errors == ['CancelledError']
            assert not hub.feeds and engine.sync_engine.pool.checkedout() == 0
    asyncio.run(run())
