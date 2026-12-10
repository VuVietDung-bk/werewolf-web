"""Reject unbounded operator pools and enforce real timeout/cancellation/reconnect behavior."""
import asyncio
import os

import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, TimeoutError as PoolTimeout

from app.db.pool_config import PoolSettings, connection_budget
from app.db import session as sessions


@pytest.mark.parametrize('key,value',[
    ('DB_POOL_SIZE','0'),('DB_POOL_SIZE','-1'),('DB_POOL_SIZE','51'),('DB_POOL_SIZE','1.5'),
    ('DB_POOL_MAX_OVERFLOW','-1'),('DB_POOL_MAX_OVERFLOW','51'),
    ('DB_POOL_TIMEOUT_SECONDS','nan'),('DB_POOL_TIMEOUT_SECONDS','inf'),
    ('DB_POOL_TIMEOUT_SECONDS','0'),('DB_POOL_TIMEOUT_SECONDS','121'),
])
def test_invalid_operator_settings_cannot_create_an_unbounded_pool(key,value):
    with pytest.raises(ValueError,match=key):PoolSettings.from_env({key:value})


@pytest.mark.parametrize('extra_limit',[
    {'role_connection_limit':15}, {'database_connection_limit':15},
    {'max_connections':22}, {'reserved_connections':80},
])
def test_budget_counts_configured_ceiling_and_reserved_slots(extra_limit):
    limits={'max_connections':100,'superuser_reserved_connections':3,'reserved_connections':0,
            'role_connection_limit':-1,'database_connection_limit':-1,**extra_limit}
    report=connection_budget(limits,[{'name':'api','processes':1,'pool_size':10,'max_overflow':10}],headroom=1)
    assert report['result']=='fail' and report['required_total']==21


def test_configured_pool_timeout_cancel_and_pre_ping_reconnect(monkeypatch):
    monkeypatch.setattr(sessions,'_session_factory',None)
    for key,value in PoolSettings(1,0,1).environment().items():monkeypatch.setenv(key,value)
    async def run():
        factory=sessions.session_factory();engine=factory.kw['bind'];pool=engine.sync_engine.pool
        async def acquire():return await engine.connect()
        try:
            async with engine.connect() as held:
                original_pid=await held.scalar(text('SELECT pg_backend_pid()'))
                with pytest.raises(PoolTimeout):await engine.connect()
                assert pool.checkedout()==1
                waiter=asyncio.create_task(acquire());await asyncio.sleep(.03)
                waiter.cancel();await asyncio.gather(waiter,return_exceptions=True)
                assert pool.checkedout()==1
            assert pool.checkedout()==0
            # Kill only this fixture's idle connection. pre_ping must replace it.
            url=os.environ['DATABASE_URL'].replace('postgresql+psycopg://','postgresql://',1)
            async with await psycopg.AsyncConnection.connect(url,autocommit=True) as admin:
                assert (await (await admin.execute('SELECT pg_terminate_backend(%s)',(original_pid,))).fetchone())[0]
            async with engine.connect() as fresh:
                assert await fresh.scalar(text('SELECT pg_backend_pid()'))!=original_pid
                assert await fresh.scalar(text('SELECT 1'))==1
            assert pool.checkedout()==0 and pool.size()==1
        finally:await engine.dispose()
    asyncio.run(run())


@pytest.mark.parametrize('failure', ['cancel-running-query', 'statement-timeout', 'sql-error'])
def test_running_query_failure_returns_lease_and_next_transaction_is_healthy(monkeypatch, failure):
    """Real PostgreSQL cancellation/errors, separate from waiting for a pool slot."""
    monkeypatch.setattr(sessions, '_session_factory', None)
    for key,value in PoolSettings(1,0,1).environment().items():monkeypatch.setenv(key,value)
    async def run():
        factory=sessions.session_factory();engine=factory.kw['bind'];pool=engine.sync_engine.pool
        url=os.environ['DATABASE_URL'].replace('postgresql+psycopg://','postgresql://',1)
        pid=None
        try:
            async with factory() as db:
                pid=await db.scalar(text('SELECT pg_backend_pid()'))
                if failure=='cancel-running-query':
                    task=asyncio.create_task(db.execute(text('SELECT pg_sleep(10)')))
                    try:
                        async with await psycopg.AsyncConnection.connect(url,autocommit=True) as observer:
                            async def running():
                                for _ in range(100):
                                    row=await (await observer.execute("SELECT state,query FROM pg_stat_activity WHERE pid=%s",(pid,))).fetchone()
                                    if row and row[0]=='active' and 'pg_sleep' in row[1]:return
                                    await asyncio.sleep(.01)
                                raise AssertionError('Cancellation must reach an executing PostgreSQL query')
                            await asyncio.wait_for(running(),2)
                        task.cancel()
                        with pytest.raises(asyncio.CancelledError):await task
                    finally:
                        if not task.done():task.cancel()
                        await asyncio.gather(task,return_exceptions=True)
                else:
                    statement='SELECT 1 / 0'
                    if failure=='statement-timeout':
                        await db.execute(text("SET LOCAL statement_timeout='100ms'"))
                        statement='SELECT pg_sleep(10)'
                    with pytest.raises(DBAPIError) as error:await db.execute(text(statement))
                    assert error.value.orig.sqlstate==('57014' if failure=='statement-timeout' else '22012')
                await db.rollback()
            assert pool.checkedout()==0
            async with factory() as healthy:
                assert await healthy.scalar(text('SELECT 1'))==1
                await healthy.commit()
            assert pool.checkedout()==0
            async with await psycopg.AsyncConnection.connect(url,autocommit=True) as observer:
                row=await (await observer.execute("SELECT state FROM pg_stat_activity WHERE pid=%s",(pid,))).fetchone()
                assert row is None or row[0]=='idle',row
        finally:await engine.dispose()
    asyncio.run(run())
