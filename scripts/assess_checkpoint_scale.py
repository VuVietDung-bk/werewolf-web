"""Assess a declared scale step against its prerequisites and unchanged gates."""
import argparse
import hashlib
import json
from pathlib import Path

from assess_checkpoint_sql6 import assess, assess_current_generator, assert_frozen_provenance


def require_generator_prerequisite(contract, prerequisite):
    if contract['fixed'].get('http_transport_processes', 0):
        assert prerequisite.get('generator_fidelity_gate_pass') is True, 'Previous checkpoint needs current-run generator review for every case'


def require_workload_prerequisite(contract,prerequisite):
    from checkpoint_g_workload import REALISTIC, STRESS
    current=contract['fixed'];previous=prerequisite['contract']['fixed']
    from checkpoint_g_policy import require_same_policies
    require_same_policies(current,previous)
    profile=current.get('workload_profile',STRESS)
    assert profile==previous.get('workload_profile',STRESS),'Workload profile changes need a fresh prerequisite'
    if profile==REALISTIC:
        assert current['chat_interval_seconds']==previous['chat_interval_seconds'],'Human cadence changes need a fresh prerequisite'
    for field,default in (('http_pool_max_connections',200),('http_pool_keepalive_connections',100)):
        assert current.get(field,default)==previous.get(field,default),'HTTP connection budget changes need a fresh prerequisite: '+field


def evaluate(contract,directory):
    from checkpoint_g_preflight import validate_generator_admission
    admission=validate_generator_admission(contract,directory)
    prerequisite_path=directory/contract['prerequisite_report']
    prerequisite=json.loads(prerequisite_path.read_text())
    assert prerequisite[contract['prerequisite_gate']] is True,'Previous checkpoint did not pass'
    require_generator_prerequisite(contract, prerequisite)
    require_workload_prerequisite(contract, prerequisite)
    assert contract['candidate']==prerequisite['contract']['candidate'],'Pool/worker configuration needs a fresh prerequisite'
    for field in ('page_size','metadata_mode','browser_samples','outbox_pool','runner_pool',
                  'http_keepalive_expiry_seconds','metadata_batch_ms','read_ack_batch_ms'):
        assert contract['fixed'][field]==prerequisite['contract']['fixed'][field],field
    assert contract['fixed'].get('http_client_pool_count',1)==prerequisite['contract']['fixed'].get('http_client_pool_count',1),'HTTP client topology needs a fresh prerequisite'
    assert contract['fixed'].get('http_transport_processes',0)==prerequisite['contract']['fixed'].get('http_transport_processes',0),'HTTP transport process topology needs a fresh prerequisite'
    assert contract['fixed'].get('http_actor_routing','uuid-modulo')==prerequisite['contract']['fixed'].get('http_actor_routing','uuid-modulo'),'HTTP actor routing needs a fresh prerequisite'
    for field in ('worker_ws_policy','worker_ws_proof_sha256','api_routing','proxy_binary_sha256'):
        assert contract['fixed'].get(field)==prerequisite['contract']['fixed'].get(field),'WS participation proof needs a fresh prerequisite'
    if 'provenance_before' in contract and 'provenance_before' in prerequisite['contract']:
        assert contract['provenance_before']['dependencies']==prerequisite['contract']['provenance_before']['dependencies'], 'Dependency changes need a fresh prerequisite'
        for key in ('python','cpu_affinity_count','configured_cgroup_limits','node_version'):
            assert contract['provenance_before'].get(key)==prerequisite['contract']['provenance_before'].get(key), 'Runtime/machine changes need a fresh prerequisite: '+key
    fingerprints=[];settings=[];results=[]
    artifacts={prerequisite_path.name:hashlib.sha256(prerequisite_path.read_bytes()).hexdigest()}
    if admission:artifacts.update(admission['artifact_sha256'])
    for case in contract['ordered_cases']:
        path=directory/(contract['report_prefix']+case['label']+'.json')
        data=json.loads(path.read_text());artifacts[path.name]=hashlib.sha256(path.read_bytes()).hexdigest()
        assert_frozen_provenance(contract, data['provenance'])
        if data['result']=='pass':
            row=assess(data,case,contract,directory=directory)
            row['generator_fidelity']=assess_current_generator(data,case,contract,path)
            artifacts.update(row['HTTP_transport_validation'].get('raw_sidecar_sha256',{}))
            if row.get('execution_evidence'):
                artifacts[row['execution_evidence']['file']]=row['execution_evidence']['sha256']
        else:row={'label':case['label'],'api_profiler':case['api_profiler'],
            'protocol_and_render_integrity':'fail','render_slo_pass':False,'host_slo_pass':False,
            'diagnostic_conditional_queue_target_pass':False,'error':data.get('error'),
            'generator_fidelity':{'ready':False,'checks':{'complete_protocol':False}},
            'completed_checks':len(data['checks']),'cleanup':data['cleanup']}
        results.append(row)
        fingerprints.append({k:data['provenance'][k] for k in ('backend_source_sha256','runner_source_sha256','frontend_build_sha256')})
        settings.append(data['services']['postgresql_settings'])
    assert all(value==fingerprints[0] for value in fingerprints),'Scale-step source/build changed'
    assert all(value==settings[0] for value in settings),'Scale-step PG settings changed'
    assert fingerprints[0]==prerequisite['provenance'],'Configuration/source changes require a fresh prerequisite'
    normal=[r for r in results if not r['api_profiler']];profiles=[r for r in results if r['api_profiler']]
    assert normal and profiles,'Declare both normal and diagnostic evidence for this step'
    behavior=all(r['protocol_and_render_integrity']=='pass' for r in results)
    latency=all(r['render_slo_pass'] and r['host_slo_pass'] for r in normal)
    queue=all(r['diagnostic_conditional_queue_target_pass'] for r in profiles)
    fidelity=all(r['generator_fidelity']['ready'] for r in results)
    return {'step':contract['step'],'behavior_result':'pass' if behavior else 'fail',
        'normal_run_latency_gate_pass':latency,'diagnostic_queue_gate_pass':queue,
        'generator_fidelity_gate_pass':fidelity,
        'ready_for_next_level':behavior and latency and queue and fidelity,'g5_full_acceptance':False,
        'provenance':fingerprints[0],'runs':results,'artifact_sha256':artifacts,'generator_admission':admission,
        'limits':['Every declared run retained; percentile distributions remain per run, not averaged.',
            'This stage alone is not500-player acceptance or proof of real-device/pilot readiness.',
            'Normal latency and conditional queue diagnostic are independent gates.',
            'Process-backed runs must independently pass current-dimension generator checks for BOTH normal and profiled cases, in addition to prior admission.']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract',type=Path,required=True);parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report; preserve previous failures')
    contract=json.loads(args.contract.read_text())
    result={'date':contract['date'],'contract':contract,**evaluate(contract,args.contract.parent),
        'assessor_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'shared_assessor_sha256':hashlib.sha256(Path(__file__).with_name('assess_checkpoint_sql6.py').read_bytes()).hexdigest()}
    with args.report.open('x') as sink:json.dump(result,sink,indent=2);sink.write('\n')
    print(json.dumps({k:result[k] for k in ('step','behavior_result','normal_run_latency_gate_pass','diagnostic_queue_gate_pass','ready_for_next_level')}))


if __name__=='__main__':main()
