"""Authentic4/8/10/16PID expandedtopology/outbox1 proof and corruption guard checks."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import tempfile

from app.db.pool_config import PoolSettings
from checkpoint_g_participation import participation_error,pinned_check,pinned_ws_proof
from run_checkpoint_g_load import provenance


def main():
    p=argparse.ArgumentParser();p.add_argument('--api-workers',type=int,choices=(4,8,10,16),default=8);p.add_argument('--proof-report',type=Path,required=True);p.add_argument('--nginx-bin',type=Path,required=True);p.add_argument('--api-pool-size',type=int,choices=(8,10,16,20),default=8);p.add_argument('--report',type=Path,required=True);p.add_argument('--websocket-routing',choices=('round-robin','room-hash'),default='round-robin');args=p.parse_args()
    if args.report.exists():p.error('Choose a new report')
    before=args.proof_report.read_bytes();data=json.loads(before);current=provenance(True);workers=args.api_workers;other_workers=8 if workers==4 else 4
    kwargs={'workers':workers,'pool':PoolSettings(args.api_pool_size,0),'outbox_pool':PoolSettings(1,0),'provenance':current,'routing':'nginx','websocket_routing':args.websocket_routing,'proxy_binary_sha256':hashlib.sha256(args.nginx_bin.read_bytes()).hexdigest()}
    proof=pinned_ws_proof(args.proof_report,**kwargs);assert proof['api_workers']==workers and proof['outbox_pool_size']==1
    checks=[f'authentic matching{workers}PID/APIpool{args.api_pool_size}/outbox1/source/frontend/dependency/test/binary/restart/audit proof accepted']
    expected={str(pid) for pid in data['initial_api_pids'].values()};assert len(expected)==workers
    http={pid:1 for pid in sorted(expected)};missing=sorted(expected)[-1];ws={pid:1 for pid in sorted(expected) if pid!=missing};ws[sorted(expected)[0]]+=1
    assert participation_error(expected,http,ws,minimum_sockets=workers)
    assert participation_error(expected,http,ws,minimum_sockets=workers,policy='observed',proof=proof) is None
    checks.append(f'synthetic{workers}PID sparseWS remains rejected by all policy and accepted only with matching authentic proof')
    for label,requests,sockets,required,candidate in [
        ('missing proof',http,ws,workers,None),('wrong worker proof',http,ws,workers,{**proof,'api_workers':other_workers}),
        ('missing HTTP PID',{k:v for k,v in http.items() if k!=missing},ws,workers,proof),
        ('unknown WS PID',http,{**ws,'-1':1},workers,proof),('too few handshakes',http,ws,workers+1,proof),
        ('negative counter',http,{**ws,missing:-1},workers,proof),('noninteger counter',http,{**ws,missing:True},workers,proof)]:
        assert participation_error(expected,requests,sockets,minimum_sockets=required,policy='observed',proof=candidate)
        checks.append('reject '+label)
    def component(d,name):return next(row for row in d['budget']['components'] if row['name']==name)
    mutations=[('wrong WS routing',lambda d:d.update(websocket_routing='round-robin' if args.websocket_routing=='room-hash' else 'room-hash')),
        ('wrong edge WS routing',lambda d:d['edge'].update(websocket_routing='round-robin' if args.websocket_routing=='room-hash' else 'room-hash')),
        ('untracked edge config',lambda d:d['edge'].update(config_sha256='0'*64)),
        ('empty config binding',lambda d:d['edge'].update(config_sha256=None,expected_config_sha256=None)),
        ('failed proof',lambda d:d.update(result='fail')),
        ('missing all-PID handoff',lambda d:d.update(checks=[r for r in d['checks'] if r['case']!=pinned_check(workers)])),
        ('wrong worker count',lambda d:d.update(api_workers=other_workers)),
        ('wrong API pool',lambda d:component(d,'api').update(pool_size=args.api_pool_size+1)),
        ('wrong outbox pool',lambda d:component(d,'outbox').update(pool_size=10,max_overflow=10)),
        (f'missing restart PID{workers}',lambda d:d['fault_evidence']['restart']['replacement_api_pids'].pop('api_'+str(workers))),
        (f'missing browser restart PID{workers}',lambda d:d['fault_evidence']['browser']['replacement_api_pids'].pop('api_'+str(workers))),
        ('missing Redis subscriber',lambda d:d['fault_evidence']['redis'].update(api_subscribers_after_restart=workers-1)),
        ('stale backend',lambda d:d['provenance'].update(backend_source_sha256='0'*64)),
        ('changed dependency',lambda d:d['provenance']['dependencies'].update(sniffio='changed')),
        ('wrong upstream count',lambda d:d['edge'].update(upstream_workers=other_workers)),
        ('proxy command retry',lambda d:d['edge'].update(mutation_requests_with_retry=1)),
        ('stale helper',lambda d:d.update(test_source_sha256='0'*64)),
        ('incomplete outbox',lambda d:d['database_audit'].update(published_rows=0))]
    if args.websocket_routing=='room-hash':
        mutations.extend([('unsafe WS methods',lambda d:d['edge'].update(websocket_allowed_methods=['GET','POST'])),
            ('wrong WS retry budget',lambda d:d['edge'].update(websocket_retry_policy='unlimited'))])
    with tempfile.TemporaryDirectory(prefix='ma-soi-eight-proof-') as temp:
        for label,mutate in mutations:
            modified=copy.deepcopy(data);mutate(modified);path=Path(temp)/'proof.json';path.write_text(json.dumps(modified))
            try:pinned_ws_proof(path,**kwargs)
            except ValueError:checks.append('reject proof with '+label)
            else:raise AssertionError('Accepted '+label)
    assert args.proof_report.read_bytes()==before;checks.append('raw authentic proof remains byte-identical')
    result={'result':'pass','checks':checks,'proof_sha256':hashlib.sha256(before).hexdigest(),'limits':['Allocation counters are synthetic guard inputs; actual pinned functionality comes from the referenced real proof.','No failed load/proof rewritten as success; no latency or capacity approval.']}
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'result':'pass','checks':len(checks)}))


if __name__=='__main__':main()
