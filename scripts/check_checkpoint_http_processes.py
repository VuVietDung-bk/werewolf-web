"""Real-loopback ownership, fidelity and failure tests for HTTP-only processes."""
import argparse
import copy
import asyncio
from contextlib import asynccontextmanager
import gzip
import hashlib
import json
import os
from pathlib import Path
from uuid import UUID

import httpx

from checkpoint_g_runner import RunnerClients, RunnerProbe
from checkpoint_g_http_transport import ProcessHTTPClients, FRAME_LIMIT, encode_packet


@asynccontextmanager
async def server():
    entered=asyncio.Event();release=asyncio.Event();handlers=set();seen=[]
    async def serve(reader,writer):
        task=asyncio.current_task();handlers.add(task)
        try:
            while True:
                try:raw=await reader.readuntil(b'\r\n\r\n')
                except (asyncio.IncompleteReadError,ConnectionError):break
                lines=raw.decode('latin1').split('\r\n');method,path,_=lines[0].split(' ')
                headers={k.lower():v.strip() for k,v in (line.split(':',1) for line in lines[1:] if ':' in line)}
                body=await reader.readexactly(int(headers.get('content-length','0')))
                seen.append({'method':method,'path':path,'cookie':headers.get('cookie'),'origin':headers.get('origin'),'body':body})
                if path.startswith('/hold'):entered.set();await release.wait()
                if path.startswith('/drop'):return
                payload=json.dumps({'method':method,'path':path,'cookie':headers.get('cookie'),
                    'origin':headers.get('origin'),'body':body.decode()},ensure_ascii=False).encode()
                extra=b'';status=b'200 OK'
                if path.startswith('/gzip'):
                    payload=gzip.compress(payload);extra+=b'Content-Encoding: gzip\r\n'
                if path.startswith('/cookie'):extra+=b'Set-Cookie: fixture_jar=not-an-actor; Path=/\r\n'
                if path.startswith('/empty'):payload=b'';status=b'204 No Content'
                writer.write(b'HTTP/1.1 '+status+b'\r\nContent-Type: application/json\r\nX-checkpoint-worker-pid: 12345\r\n'
                    +extra+b'Content-Length: '+str(len(payload)).encode()+b'\r\n\r\n'+payload)
                await writer.drain()
        except (ConnectionError,asyncio.IncompleteReadError):pass
        finally:
            writer.close()
            try:await writer.wait_closed()
            except ConnectionError:pass
            handlers.discard(task)
    listener=await asyncio.start_server(serve,'127.0.0.1',0)
    port=listener.sockets[0].getsockname()[1]
    try:yield f'http://127.0.0.1:{port}',entered,release,seen
    finally:
        release.set();listener.close();await listener.wait_closed()
        if handlers:await asyncio.wait_for(asyncio.gather(*list(handlers)),3)


