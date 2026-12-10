"""Assess a predeclared worker/pool comparison with explicit connection budgets."""
import argparse
import hashlib
import json
from pathlib import Path

from assess_checkpoint_sql6 import assess, assert_frozen_provenance


def evaluate(contract, directory):
    results=[];artifacts={};fingerprints=[];settings=[]
    for case in contract['ordered_cases']:
        for field,default in (('websocket_routing','round-robin'),('runner_event_loop','asyncio')):
            if field in case:
                assert case[field]==contract['fixed'].get(field,default), 'Policy must stay fixed across topology cases: '+field
        file=directory/(contract['report_prefix']+case['label']+'.json')
        data=json.loads(file.read_text());artifacts[file.name]=hashlib.sha256(file.read_bytes()).hexdigest()
        assert_frozen_provenance(contract, data['provenance'])
        candidate=contract['candidates'][case['topology']]
        assert candidate['api_workers']*(candidate['api_pool_size']+candidate['api_pool_overflow'])==candidate.get('aggregate_api_pool_ceiling',20)
        fixed=dict(contract['fixed'])
        for field in ('http_client_pool_count','worker_ws_proof_sha256','api_routing','proxy_binary_sha256'):
            if field in case:fixed[field]=case[field]
        if data['result']=='pass':
            row=assess(data,case,{**contract,'candidate':candidate,'fixed':fixed})
        else:
            row={'label':case['label'],'protocol_and_render_integrity':'fail','render_slo_pass':False,
                'host_slo_pass':False,'diagnostic_conditional_queue_target_pass':False,'error':data.get('error'),
                'completed_checks':len(data['checks']),'cleanup':data['cleanup']}
        results.append({**row,'topology':case['topology']})
        fingerprints.append({k:data['provenance'][k] for k in ('backend_source_sha256','runner_source_sha256','frontend_build_sha256')})
        settings.append(data['services']['postgresql_settings'])
    assert all(v==fingerprints[0] for v in fingerprints),'Source/build changed during comparison'
    assert all(v==settings[0] for v in settings),'PG settings changed during comparison'
    outcomes={}
    for topology in contract['candidates']:
        rows=[r for r in results if r['topology']==topology]
        required_normal=contract.get('normal_runs_per_candidate',2)
        assert len(rows)==required_normal+1
        profiles=[r for r in rows if 'pool_metrics' in r]
        normal=[r for r in rows if not next(c['api_profiler'] for c in contract['ordered_cases'] if c['label']==r['label'])]
        outcomes[topology]={'behavior_pass':all(r['protocol_and_render_integrity']=='pass' for r in rows),
            'normal_latency_pass':len(normal)==required_normal and all(r['render_slo_pass'] and r['host_slo_pass'] for r in normal),
            'diagnostic_queue_pass':len(profiles)==1 and profiles[0]['diagnostic_conditional_queue_target_pass']}
    return {'provenance':fingerprints[0],'outcomes':outcomes,'runs':results,'artifact_sha256':artifacts,
        'ready_for_SQL7':False,'limits':['Topology comparison is not the final two/four-room SQL.6 cohort.',
            'Do not average percentiles or discard a slow/failed comparison run.',
            'Routing is declared per case; actual per-PID HTTP/WS allocation and extra edge resources remain observed.']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract',type=Path,required=True);parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report')
    contract=json.loads(args.contract.read_text())
    result={'date':contract['date'],'contract':contract,**evaluate(contract,args.contract.parent),
        'assessor_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'shared_assessor_sha256':hashlib.sha256(Path(__file__).with_name('assess_checkpoint_sql6.py').read_bytes()).hexdigest()}
    with args.report.open('x') as sink:json.dump(result,sink,indent=2);sink.write('\n')
    print(json.dumps(result['outcomes']))


if __name__=='__main__':main()
