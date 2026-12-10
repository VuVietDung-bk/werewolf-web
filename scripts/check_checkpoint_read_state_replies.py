"""Native-model functional race comparison for optional ACK badge replies."""
import argparse,asyncio,hashlib,importlib.util,json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import httpx
from load_checkpoint_g import Actor,FixtureRoom,READ_BATCH_MS,METADATA_BATCH_MS

ROOT=Path(__file__).resolve().parents[1]


async def exercise_inner():
    import load_checkpoint_g as live
    Feed=live.Feed;checks=[]
    class Run:
        ui_mode=True;auditing=False;phase='steady';args=SimpleNamespace(metadata_mode='snapshot')
        def __init__(self):self.calls=[];self.feed_errors=Counter();self.refresh_causes=Counter();self.reply={'unread_channel_ids':[]};self.entered=asyncio.Event();self.release=None;self.get_entered=asyncio.Event();self.get_release=None;self.get_failure=False;self.fail=False
        async def call(self,method,actor,path,**kwargs):
            self.calls.append({'method':method,'path':path,'params':kwargs.get('params')})
            if method=='POST':
                self.entered.set()
                if self.release:await self.release.wait()
                if self.fail:raise httpx.RemoteProtocolError('controlled transport failure')
                return self.reply
            self.get_entered.set()
            if self.get_release:await self.get_release.wait()
            if self.get_failure:raise httpx.RemoteProtocolError('controlled stale GET failure')
            return {'unread_channel_ids':['a']} if path.endswith('/read-state') else {'channels':[],'context':{'fresh':True}}
    def fixture(enabled=True):
        live._ACK_READ_REPLY_ENABLED=enabled
        run=Run();actor=Actor(uuid4(),'fake-not-logged');room=FixtureRoom(uuid4(),actor,[actor]);f=Feed(run,room,actor)
        f.channels={'a':{'id':'a','kind':'common','unread':True,'capabilities':{'send':True}},'b':{'id':'b','kind':'team','unread':True}}
        f.metadata_context={'policy':{'slow_mode_seconds':0}}
        return f,run
    f,run=fixture();t=f.capture_read_reply();assert f.settle_read_reply(t,{'unread_channel_ids':['b']})
    assert not f.channels['a']['unread'] and f.channels['b']['unread'] and f.channels['a']['capabilities']['send']
    assert not f.settle_read_reply(t,{'unread_channel_ids':[]});checks.append('fresh owner reply patches badges only and cannot replay its ticket')
    f,run=fixture();t=f.capture_read_reply();f.note_metadata('reads','ws_channels');assert not f.settle_read_reply(t,{'unread_channel_ids':[]}) and f.needs_reads
    f.schedule_metadata();await f.drain();assert len(run.calls)==1;await f.disconnect();checks.append('WS during ACK rejects reply and retains its badge RPC')
    f,run=fixture();f.note_metadata('reads','ws_channels');t=f.capture_read_reply();assert f.settle_read_reply(t,{'unread_channel_ids':[]});f.schedule_metadata();await f.drain();assert len(run.calls)==1;await f.disconnect();checks.append('accepted reply never drops an incoming WS badge request')
    f,run=fixture();a=f.capture_read_reply();b=f.capture_read_reply();assert not f.settle_read_reply(b,{'unread_channel_ids':['a']}) and not f.settle_read_reply(a,{'unread_channel_ids':['b']});checks.append('overlapping ACKs cannot overwrite each other with precommit snapshots')
    f,run=fixture();g,_=fixture();ticket=f.capture_read_reply();assert not g.settle_read_reply(ticket,{'unread_channel_ids':[]}) and f.settle_read_reply(ticket,{'unread_channel_ids':[]});checks.append('ticket object identity prevents cross-owner acceptance')
    for scope in ('pending','running'):
        f,run=fixture();f.note_metadata('snapshot','poll')
        if scope=='running':f.needs_catalog=False;f.metadata_flight={'scope':'snapshot'}
        ticket=f.capture_read_reply();f.metadata_flight=None;f.needs_catalog=False
        assert not f.settle_read_reply(ticket,{'unread_channel_ids':[]})
    checks.append('ticket captured during pending or active snapshot stays ineligible')
    f,run=fixture();ticket=f.capture_read_reply();f.note_metadata('snapshot','phase',True);assert f.metadata_context is None and not f.settle_read_reply(ticket,{'unread_channel_ids':[]});checks.append('urgent permission epoch invalidates old ACK')
    f,run=fixture();ticket=f.capture_read_reply();assert not f.settle_read_reply(ticket);assert f.settle_read_reply(f.capture_read_reply(),{'unread_channel_ids':[]});checks.append('failed/204 ticket completion does not poison following ACKs')
    for failure in (False,True):
        f,run=fixture();run.get_release=asyncio.Event();run.get_failure=failure
        task=asyncio.create_task(f.catalog_refresh('test',True));await asyncio.wait_for(run.get_entered.wait(),2)
        assert f.settle_read_reply(f.capture_read_reply(),{'unread_channel_ids':[]})
        run.get_release.set()
        try:await task
        except httpx.RemoteProtocolError:assert failure
        else:assert not failure
        assert not f.channels['a']['unread'] and f.metadata_flight is None
        await f.disconnect()
    checks.append('older GET data cannot overwrite ACK; its transport failure remains observable, never waived')
    f,run=fixture();f.queue_read('a',{'id':'chat:first'});await f.drain();assert len(run.calls)==1 and run.calls[0]['params']=={'include_read_state':'true'} and run.refresh_causes['steady:ack_reply:applied']==1 and not f.read_reply_tickets
    f.queue_read('a',{'id':'chat:first'});await f.drain();assert len(run.calls)==1;await f.disconnect();checks.append('actual queue accepts one reply, skips only ACK-driven RPC and retains successful-prefix deduplication')
    for enabled in (True,False):
        f,run=fixture(enabled);run.reply=None;f.queue_read('a',{'id':'chat:first'});await f.drain();assert [r['method'] for r in run.calls]==['POST','GET'];assert run.refresh_causes['steady:reads:read_ack']==1;await f.disconnect()
    checks.append('missing/204 and disabled feature preserve POST then GET fallback graph')
    f,run=fixture();run.release=asyncio.Event();f.queue_read('a',{'id':'chat:first'});await asyncio.wait_for(run.entered.wait(),2);f.note_metadata('reads','ws_channels');f.schedule_metadata();run.release.set();await f.drain();assert run.refresh_causes['steady:ack_reply:fallback']==1 and any(r['method']=='GET' for r in run.calls);await f.disconnect();checks.append('queue pending invalidation cannot consume the WS work')
    f,run=fixture();run.release=asyncio.Event();f.queue_read('a',{'id':'chat:first'});await asyncio.wait_for(run.entered.wait(),2);await f.disconnect();assert not f.read_reply_tickets and not f.acked and not f.read_tasks;checks.append('abort cancels and joins ACK, clears its ticket and cannot claim success')
    f,run=fixture();run.fail=True;f.queue_read('a',{'id':'chat:first'});await f.drain();assert run.feed_errors=={'RemoteProtocolError':1} and not f.acked and not f.read_reply_tickets;await f.disconnect();checks.append('HTTP transport errors stay failed cohort evidence without retry or ticket leak')
    f,run=fixture();run.release=asyncio.Event();f.queue_read('a',{'id':'chat:a'});f.queue_read('b',{'id':'chat:b'})
    for _ in range(200):
        if len([r for r in run.calls if r['method']=='POST'])==2:break
        await asyncio.sleep(.005)
    assert len(run.calls)==2;run.release.set();await f.drain()
    assert run.refresh_causes['steady:ack_reply:fallback']==2 and not run.refresh_causes['steady:ack_reply:applied']
    assert [r['method'] for r in run.calls].count('GET')==1 and f.channels['a']['unread'] and not f.channels['b']['unread'];await f.disconnect()
    checks.append('actual overlapping per-channel queues both reject precommit replies and coalesce one fresh fallback')
    f,run=fixture();run.get_release=asyncio.Event();task=asyncio.create_task(f.catalog_refresh('heldsnapshot',False));await asyncio.wait_for(run.get_entered.wait(),2)
    f.note_metadata('snapshot','phase',True);run.get_release.set();await task
    assert f.metadata_context is None and len(f.channels)==2 and f.needs_catalog
    f.schedule_metadata();await f.drain();assert f.metadata_context=={'fresh':True};await f.disconnect()
    checks.append('old fullsnapshot cannot restore authority context after urgent epoch, fresh snapshot still executes')
    import check_checkpoint_metadata_selection as selection
    vectors=json.loads((ROOT/'frontend/tests/fixtures/chat-metadata-signals.json').read_text())
    selected=await selection.verify(vectors);assert len(selected)==3
    assert READ_BATCH_MS==METADATA_BATCH_MS==250
    return {'result':'pass','checks':checks,'existing_queue_checks_reference':'check_checkpoint_read_queue.py runs separately unchanged cases','existing_metadata_checks':selected,'shared_vectors':len(vectors),'production_source_sha256':hashlib.sha256((ROOT/'scripts/load_checkpoint_g.py').read_bytes()).hexdigest(),
        'limits':['Actual production Feed class, fake HTTP reply; not DB/network/capacity. Original sixqueue checks run separately in mandatory runnerregressions.','Client has independently exercised actual MetadataRefresh/ReadQueue copies. Model retains all WS/fullsnapshot requests, 250ms windows, visibility model, recentreceipt and transport failure gate.']}


async def exercise():
    import load_checkpoint_g as live
    before=live._ACK_READ_REPLY_ENABLED
    try:return await exercise_inner()
    finally:live._ACK_READ_REPLY_ENABLED=before


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args();assert not args.report.exists()
    from run_checkpoint_g_load import provenance
    before=provenance(True)
    try:result=asyncio.run(exercise())
    except Exception as error:
        import traceback;traceback.print_exc();result={'result':'fail','error_type':type(error).__name__,'message':str(error)[:500]}
    result.update(provenance=before,source_unchanged=provenance(True)==before,source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),capacity_qualified=False)
    with args.report.open('x') as f:json.dump(result,f,indent=2)
    print(json.dumps({'result':result['result'],'checks':len(result.get('checks',[])),'metadata_checks':len(result.get('existing_metadata_checks',[])),'error':result.get('message')}))
    if result['result']!='pass':raise SystemExit(1)


if __name__=='__main__':main()
