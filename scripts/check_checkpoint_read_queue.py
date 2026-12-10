"""Exercise model ACK coalescing/ordering/failure using the actual Feed owner."""
import argparse
import asyncio
from collections import Counter
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
from load_checkpoint_g import Actor,Feed,FixtureRoom,READ_BATCH_MS


async def exercise():
    checks=[]
    class Run:
        ui_mode=True;auditing=True
        args=SimpleNamespace(metadata_mode='snapshot')
        def __init__(self):self.calls=[];self.feed_errors=Counter();self.hold=None;self.fail=False;self.refresh_causes=Counter();self.phase='steady'
        async def call(self,method,actor,path,**kwargs):
            self.calls.append(dict(kwargs['body']))
            if self.fail:raise httpx.RemoteProtocolError('controlled missing response')
            if self.hold:
                entered,release=self.hold;entered.set();await release.wait()
    actor=Actor(uuid4(),'fake-cookie-not-reported');room=FixtureRoom(uuid4(),actor,[actor]);cid=str(uuid4())
    def item(value,receipt=None):return {'id':value,'read_receipt':receipt}
    one=item('chat:ffffffff-ffff-ffff-ffff-ffffffffffff')
    two=item('chat:00000000-0000-0000-0000-000000000001')
    run=Run();feed=Feed(run,room,actor)
    try:
        feed.queue_read(cid,one);feed.queue_read(cid,two)
        await asyncio.sleep(.03);assert not run.calls
        await feed.drain();assert [r['visible_item_id'] for r in run.calls]==[two['id']]
        feed.queue_read(cid,one);feed.queue_read(cid,two) # known successful prefix cannot replace a newer observation
        await feed.drain();assert [r['visible_item_id'] for r in run.calls]==[two['id'],one['id']]
        checks.append('250ms anchored coalescing and successful recent-prefix suppression without UUID ordering')
    finally:await feed.disconnect()
    run=Run();feed=Feed(run,room,actor);entered,release=asyncio.Event(),asyncio.Event();run.hold=(entered,release)
    try:
        feed.queue_read(cid,one);await asyncio.wait_for(entered.wait(),2)
        feed.queue_read(cid,one);run.hold=None;release.set();await feed.drain()
        assert len(run.calls)==1
        checks.append('reobserving the same in-flight receipt does not schedule a duplicate successful ACK')
    finally:release.set();await feed.disconnect()
    run=Run();feed=Feed(run,room,actor);entered,release=asyncio.Event(),asyncio.Event();run.hold=(entered,release)
    try:
        feed.queue_read(cid,one);await asyncio.wait_for(entered.wait(),2)
        feed.queue_read(cid,two);await asyncio.sleep(.03);assert len(run.calls)==1
        run.hold=None;release.set();await feed.drain()
        assert [r['visible_item_id'] for r in run.calls]==[one['id'],two['id']]
        checks.append('one in-flight ACK per channel, with a bounded follow-up for a later observation')
        request='role_request:'+str(uuid4());v1=str(uuid4());v2=str(uuid4())
        feed.queue_read(cid,item(request,v1));await feed.drain()
        feed.queue_read(cid,two);feed.queue_read(cid,item(request,v2));await feed.drain()
        assert run.calls[-1]['read_receipt']==v2 and run.calls[-2]['read_receipt']==v1
        checks.append('same source with a new receipt version remains independently ACKable')
    finally:release.set();await feed.disconnect()
    run=Run();feed=Feed(run,room,actor);entered,release=asyncio.Event(),asyncio.Event();run.hold=(entered,release)
    feed.queue_read(cid,one);await asyncio.wait_for(entered.wait(),2)
    await asyncio.wait_for(feed.disconnect(),2)
    assert not feed.read_tasks and not feed.pending_reads and not feed.acked and not run.feed_errors
    run.hold=None;feed.queue_read(cid,one);await feed.drain();await feed.disconnect()
    assert len(run.calls)==2
    checks.append('disconnect cancels/joins in-flight ACK and clears pending work without claiming success')
    run=Run();run.fail=True;feed=Feed(run,room,actor)
    try:
        feed.queue_read(cid,one);await feed.drain()
        assert len(run.calls)==1 and run.feed_errors=={'RemoteProtocolError':1} and not feed.acked
        checks.append('transport failure preserved as cohort failure; no hidden retry or successful checkpoint')
    finally:await feed.disconnect()
    assert READ_BATCH_MS==250
    return {'result':'pass','read_batch_ms':READ_BATCH_MS,'checks':checks,
        'limits':['Actual Feed owner with a fake HTTP sender; no claim of real DOM visibility.',
            'Frontend ReadQueue is separately tested for modal/hidden-page visibility and retries.']}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report')
    result=asyncio.run(exercise())
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'result':result['result'],'checks':len(result['checks'])}))


if __name__=='__main__':main()
