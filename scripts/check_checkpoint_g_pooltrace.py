"""Validate connection diagnostics with controlled creation/wait/cancellation.

Uses only a fresh disposable database in the checkpoint-G PostgreSQL test cluster.
The delays are fixture inputs, never part of the performance baseline workload.
"""
import argparse
import asyncio
from contextvars import ContextVar
import json
import os
from pathlib import Path
from urllib.parse import urlsplit,urlunsplit
from uuid import uuid4

import psycopg
from psycopg import sql
from sqlalchemy import event,text
from sqlalchemy.ext.asyncio import create_async_engine
from checkpoint_g_diagnostics import PoolTrace


async def exercise(url):
    async def creator():
        await asyncio.sleep(.08)
        return await psycopg.AsyncConnection.connect(url)
    engine=create_async_engine('postgresql+psycopg_async://',async_creator=creator,
        pool_size=1,max_overflow=0,pool_timeout=2,hide_parameters=True)
    trace=PoolTrace(engine.sync_engine,ContextVar('probe_request',default=None))
    @event.listens_for(engine.sync_engine,'before_cursor_execute')
    def before(connection,cursor,statement,parameters,context,many):context.probe_start=asyncio.get_running_loop().time()
    @event.listens_for(engine.sync_engine,'after_cursor_execute')
    def after(connection,cursor,statement,parameters,context,many):
        trace.add_sql(connection,(asyncio.get_running_loop().time()-context.probe_start)*1000)
    async def checkout():return await engine.connect()
    async def waiting():
        for _ in range(100):
            if trace.waiting==1:return
            await asyncio.sleep(.005)
        raise AssertionError('Controlled waiter never entered the pool queue')
    first=second=None;pending=None
    try:
        first=await engine.connect()
        assert trace.metrics['physical_connect'].count==1 and trace.metrics['blocked_queue_get'].count==0
        await first.execute(text('SELECT 1'))
        pending=asyncio.create_task(checkout());await waiting();await asyncio.sleep(.08)
        await first.close();first=None
        second=await asyncio.wait_for(pending,2)
        assert trace.metrics['physical_connect'].count==1,'Reused connection incorrectly counted as physical creation'
        await second.execute(text('SELECT 1'));await asyncio.sleep(.015)
        pending=asyncio.create_task(checkout());await waiting();pending.cancel()
        await asyncio.gather(pending,return_exceptions=True);pending=None
        assert trace.waiting==0 and len(trace.holds)==1
        await second.close();second=None
        report=trace.report();metrics=report['metrics']
        assert metrics['physical_connect']['n']==1 and metrics['physical_connect']['max_ms']>=80
        assert metrics['blocked_queue_get']['n']==2 and metrics['blocked_queue_get']['max_ms']>=70
        assert metrics['hold']['n']==2 and metrics['hold_non_sql']['max_ms']>=70
        assert metrics['hold_sql']['total']>0
        assert report['checked_out_at_snapshot']==report['waiting_at_snapshot']==0
        assert report['errors']=={'queue:CancelledError':1}
        return {'result':'pass','checks':['cold connection creation is separate from queue wait',
            'reused connection waits for the single occupied slot without creating a new connection',
            'checkout/checkin hold accounts for successful SQL and non-SQL remainder',
            'cancelled waiter balances pending count and does not leak a lease'],
            'controlled_delays_ms':{'physical_creation':80,'occupied_pool_hold':80},'pool_trace':report}
    finally:
        if pending and not pending.done():pending.cancel();await asyncio.gather(pending,return_exceptions=True)
        for connection in (first,second):
            if connection is not None:await connection.close()
        await engine.dispose()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,default=Path(__file__).resolve().parents[1]/'docs/checkpoint-g/sql-0-pool-selfcheck.json')
    args=parser.parse_args()
    if args.report.exists():parser.error('Report already exists; choose a new --report path')
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('127.0.0.1','localhost') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':
        raise SystemExit('Use disposable ma_soi_ux2 on localhost:55432 only')
    name='ma_soi_pool_probe_'+uuid4().hex[:12]
    admin_url=urlunsplit(parsed._replace(scheme='postgresql',path='/postgres'))
    url=urlunsplit(parsed._replace(scheme='postgresql',path='/'+name))
    with psycopg.connect(admin_url,autocommit=True) as admin:
        admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        try:result=asyncio.run(exercise(url))
        finally:admin.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    result['owned_database_dropped']=True
    output=args.report;output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'result':result['result'],'checks':len(result['checks']),'database_dropped':True}))


if __name__=='__main__':main()
