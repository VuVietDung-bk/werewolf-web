"""Readonly badge requests share the bounded pool and cannot leak driver mode."""
import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
from sqlalchemy import event,text
from sqlalchemy.ext.asyncio import async_sessionmaker,create_async_engine

from app import chat_badges
from app.db.pool_config import PoolSettings
from app.db.session import database_url,session_factory
from app.main import app


def test_read_state_sessions_are_lazy_fresh_and_restore_the_same_physical_connection(monkeypatch):
    async def run():
        engine=create_async_engine(database_url(),**PoolSettings(1,0).engine_options())
        factory=async_sessionmaker(engine,expire_on_commit=False)
        monkeypatch.setattr(chat_badges,'session_factory',lambda:factory)
        checkouts=[]
        def checkout(*_):checkouts.append(True)
        event.listen(engine.sync_engine.pool,'checkout',checkout)
        driver=None
        try:
            async with asynccontextmanager(chat_badges.read_state_db)() as first:
                assert not first.in_transaction() and not checkouts
                first_pid=await first.scalar(text('SELECT pg_backend_pid()'))
                raw=await (await first.connection()).get_raw_connection()
                driver=raw.driver_connection
                assert driver.autocommit and driver.info.transaction_status.name=='IDLE'
                assert first.bind.sync_engine.pool is engine.sync_engine.pool
            assert not driver.autocommit and engine.sync_engine.pool.checkedout()==0
            async with factory() as normal:
                assert await normal.scalar(text('SELECT pg_backend_pid()'))==first_pid
                assert not driver.autocommit and driver.info.transaction_status.name=='INTRANS'
            async with asynccontextmanager(chat_badges.read_state_db)() as second:
                assert second is not first
                assert await second.scalar(text('SELECT pg_backend_pid()'))==first_pid
                assert driver.autocommit
            try:
                async with asynccontextmanager(chat_badges.read_state_db)() as denied:
                    assert await denied.scalar(text('SELECT pg_backend_pid()'))==first_pid
                    assert driver.autocommit
                    raise RuntimeError('controlled dependency error')
            except RuntimeError:pass
            else:raise AssertionError('Dependency exception swallowed')
            assert not driver.autocommit and driver.info.transaction_status.name=='IDLE'
            async with factory() as normal:
                assert await normal.scalar(text('SELECT pg_backend_pid()'))==first_pid
                assert not driver.autocommit
        finally:
            event.remove(engine.sync_engine.pool,'checkout',checkout)
            await engine.dispose()
    asyncio.run(run())


def test_unauthenticated_badge_requests_still_fail_before_any_pool_checkout():
    async def run():
        factory=session_factory();engine=factory.kw['bind'];checkouts=[]
        def checkout(*_):checkouts.append(True)
        event.listen(engine.sync_engine.pool,'checkout',checkout)
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                for room in (str(uuid4()),'not-a-uuid'):
                    response=await client.get(f'/api/v2/rooms/{room}/channels/read-state')
                    assert response.status_code==401
            assert not checkouts
        finally:
            event.remove(engine.sync_engine.pool,'checkout',checkout)
            await engine.dispose()
    asyncio.run(run())
