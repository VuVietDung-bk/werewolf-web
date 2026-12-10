"""Distinguish real SQL faults/timeouts from cancellation in the owned profiler."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import tempfile
from urllib.parse import urlsplit,urlunsplit
from uuid import uuid4

import psycopg
from psycopg import sql
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError


async def exercise(direct):
    from checkpoint_g_diagnostics import profiled_app
    from app.db.session import session_factory
    profile=profiled_app();engine=session_factory().kw['bind'];task=None
    try:
        for statement,timeout,expected in [('SELECT 1/0',False,'22012'),('SELECT pg_sleep(10)',True,'57014')]:
            async with engine.connect() as db:
                if timeout:await db.execute(text("SET LOCAL statement_timeout='50ms'"))
                try:await db.execute(text(statement))
                except DBAPIError as error:assert error.orig.sqlstate==expected
                else:raise AssertionError('Expected actual SQL error')
                await db.rollback()
        async with engine.connect() as db:
            pid=await db.scalar(text('SELECT pg_backend_pid()'))
            task=asyncio.create_task(db.execute(text('SELECT pg_sleep(10)')))
            try:
                async with await psycopg.AsyncConnection.connect(direct,autocommit=True) as observer:
                    for _ in range(100):
                        row=await (await observer.execute('SELECT state,query FROM pg_stat_activity WHERE pid=%s',(pid,))).fetchone()
                        if row and row[0]=='active' and 'pg_sleep' in row[1]:break
                        await asyncio.sleep(.01)
                    else:raise AssertionError('Query never started')
                task.cancel()
                try:await task
                except asyncio.CancelledError:pass
                else:raise AssertionError('Cancellation was swallowed')
            finally:
                if not task.done():task.cancel()
                await asyncio.gather(task,return_exceptions=True)
                await db.rollback()
        assert engine.sync_engine.pool.checkedout()==0
    finally:await engine.dispose()
    profile.save()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report')
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('127.0.0.1','localhost') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':parser.error('Owned test cluster only')
    token=uuid4().hex[:12];name='ma_soi_load_g_'+token
    admin=urlunsplit(parsed._replace(scheme='postgresql',path='/postgres'));direct=urlunsplit(parsed._replace(scheme='postgresql',path='/'+name))
    logs=Path(tempfile.mkdtemp(prefix='ma-soi-g-load-'))
    os.environ.update(DATABASE_URL=urlunsplit(parsed._replace(path='/'+name)),APP_ENV='local',
        CHECKPOINT_G_LOAD_RUN_ID=token,CHECKPOINT_G_PROFILE_OUTPUT=str(logs/'api-profile.json'),
        DB_POOL_SIZE='1',DB_POOL_MAX_OVERFLOW='0',DB_POOL_TIMEOUT_SECONDS='1')
    with psycopg.connect(admin,autocommit=True) as db:
        db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        try:asyncio.run(exercise(direct))
        finally:db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    profile=json.loads((logs/('api-profile-'+str(os.getpid())+'.json')).read_text())
    assert profile['errors']=={'sql':3}
    details=profile['sql_error_context'];assert {r['sqlstate'] for r in details}=={'22012','57014',None}
    assert any(r['exception_type']=='CancelledError' and r['sqlstate'] is None for r in details)
    assert sum(r['count'] for r in details)==3
    result={'result':'pass','checks':['SQL division fault has SQLSTATE22012','statement timeout has SQLSTATE57014',
        'cancelling an executing query records CancelledError separately','lease returned and owned database dropped'],
        'errors':profile['errors'],'sql_error_context':details,'owned_database_dropped':True,
        'limits':['This verifies new error classification, not the cause of the unlabeled historical SQL error.']}
    with args.report.open('x') as sink:json.dump(result,sink,indent=2);sink.write('\n')
    print(json.dumps(result))


if __name__=='__main__':main()
