"""Real-loopback sharded runner ownership, isolation, queue and cancellation checks."""
import argparse
import asyncio
import json
from pathlib import Path
from uuid import UUID

import httpx

from checkpoint_g_runner import RunnerClients,RunnerProbe


async def exercise():
    checks=[];entered=asyncio.Event();release=asyncio.Event();handlers=set();seen=[]
    async def serve(reader,writer):
        task=asyncio.current_task();handlers.add(task)
        try:
            while True:
                try:header=await reader.readuntil(b'\r\n\r\n')
                except (asyncio.IncompleteReadError,ConnectionError):break
                path=header.split(b'\r\n',1)[0].split()[1].decode()
                cookie=next((line for line in header.decode().split('\r\n') if line.lower().startswith('cookie:')),None)
                seen.append((path,cookie))
                if path=='/hold':entered.set();await release.wait()
                writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nOK');await writer.drain()
        finally:
            writer.close();await writer.wait_closed();handlers.discard(task)
    server=await asyncio.start_server(serve,'127.0.0.1',0);port=server.sockets[0].getsockname()[1]
    base=f'http://127.0.0.1:{port}';tasks=[]
    try:
        for count in (1,4,20):
            owner=RunnerClients(base,pools=count)
            async with owner:
                pools=[c._transport._pool for c in owner.clients]
                assert sum(p._max_connections for p in pools)==200
                assert sum(p._max_keepalive_connections for p in pools)==100
                assert all(p._keepalive_expiry==4 for p in pools)
            assert all(c.is_closed for c in owner.clients)
        checks.append('one/four/twenty pools preserve aggregate max200 idle100 expiry4s and close every client')
        for count in (4,20):
            entered.clear();release.clear();seen.clear()
            owner=RunnerClients(base,pools=count,max_connections=count,max_keepalive_connections=count)
            async with RunnerProbe() as probe,owner:
                a,b=owner.for_actor(UUID(int=0)),owner.for_actor(UUID(int=1))
                assert a is owner.for_actor(UUID(int=count)) and a is not b
                assert len({id(owner.for_actor(UUID(int=n))) for n in range(count)})==count
                checks.append(f'{count} pools: actor routing stays stable without sending actor identifiers to the server')
                extension={'checkpoint_g_runner_probe':probe}
                first=asyncio.create_task(a.get('/hold',headers={'Cookie':'alpha'},extensions=extension));tasks.append(first)
                await asyncio.wait_for(entered.wait(),2)
                second=asyncio.create_task(a.get('/blocked',extensions=extension));tasks.append(second)
                async def waiter():
                    while probe.waiters!=1:await asyncio.sleep(.001)
                await asyncio.wait_for(waiter(),2)
                assert (await asyncio.wait_for(b.get('/other-pool',extensions=extension),2)).status_code==200
                checks.append(f'{count} pools: a saturated pool does not block a different actor pool')
                second.cancel();await asyncio.gather(second,return_exceptions=True)
                assert probe.waiters==0 and probe.errors['CancelledError']==1
                try:await a.get('/timeout',extensions=extension,timeout=httpx.Timeout(2,pool=.05))
                except httpx.PoolTimeout:pass
                else:raise AssertionError('Pool timeout swallowed')
                assert probe.waiters==0 and probe.errors['PoolTimeout']==1
                release.set();assert (await first).status_code==200
                assert (await owner.for_actor(UUID(int=count)).get('/same-pool-other-actor',headers={'Cookie':'beta'},extensions=extension)).status_code==200
                assert ('/hold','Cookie: alpha') in seen and ('/same-pool-other-actor','Cookie: beta') in seen
                assert not a.cookies and not b.cookies
                checks.append(f'{count} pools: cancellation/timeouts balance the existing probe, recover and do not retry')
                checks.append(f'{count} pools: request cookies stay explicit and isolated for actors sharing a keepalive pool')
            assert all(c.is_closed for c in owner.clients) and owner.stack is None
            owner=RunnerClients(base,pools=count);active=asyncio.Event()
            async def cancelled_owner():
                async with owner:active.set();await asyncio.Event().wait()
            pending=asyncio.create_task(cancelled_owner());tasks.append(pending)
            await asyncio.wait_for(active.wait(),2);pending.cancel();await asyncio.gather(pending,return_exceptions=True)
            assert owner.stack is None and all(c.is_closed for c in owner.clients)
            checks.append(f'cancelled owner closes all {count} clients before returning')
        for kwargs in ({'pools':True},{'pools':2},{'pools':20,'max_connections':19},
                       {'pools':20,'max_keepalive_connections':101},
                       {'pools':20,'max_connections':20,'max_keepalive_connections':40}):
            try:RunnerClients(base,**kwargs)
            except ValueError:pass
            else:raise AssertionError('Invalid aggregate HTTP budget accepted')
        checks.append('unsupported pool count, bool, nondivisible or overcommitted budgets rejected')
        return {'result':'pass','checks':checks,'limits':['Controlled local transport tests, not an application capacity or latency benchmark.']}
    finally:
        release.set()
        for task in tasks:
            if not task.done():task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        server.close();await server.wait_closed()
        if handlers:await asyncio.wait_for(asyncio.gather(*handlers),2)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report')
    result=asyncio.run(exercise())
    with args.report.open('x') as sink:json.dump(result,sink,indent=2);sink.write('\n')
    print(json.dumps({'result':result['result'],'checks':len(result['checks'])}))


if __name__=='__main__':main()
