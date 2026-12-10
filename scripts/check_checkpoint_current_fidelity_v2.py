"""Own-run generator checks must reject numerically green but underdriven pairs."""
import argparse,copy,hashlib,json
from pathlib import Path
import assess_checkpoint_scale as scale
import inspect_checkpoint_runner_resources as inspector
from assess_checkpoint_sql6 import assess_current_generator


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--contract',type=Path,required=True);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    assert not args.report.exists();directory=args.contract.parent;contract=json.loads(args.contract.read_text())
    cases=contract['ordered_cases'];raws={c['label']:directory/(contract['report_prefix']+c['label']+'.json') for c in cases}
    digests={name:hashlib.sha256(path.read_bytes()).hexdigest() for name,path in raws.items()}
    original_inspect=inspector.inspect;original_assess=scale.assess;checks=[]
    actual=scale.evaluate(contract,directory);assert actual['ready_for_next_level'] and actual['generator_fidelity_gate_pass']
    checks.append('closed real50pair passes unchanged numeric/raw/proof checks AND current-generator fidelity forbothmodes')
    for flag in (None,False):
        prerequisite={} if flag is None else {'generator_fidelity_gate_pass':flag}
        try:scale.require_generator_prerequisite(contract,prerequisite)
        except AssertionError:checks.append('reject prerequisite current-generator flag '+str(flag))
        else:raise AssertionError('Old or failed generator prerequisite accepted')
    legacy_contract=copy.deepcopy(contract);legacy_contract['fixed']['http_transport_processes']=0
    scale.require_generator_prerequisite(legacy_contract,{})
    checks.append('legacy native prerequisite does not acquire new process-backed requirements')
    old_numeric=copy.deepcopy(contract);old_numeric['prerequisite_report']='sql-6-metadata-badges-20261129-assessment.json'
    try:scale.evaluate(old_numeric,directory)
    except AssertionError as error:assert 'current-run generator review' in str(error)
    else:raise AssertionError('Borrowed old numeric-only prerequisite')
    checks.append('whole evaluator rejects numeric-only old prerequisite until read-only raw re-review')

    case=next(c for c in cases if not c['api_profiler']);path=raws[case['label']];data=json.loads(path.read_text());base=original_inspect(path)
    first_child=next(iter(base['HTTP_transport_processes']));first_loop=next(iter(base['HTTP_child_loop_lag']))
    mutations=[
        ('parentCPU',lambda c:c['measured_steady_burst'].update(parent_mean_cores=.81)),
        ('childCPU',lambda c:c['HTTP_transport_processes'][first_child].update(mean_cores=.81)),
        ('missingchild',lambda c:c['HTTP_transport_processes'].pop(first_child)),
        ('parentloop',lambda c:c['runner_event_loop_lag'].update(p95_ms=51)),
        ('childloop',lambda c:c['HTTP_child_loop_lag'][first_loop].update(p95_ms=51)),
        ('clientqueue',lambda c:c['client_pool_wait_blocked'].update(n=1,p95_ms=51)),
        ('coverage',lambda c:c['measured_steady_burst'].update(HTTP_all_children_observed_seconds=0)),
    ]
    try:
        for label,mutate in mutations:
            c=copy.deepcopy(base);mutate(c);inspector.inspect=lambda _path,value=c:copy.deepcopy(value)
            result=assess_current_generator(data,case,contract,path);assert not result['ready'],label
            checks.append('reject own-run '+label+' even though prior admission passed')
        inspector.inspect=original_inspect
        for label,mutate in [('cadence',lambda d:d['workload']['background']['launch_schedule_lag'].update(p99_ms=1e6)),
                ('burstspan',lambda d:d['workload']['burst'].update(launch_span_seconds=1.26)),
                ('missingprotocol',lambda d:d.update(checks=[]))]:
            d=copy.deepcopy(data);mutate(d);result=assess_current_generator(d,case,contract,path);assert not result['ready'],label
            checks.append('reject own-run '+label)
        # Counterfactual numeric results are deliberately injected in this
        # selfcheck only. The unchanged raw reports are never made "green".
        def numerically_green(_data,current,*args,**kwargs):
            return {'label':current['label'],'api_profiler':current['api_profiler'],'protocol_and_render_integrity':'pass',
                'render_slo_pass':True,'host_slo_pass':True,'diagnostic_conditional_queue_target_pass':True,
                'HTTP_transport_validation':{'raw_sidecar_sha256':{}}}
        scale.assess=numerically_green
        for failed_mode in ('normal','profiled'):
            def capacity_for(target):
                c=original_inspect(target)
                if target.name.endswith('-'+failed_mode+'.json'):c['client_pool_wait_blocked'].update(n=1,p95_ms=51)
                return c
            inspector.inspect=capacity_for;result=scale.evaluate(contract,directory)
            assert result['behavior_result']=='pass' and result['normal_run_latency_gate_pass'] and result['diagnostic_queue_gate_pass']
            assert not result['generator_fidelity_gate_pass'] and not result['ready_for_next_level']
            checks.append('reject numerically greenpair when '+failed_mode+' own generator fails; cannot borrowothermode orprioradmission')
        inspector.inspect=original_inspect;scale.assess=original_assess
        assert not assess_current_generator({'result':'fail'},case,contract,Path('/missing'))['ready']
        checks.append('incomplete run rejects without inventing resourcezeroes')
        legacy=copy.deepcopy(contract);legacy['fixed']['http_transport_processes']=0
        assert assess_current_generator({'result':'pass'},case,legacy,Path('/missing'))=={
            'required':False,'ready':True,'limits':['Legacy native-transport assessment unchanged.']}
        checks.append('native legacy0 assessment retains originalsemantics')
    finally:
        inspector.inspect=original_inspect;scale.assess=original_assess
    assert digests=={name:hashlib.sha256(path.read_bytes()).hexdigest() for name,path in raws.items()}
    checks.append('both originalclosedraw reports remainbyte-identical')
    with args.report.open('x') as f:json.dump({'date':'2026-11-29','result':'pass','checks':checks,'raw_sha256':digests,
        'assessor_sha256':{name:hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in ('assess_checkpoint_scale.py','assess_checkpoint_sql6.py')},
        'test_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'capacity_qualified':False},f,indent=2);f.write('\n')
    print(json.dumps({'result':'pass','checks':len(checks)}))


if __name__=='__main__':main()
