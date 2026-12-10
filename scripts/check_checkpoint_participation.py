"""Replay real participation/proof artifacts, preserving rejected benchmark results."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import tempfile

from app.db.pool_config import PoolSettings
from assess_checkpoint_sql6 import resources
from checkpoint_g_participation import PINNED_CHECK,participation_error,pinned_ws_proof
from run_checkpoint_g_load import ROOT,provenance


def exercise(proof_report,routing,binary,pool_size,outbox_pool):
    directory=ROOT/'docs/checkpoint-g';checks=[];version=provenance(True)
    originals={};path=proof_report
    originals[path.name]=hashlib.sha256(path.read_bytes()).hexdigest()
    proxy_sha=hashlib.sha256(binary.read_bytes()).hexdigest() if binary else None
    proof=pinned_ws_proof(path,workers=4,pool=PoolSettings(pool_size,0),provenance=version,outbox_pool=outbox_pool,routing=routing,proxy_binary_sha256=proxy_sha)
    assert proof['result']=='pass' and proof['test_sources_verified']
    checks.append(f'actual pinned proof matches all4 PIDs, pool{pool_size}, routing, binary and app/frontend/test source')
    name='sql-6-four12-two-normal-1.json';path=directory/name
    originals[name]=hashlib.sha256(path.read_bytes()).hexdigest();failed=json.loads(path.read_text())
    assert failed['result']=='fail' and len(failed['checks'])==12
    expected={str(pid) for pid in failed['services']['api_processes'].values()}
    http=failed['actual_worker_requests'];ws=failed['actual_worker_websocket_handshakes']
    minimum=failed['workload']['rooms']*(failed['workload']['players_per_room']+1)
    assert participation_error(expected,http,ws,minimum_sockets=minimum)=='Not every API worker accepted workload WebSockets'
    checks.append('default all-worker WS policy still rejects the original sparse allocation')
    assert participation_error(expected,http,ws,minimum_sockets=minimum,policy='observed',proof=proof) is None
    rows=resources(failed)['api_processes'];zero=[r for r in rows.values() if r['protocol_ws_handshakes']==0]
    assert len(zero)==1
    checks.append('explicit observed policy accepts verified allocation and reports the unused WS PID as0')
    for label,requests,sockets,candidate_proof,required in (
        ('missing pinned proof',http,ws,None,minimum),
        ('missing HTTP PID',{k:v for k,v in http.items() if k!=next(iter(http))},ws,proof,minimum),
        ('unexpected HTTP PID',{**http,'-1':1},ws,proof,minimum),
        ('unexpected WS PID',http,{**ws,'-1':1},proof,minimum),
        ('insufficient total WS',http,{next(iter(expected)):minimum-1},proof,minimum),
        ('negative WS counter',http,{next(iter(expected)):-1},proof,minimum),
    ):
        assert participation_error(expected,requests,sockets,minimum_sockets=required,policy='observed',proof=candidate_proof)
        checks.append('reject '+label)
    raw=json.loads(proof_report.read_text())
    def missing_check(d):d['checks']=[r for r in d['checks'] if r['case']!=PINNED_CHECK]
    def wrong_pool(d):next(c for c in d['budget']['components'] if c['name']=='api')['pool_size']=11
    mutations=[('failed proof',lambda d:d.update(result='fail')),('missing pinned handoff',missing_check),
        ('stale backend',lambda d:d['provenance'].update(backend_source_sha256='0'*64)),
        ('stale frontend',lambda d:d['provenance'].update(frontend_build_sha256='0'*64)),
        ('changed dependencies',lambda d:d['provenance']['dependencies'].update(sniffio='changed')),
        ('wrong API pool',wrong_pool),
        ('partial all-worker restart',lambda d:d['fault_evidence']['restart']['replacement_api_pids'].pop('api_4')),
        ('missing Redis subscriber',lambda d:d['fault_evidence']['redis'].update(api_subscribers_after_restart=3)),
        ('stale test implementation',lambda d:d.update(test_source_sha256='0'*64)),
        ('incomplete final audit',lambda d:d['database_audit'].update(published_rows=0))]
    mutations.append(('wrong routing',lambda d:d.update(api_routing='shared' if routing=='nginx' else 'nginx')))
    if routing=='nginx':
        mutations += [('wrong proxy binary',lambda d:d['edge'].update(binary_sha256='0'*64)),
            ('command retried at edge',lambda d:d['edge'].update(mutation_requests_with_retry=1)),
            ('privileged proxy',lambda d:d['edge']['actual_process'].update(verified_uid=0)),
            ('unsampled proxy child',lambda d:d['edge']['actual_process'].update(children=[123]))]
    with tempfile.TemporaryDirectory(prefix='ma-soi-proof-') as temp:
        for label,mutate in mutations:
            value=copy.deepcopy(raw);mutate(value);candidate=Path(temp)/'proof.json';candidate.write_text(json.dumps(value))
            try:pinned_ws_proof(candidate,workers=4,pool=PoolSettings(pool_size,0),provenance=version,outbox_pool=outbox_pool,routing=routing,proxy_binary_sha256=proxy_sha)
            except ValueError:checks.append('reject proof with '+label)
            else:raise AssertionError('Accepted '+label)
    for filename,digest in originals.items():assert hashlib.sha256((directory/filename).read_bytes()).hexdigest()==digest
    checks.append('original rejected run and pinned proof artifact remain byte-identical')
    return {'result':'pass','checks':checks,'input_sha256':originals,
        'limits':['Read-only replay/corruption tests; the original failed cohort is not rewritten as pass.',
            'Observed WS policy changes allocation validation only; latency/source/privacy gates are unchanged.']}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--proof-report',type=Path,required=True)
    parser.add_argument('--api-pool-size',type=int,default=12)
    parser.add_argument('--outbox-pool-size',type=int,default=10)
    parser.add_argument('--outbox-pool-overflow',type=int,default=10)
    parser.add_argument('--api-routing',choices=('shared','nginx'),default='shared')
    parser.add_argument('--nginx-bin',type=Path)
    args=parser.parse_args()
    if (args.api_routing=='nginx')!=(args.nginx_bin is not None):parser.error('Nginx routing requires explicit binary')
    if args.report.exists():parser.error('Choose a new report')
    result=exercise(args.proof_report,args.api_routing,args.nginx_bin,args.api_pool_size,PoolSettings(args.outbox_pool_size,args.outbox_pool_overflow))
    with args.report.open('x') as sink:json.dump(result,sink,indent=2);sink.write('\n')
    print(json.dumps({'result':result['result'],'checks':len(result['checks'])}))


if __name__=='__main__':main()
