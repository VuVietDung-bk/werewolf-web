"""Self-check HTTP client queue instrumentation on an owned loopback server."""
import argparse
import asyncio
import json
from pathlib import Path
import time
from types import SimpleNamespace
from uuid import uuid4

import httpx
from httpcore._async.connection_pool import AsyncPoolRequest
from checkpoint_g_runner import RunnerProbe


async def exercise_transport_failure():
    """A real premature-close must fail once and preserve safe request context."""
    from load_checkpoint_g import Workload,Actor
    calls=0;handlers=set()
    async def close_before_response(reader,writer):
        nonlocal calls
        task=asyncio.current_task();handlers.add(task)
        try:await reader.readuntil(b'\r\n\r\n');calls+=1
        finally:writer.close();await writer.wait_closed();handlers.discard(task)
    server=await asyncio.start_server(close_before_response,'127.0.0.1',0)
    port=server.sockets[0].getsockname()[1]
    run=Workload(SimpleNamespace(page_size=30,rooms=2,players=6,ui_workload=True))
    run.phase='privacy';room_id=uuid4();secret='not-for-any-report'
    try:
        async with RunnerProbe() as probe,httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}',trust_env=False) as client:
            run.client=client;run.runner_probe=probe
            try:await run.call('GET',Actor(uuid4(),secret),f'/api/v2/rooms/{room_id}/sync',params={'cursor':secret},category='read')
            except httpx.RemoteProtocolError:pass
            else:raise AssertionError('Premature-close error was swallowed')
        assert calls==1 and run.http_inflight==0 and run.http_transport_exceptions=={'RemoteProtocolError':1}
        failure,=run.http_transport_failures
        assert failure['phase']=='privacy' and failure['route']=='/api/v2/rooms/:id/sync'
        assert failure['reason']=='server_disconnected_without_response'
        assert secret not in json.dumps(failure) and str(room_id) not in json.dumps(failure)
        return {'calls':calls,'http_inflight_after':run.http_inflight,'failure':failure,'error_propagated_without_retry':True}
    finally:
        server.close();await server.wait_closed()
        if handlers:await asyncio.gather(*handlers,return_exceptions=True)


async def exercise():
    entered,release=asyncio.Event(),asyncio.Event();calls=0;handlers=set()
    async def serve(reader,writer):
        nonlocal calls
        task=asyncio.current_task();handlers.add(task)
        try:
            await reader.readuntil(b'\r\n\r\n');calls+=1
            if calls==1:entered.set();await release.wait()
            writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nOK');await writer.drain()
        finally:
            writer.close();await writer.wait_closed();handlers.discard(task)
    original=AsyncPoolRequest.wait_for_connection
    server=await asyncio.start_server(serve,'127.0.0.1',0);port=server.sockets[0].getsockname()[1]
    tasks=[]
    try:
        async with RunnerProbe() as probe, httpx.AsyncClient(trust_env=False,
                limits=httpx.Limits(max_connections=1,max_keepalive_connections=1)) as client:
            async def request(pool_timeout=1):
                return await client.get(f'http://127.0.0.1:{port}/',extensions={'checkpoint_g_runner_probe':probe},
                    timeout=httpx.Timeout(2,pool=pool_timeout))
            first=asyncio.create_task(request());tasks.append(first);await asyncio.wait_for(entered.wait(),2)
            second=asyncio.create_task(request());tasks.append(second)
            deadline=time.monotonic()+2
            while probe.waiters!=1:
                assert time.monotonic()<deadline;await asyncio.sleep(.005)
            second.cancel();await asyncio.gather(second,return_exceptions=True)
            assert probe.waiters==0 and probe.errors['CancelledError']==1
            try:await request(.05)
            except httpx.PoolTimeout:pass
            else:raise AssertionError('Client pool timeout was not surfaced')
            assert probe.waiters==0 and probe.errors['PoolTimeout']==1
            release.set();assert (await first).status_code==200
            assert (await request()).status_code==200
            report=probe.report();assert report['client_pool_wait_blocked']['n']==2
            assert report['current_client_pool_waiters']==0
        assert AsyncPoolRequest.wait_for_connection is original
        from load_checkpoint_g import gather_owned
        started,joined=asyncio.Event(),asyncio.Event()
        async def waiting_sibling():
            try:started.set();await asyncio.Event().wait()
            finally:joined.set()
        async def fail():
            await started.wait();raise RuntimeError('controlled sibling failure')
        try:await gather_owned(waiting_sibling(),fail())
        except RuntimeError:pass
        else:raise AssertionError('Child failure was swallowed')
        assert joined.is_set()
        failure=await exercise_transport_failure()
        return {'result':'pass','checks':['occupied client slot is counted separately from server latency',
            'cancelled and timed-out client waiters balance and preserve errors',
            'requests recover and the private hook is restored',
            'a failed workload child cancels and joins its sibling before transport teardown',
            'real premature HTTP close propagates once and preserves phase/route without cookie or cursor'], 'runner_diagnostics':report,
            'controlled_transport_failure':failure,
            'owned_server_closed':True,'limits':['Controlled one-slot loopback self-check, not a performance baseline.']}
    finally:
        release.set()
        for task in tasks:
            if not task.done():task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        server.close();await server.wait_closed()
        if handlers:await asyncio.gather(*handlers,return_exceptions=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report')
    result=asyncio.run(exercise());args.report.parent.mkdir(parents=True,exist_ok=True)
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'result':result['result'],'checks':len(result['checks'])}))


if __name__=='__main__':main()
