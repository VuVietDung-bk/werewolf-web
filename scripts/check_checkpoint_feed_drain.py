"""Real HTTP child regression for controlled disconnect versus abort cancellation."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

from check_checkpoint_http_processes import server
from checkpoint_g_runner import RunnerClients,RunnerProbe
from load_checkpoint_g import Feed


async def case(*,baseline=False,abort=False,cancel_drain=False):
    async with server() as (base,entered,release,seen),RunnerProbe() as probe:
        owner=RunnerClients(base,pools=4,transport_processes=2,probe=probe)
        feed=Feed(SimpleNamespace(),None,None);closed=[];finished=[];input_stopped=[]
        async def close():closed.append(len(finished))
        feed.socket=SimpleNamespace(close=close);feed.online=True
        async def input_loop(name):
            try:await asyncio.Future()
            finally:input_stopped.append(name)
        feed.poll_task=asyncio.create_task(input_loop('poll'))
        feed.task=asyncio.create_task(input_loop('socket'))
        async with owner:
            client=owner.for_actor(UUID(int=0));ext={'checkpoint_g_runner_probe':probe}
            async def followup():
                assert (await client.get('/after-drain',extensions=ext)).status_code==200
                finished.append('followup')
            async def refresh():
                assert (await client.get('/hold',extensions=ext)).status_code==200
                finished.append('refresh');feed.read_tasks['late']=asyncio.create_task(followup())
            request=feed.metadata_task=asyncio.create_task(refresh())
            await asyncio.wait_for(entered.wait(),3)
            if baseline or abort:disconnect=asyncio.create_task(feed.disconnect())
            else:disconnect=asyncio.create_task(feed.disconnect(drain_requests=True))
            try:
                if baseline or abort:
                    await asyncio.wait_for(disconnect,3)
                    assert request.cancelled() and not finished and closed==[0]
                else:
                    for _ in range(100):
                        if set(input_stopped)=={'poll','socket'}:break
                        await asyncio.sleep(.01)
                    assert set(input_stopped)=={'poll','socket'}
                    assert not disconnect.done() and not request.done() and not closed
                    if cancel_drain:
                        disconnect.cancel()
                        try:await asyncio.wait_for(disconnect,3)
                        except asyncio.CancelledError:pass
                        else:raise AssertionError('Caller cancellation swallowed')
                        assert request.cancelled() and closed==[0]
                    else:
                        release.set();await asyncio.wait_for(disconnect,3)
                        assert not request.cancelled() and finished==['refresh','followup'] and closed==[2]
                await owner.checkpoint()
                rows=owner.raw_transport_profiles
                errors=[r['request_errors'] for r in rows if r['request_errors']]
                if baseline or abort or cancel_drain:assert errors==[{'CancelledError':1}]
                else:assert not errors and len(seen)==2
                assert not owner.bridge.pending
                assert all(r['request_tasks_at_snapshot']==r['current_waiters']==0 for r in rows)
                assert feed.socket is None and not feed.online and not feed.read_tasks
                details={'wire_requests':len(seen),'completed_refreshes':finished,'child_errors':errors,
                    'all_child_requests_joined':True,'inputs_stopped':sorted(input_stopped)}
            finally:
                release.set()
                for task in (disconnect,request,*feed.read_tasks.values()):
                    if not task.done():task.cancel()
                await asyncio.gather(disconnect,request,*feed.read_tasks.values(),return_exceptions=True)
        assert owner.bridge.cleanup['all_children_graceful'] and owner.bridge.cleanup['temporary_directory_removed']
        return details


async def exercise(baseline):
    if baseline:return {'result':'reproduced-early-cancellation','baseline':await case(baseline=True)}
    return {'result':'pass','checks':{
        'controlled_disconnect_stops_inputs_drains_request_and_late_followup_then_closes_socket':await case(),
        'abort_still_cancels_actual_request_and_keeps_error_visible':await case(abort=True),
        'cancellation_of_graceful_drain_cleans_tasks_and_preserves_cancellation':await case(cancel_drain=True)}}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline',action='store_true');p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    if args.report.exists():p.error('Choose a new report')
    result=asyncio.run(exercise(args.baseline));result['sources_sha256']={name:hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in ('load_checkpoint_g.py','checkpoint_g_http_transport.py','checkpoint_g_http_worker.py',Path(__file__).name)}
    result['limits']=['Controlled fixture lifecycle tests with real loopback HTTP subprocesses; not application capacity approval.','Abort/caller cancellation errors intentionally retained and never waived in successful qualification.']
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'result':result['result'],'groups':len(result.get('checks',{}))}))


if __name__=='__main__':main()