async def exercise():
    checks=[];details={}
    def passed(message):
        checks.append(message);print('HTTP process selfcheck passed:',message,flush=True)
    # Actual global allocation is witnessed by the HTTPX objects in8children.
    async with server() as (base,entered,release,seen),RunnerProbe() as probe:
        resources={};owner=RunnerClients(base,pools=20,transport_processes=8,probe=probe,resource_processes=resources)
        async with owner:
            for n in range(40):assert owner.for_actor(UUID(int=n)) is owner.clients[n%20]
            assert len(resources)==8 and len({w.process.pid for w in owner.bridge.workers})==8
            allocation=[p for w in owner.bridge.workers for p in w.ready.result()['pools']]
            assert sorted(p['index'] for p in allocation)==list(range(20))
            assert sum(p['max_connections'] for p in allocation)==200
            assert sum(p['max_keepalive_connections'] for p in allocation)==100
            assert all(p['keepalive_expiry']==4 for p in allocation)
            assert all(not w.ready.result()['database_env_present'] for w in owner.bridge.workers)
            await owner.checkpoint();details['allocation']=probe.report()['http_transport_children']
            bad=copy.deepcopy(owner.raw_transport_profiles)
            bad[0]['metrics']['client_pool_wait_all']['n']+=1
            try:owner.bridge._set_profiles(bad)
            except ValueError:pass
            else:raise AssertionError('Incomplete retained samples accepted')
            worker=owner.bridge.workers[0]
            reply=await owner.bridge._rpc(0,{'op':'snapshot'},control=True)
            for mutation in ({'file':'../outside.json'},{'sha256':'0'*64}):
                try:owner.bridge._read_profile(worker,{**reply,**mutation})
                except ValueError:pass
                else:raise AssertionError('Invalid snapshot reference accepted')
            passed('incomplete child samples, profile path escape and digest corruption rejected before merge/read')

        assert owner.bridge.cleanup['all_children_graceful'] and owner.bridge.cleanup['temporary_directory_removed']
        assert all(c.is_closed for c in owner.clients)
        passed('8actualPIDs/20actor-stable globalshards preserve max200 idle100 expiry4 with no DBenv and complete exit0 cleanup')

    # Compare bytes/query/header/body through actual HTTPX, including already
    # decoded gzip and empty204. Never retain dummy cookies/URLs in the report.
    async with server() as (base,entered,release,seen),RunnerProbe() as probe:
        owner=RunnerClients(base,pools=4,transport_processes=2,probe=probe)
        async with owner,httpx.AsyncClient(base_url=base,trust_env=False) as native:
            for path in ('/echo','/gzip','/empty'):
                options={'params':[('repeat','a'),('repeat','b'),('unicode','tiếng Việt 🌙')],
                    'headers':{'Cookie':'fixture-alpha','Origin':'http://localhost:5173'},
                    'json':{'text':'Ma sói 👨‍👩‍👧‍👦','count':3}}
                original=await native.request('POST',path,**options)
                actual=await owner.for_actor(UUID(int=0)).request('POST',path,
                    extensions={'checkpoint_g_runner_probe':probe},**options)
                assert (actual.status_code,actual.content,actual.headers.raw)==(original.status_code,original.content,original.headers.raw)
                if actual.content:assert actual.json()==original.json()
            a=owner.for_actor(UUID(int=0));same=owner.for_actor(UUID(int=4));other=owner.for_actor(UUID(int=1))
            assert a is same and a is not other
            await a.get('/cookie',headers={'Cookie':'fixture-alpha'})
            assert (await same.get('/echo',headers={'Cookie':'fixture-beta'})).json()['cookie']=='fixture-beta'
            assert (await other.get('/echo',headers={'Cookie':'fixture-gamma'})).json()['cookie']=='fixture-gamma'
            before=len(seen)
            try:await a.get('/drop',extensions={'checkpoint_g_runner_probe':probe})
            except httpx.RemoteProtocolError as error:assert str(error)=='Server disconnected without sending a response.'
            else:raise AssertionError('Premature close swallowed')
            assert len(seen)==before+1
            await owner.checkpoint()
            assert sum(p['requests_started'] for p in owner.raw_transport_profiles)==7
        assert owner.bridge.cleanup['all_children_graceful']
        passed('real native-versus-process Unicode/query/body/rawheader/gzip/204 parity; explicit cookies isolated across actors/pools; premature close raised once without retry')

    async with server() as (base,entered,release,seen),RunnerProbe() as probe:
        owner=RunnerClients(base,pools=4,max_connections=4,max_keepalive_connections=4,transport_processes=2,probe=probe)
        tasks=[]
        try:
            async with owner:
                a,b=owner.for_actor(UUID(int=0)),owner.for_actor(UUID(int=1))
                ext={'checkpoint_g_runner_probe':probe}
                first=asyncio.create_task(a.get('/hold',extensions=ext));tasks.append(first)
                await asyncio.wait_for(entered.wait(),3)
                blocked=asyncio.create_task(a.get('/blocked',extensions=ext));tasks.append(blocked)
                for _ in range(30):
                    await owner.checkpoint()
                    if probe.report()['current_client_pool_waiters']==1:break
                    await asyncio.sleep(.01)
                else:raise AssertionError('Child blocked waiter not witnessed')
                assert (await asyncio.wait_for(b.get('/other',extensions=ext),3)).status_code==200
                blocked.cancel();await asyncio.gather(blocked,return_exceptions=True)
                try:await a.get('/timeout',extensions=ext,timeout=httpx.Timeout(2,pool=.05))
                except httpx.PoolTimeout:pass
                else:raise AssertionError('Child pool timeout swallowed')
                release.set();assert (await first).status_code==200
                assert (await a.get('/recovered',extensions=ext)).status_code==200
                await owner.checkpoint();report=probe.report()
                assert report['current_client_pool_waiters']==0
                assert report['pool_wait_errors']=={'CancelledError':1,'PoolTimeout':1}
                assert report['client_pool_wait_blocked']['n']==2
                assert len([r for r in seen if r['path']=='/timeout'])==0
                details['controlled_queue']={key:report[key] for key in ('client_pool_wait_blocked','pool_wait_errors','current_client_pool_waiters')}
        finally:
            release.set()
            for task in tasks:
                if not task.done():task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
        assert owner.bridge.cleanup['all_children_graceful']
        passed('saturated child pool leaves another actor pool usable; cancellation and PoolTimeout balance real waiters, preserve errors and recover without retries')

    async with server() as (base,entered,release,seen),RunnerProbe() as probe:
        owner=RunnerClients(base,pools=4,transport_processes=2,probe=probe)
        async with owner:
            bridge=owner.bridge;worker=bridge.workers[0]
            await worker.lock.acquire()
            call=asyncio.create_task(owner.for_actor(UUID(int=0)).get('/never-written',
                extensions={'checkpoint_g_runner_probe':probe}))
            await asyncio.sleep(0)
            assert len(bridge.pending)==1 and not call.done()
            call.cancel();worker.lock.release()
            try:await asyncio.wait_for(call,2)
            except asyncio.CancelledError:pass
            else:raise AssertionError('Cancellation while waiting to write was swallowed')
            assert not bridge.pending and not seen
            assert (await owner.for_actor(UUID(int=0)).get('/recovered',
                extensions={'checkpoint_g_runner_probe':probe})).status_code==200
            await owner.checkpoint()
            assert sum(p['requests_started'] for p in owner.raw_transport_profiles)==1
            assert all(not p['request_errors'] for p in owner.raw_transport_profiles)
        assert bridge.cleanup['all_children_graceful']
        passed('cancellation before IPC write joins promptly, creates no HTTP request, clears pending work and preserves later requests')

    async with server() as (base,entered,release,seen),RunnerProbe() as probe:
        owner=RunnerClients(base,pools=4,transport_processes=2,probe=probe)
        async with owner:
            call=asyncio.create_task(owner.for_actor(UUID(int=0)).get('/hold',extensions={'checkpoint_g_runner_probe':probe}))
            await asyncio.wait_for(entered.wait(),3)
            owner.bridge.workers[0].process.kill()
            try:await asyncio.wait_for(call,3)
            except RuntimeError:pass
            else:raise AssertionError('Killed child did not fail pending request')
            assert len(seen)==1
        report=probe.report()
        assert not report['http_transport_metrics_complete'] and 'client_pool_wait_all' not in report
        assert owner.bridge.cleanup['all_children_exited'] and not owner.bridge.cleanup['all_children_graceful']
        assert owner.bridge.cleanup['temporary_directory_removed']
        passed('killed child fails pending request without retry; surviving child exits, missing metrics stay explicit and never become global zeros')

    class BadStartup(ProcessHTTPClients):
        async def _write(self,worker,packet):
            if packet.get('op')=='configure' and packet['index']==1:packet={**packet,'directory':'/tmp/not-owned-http-directory'}
            return await super()._write(worker,packet)
    async with server() as (base,entered,release,seen):
        partial=BadStartup(base,pools=4,processes=2,max_connections=4,max_keepalive_connections=4,keepalive_expiry=4,timeout=2)
        try:await asyncio.wait_for(partial.start(),30)
        except RuntimeError:pass
        else:raise AssertionError('Invalid startup accepted')
        assert partial.closed and partial.cleanup['all_children_exited'] and partial.cleanup['temporary_directory_removed']
        passed('partial startup failure joins every actual child and removes its owned directory')

    try:encode_packet({'payload':'x'*FRAME_LIMIT})
    except ValueError:pass
    else:raise AssertionError('Oversized frame accepted')
    for kwargs in ({'pools':4,'transport_processes':True},{'pools':1,'transport_processes':8}):
        try:RunnerClients('http://127.0.0.1:1',**kwargs)
        except ValueError:pass
        else:raise AssertionError('Invalid process allocation accepted')
    passed('oversized frame and unsupported/bool/process-over-shard allocations rejected explicitly')
    return {'result':'pass','checks':checks,'details':details,'limits':[
        'Controlled local transport tests only; no application throughput/latency/capacity approval.',
        'Intentional cancellation/timeout/crash errors remain in controlled snapshots; not waived in load gates.',
        'No request URL/body/query/cookie is retained; only allocation/counters/timing/PIDs.']}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    if args.report.exists():p.error('Choose a new report')
    result=asyncio.run(exercise())
    result['test_source_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    result['helpers_sha256']={name:hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in (
        'checkpoint_g_http_transport.py','checkpoint_g_http_worker.py','checkpoint_g_runner.py')}
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'result':result['result'],'checks':len(result['checks'])}),flush=True)


if __name__=='__main__':main()
