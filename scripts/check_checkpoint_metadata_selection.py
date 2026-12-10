"""Canonical runner classification matches production's PG-derived policy vectors."""
import argparse,asyncio,hashlib,json
from pathlib import Path
from types import SimpleNamespace
from load_checkpoint_g import Feed,metadata_signal
ROOT=Path(__file__).resolve().parents[1]


async def verify(vectors):
    checks=[]
    for row in vectors:
        knowledge=row['knowledge']
        channels={c['id']:c for c in knowledge['channels']} if knowledge else None
        context=knowledge['context'] if knowledge else None
        value=metadata_signal(row['scopes'],row['channel_ids'],channels,context,resync=row['resync'])
        assert value==row['expected'],row['case']
    checks.append('all16production-PostgreSQL-derived-classifier-vectors-match')
    for row in vectors:
        if row['resync']:continue
        knowledge=row['knowledge']
        feed=Feed(SimpleNamespace(ui_mode=True,args=SimpleNamespace(metadata_mode='snapshot')),None,None)
        feed.channels={c['id']:dict(c) for c in knowledge['channels']} if knowledge else {'common':{'id':'common','kind':'common'}}
        feed.metadata_context=knowledge['context'] if knowledge else None
        scheduled=[];feed.schedule_refresh=lambda:scheduled.append(True)
        frame={'id':'opaque-delivery','scopes':row['scopes'],'channel_ids':row['channel_ids']}
        if any(cid not in feed.channels for cid in row['channel_ids']):
            try:await feed.consume([frame],'x'*114)
            except AssertionError as error:assert str(error)=='Delivery addressed an inaccessible channel'
            else:raise AssertionError('Unknown delivery address lost its existing privacy guard')
            continue
        await feed.consume([frame],'x'*114)
        expected=row['expected']['scope']
        assert feed.needs_catalog==(expected=='snapshot') and feed.needs_reads==(expected=='reads'),row['case']
        assert len(scheduled)==1 and feed.cursor=='x'*114
        if row['expected']['urgent']:assert feed.metadata_context is None
    checks.append('canonical-consume-selects-same-known-channel-request-and-keeps-unknown-address-guard')
    channels={'known':{'kind':'common'}}
    for slow in (None,False,True,'0',2,10):
        result=metadata_signal(['channels','chat'],['known'],channels,{'policy':{'slow_mode_seconds':slow}})
        assert result['scope']=='snapshot'
    assert metadata_signal(['channels','chat'],['known'],channels,{'policy':{'slow_mode_seconds':0.0}})['scope']=='reads'
    assert metadata_signal(['management'],[],channels,{'policy':{'slow_mode_seconds':0}}) is None
    checks.append('missing-or-invalid-slowmode-is-conservative-and-private-management-stays-silent')
    return checks


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',required=True,type=Path);args=p.parse_args()
    assert not args.report.exists()
    fixture=ROOT/'frontend/tests/fixtures/chat-metadata-signals.json';vectors=json.loads(fixture.read_text())
    checks=asyncio.run(verify(vectors))
    with args.report.open('x') as f:json.dump({'result':'pass','checks':checks,'vectors':len(vectors),'fixture_sha256':hashlib.sha256(fixture.read_bytes()).hexdigest(),'source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'capacity_qualified':False},f,indent=2);f.write('\n')
    print(json.dumps({'result':'pass','checks':len(checks),'vectors':len(vectors)}))


if __name__=='__main__':main()
