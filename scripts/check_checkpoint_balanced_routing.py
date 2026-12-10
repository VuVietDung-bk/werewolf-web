"""Actor-stable balanced routing and actual per-shard HTTP ownership counters."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from uuid import UUID

from checkpoint_g_runner import RunnerClients,RunnerProbe
from check_checkpoint_http_processes import server


def expect(error,call):
    try:call()
    except error:return
    raise AssertionError('Expected fixture routing guard')


async def exercise():
    ids=[UUID(int=20*i) for i in range(104)] # DeliberateUUIDmod20collision, not a searched/rerolledseed.
    checks=[];details={}
    async with server() as (base,entered,release,seen):
        native=RunnerClients(base,pools=20,actor_routing='balanced')
        async with native:
            expect(RuntimeError,lambda:native.for_actor(ids[0]))
            for actors in ([],[ids[0],ids[0]],['not-a-UUID'],[UUID(int=i) for i in range(521)]):
                expect(ValueError,lambda:native.register_actors(actors))
            native.register_actors(reversed(ids));positions={uid:native.clients.index(native.for_actor(uid)) for uid in ids}
            assert positions=={uid:i%20 for i,uid in enumerate(ids)}
            report=native.routing_report();populations=report['http_actor_shard_populations']
            assert sum(populations)==104 and max(populations)-min(populations)==1
            expect(RuntimeError,lambda:native.register_actors(ids))
            expect(ValueError,lambda:native.for_actor(UUID(int=99999)))
        assert all(c.is_closed for c in native.clients)
        async with native:
            expect(RuntimeError,lambda:native.for_actor(ids[0]))
            native.register_actors(ids)
            assert positions=={uid:native.clients.index(native.for_actor(uid)) for uid in ids}
        expect(RuntimeError,lambda:native.for_actor(ids[0]))
        checks.append('native balanced routes fixed by sortedUUID independent of inputorder;104actors spread5or6/pool; duplicate/invalid/unknown/rebinding/lifetime guards close everyclient')
        default=RunnerClients(base,pools=20)
        async with default:
            assert all(default.for_actor(uid) is default.clients[0] for uid in ids)
            default.register_actors(ids)
            assert default.routing_report()['http_actor_shard_populations']==[104]+[0]*19
            assert all(default.for_actor(uid) is default.clients[0] for uid in ids)
        checks.append('defaultUUIDmodulo remains byte-for-byte routing-compatible even on deliberatelycolliding IDs; balanced is explicit only')
    async with server() as (base,entered,release,seen),RunnerProbe() as probe:
        owner=RunnerClients(base,pools=20,transport_processes=8,probe=probe,actor_routing='balanced')
        async with owner:
            owner.register_actors(reversed(ids))
            async def request(index,uid):
                actual=await owner.for_actor(uid).request('POST','/echo',json={'value':index,'text':'Ma sói 🌙'},
                    headers={'Cookie':f'fixture-actor-{index}','Origin':'http://localhost:5173'},extensions={'checkpoint_g_runner_probe':probe})
                value=actual.json();assert value['cookie']==f'fixture-actor-{index}' and value['origin']=='http://localhost:5173'
                assert json.loads(value['body'])=={'value':index,'text':'Ma sói 🌙'}
            await asyncio.gather(*(request(i,uid) for i,uid in enumerate(ids)))
            await owner.checkpoint();profiles=owner.raw_transport_profiles;report=probe.report()
            stats=[row for p in profiles for row in p['shard_requests']]
            assert len(stats)==20 and len(seen)==104
            population=report['http_actor_shard_populations']
            for row in stats:
                assert row['started']==row['entered']==row['completed']==population[row['index']]
                assert row['current']==0 and 1<=row['peak']<=population[row['index']]
            assert sum(r['started'] for r in stats)==104
            assert all(not p['request_errors'] and not p['pool_wait_errors'] for p in profiles)
            assert sum(pool['max_connections'] for p in profiles for pool in p['pools'])==200
            assert sum(pool['max_keepalive_connections'] for p in profiles for pool in p['pools'])==100
            details={'actor_populations':population,'actual_shard_HTTP_requests':sorted(stats,key=lambda r:r['index']),
                'PIDs':[p['pid'] for p in profiles],'routing':report['http_actor_routing']}
        assert owner.bridge.cleanup['all_children_graceful'] and owner.bridge.cleanup['temporary_directory_removed']
        checks.append('104realUnicode/body/cookie/origin requests through8children/20globalshards preserve actorroute andmax200/idle100; actualshard accepted/entered/completed/peak balance withzeroerrors andexit0cleanup')
    return {'result':'pass','checks':checks,'details':details,'limits':[
        'Deliberatelycolliding dummyUUIDs isolate routing guards, never a seed selected for an application performance result.',
        'Shardpeak counts active HTTPcoroutines includingresponseencoding, not actualoccupiedconnections.','No applicationthroughput/latency/capacity approval.']}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    if args.report.exists():p.error('Choose a new report')
    result=asyncio.run(exercise());result['sources_sha256']={name:hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in (
        Path(__file__).name,'checkpoint_g_runner.py','checkpoint_g_http_transport.py','checkpoint_g_http_worker.py')}
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'result':result['result'],'checks':len(result['checks'])}),flush=True)


if __name__=='__main__':main()
