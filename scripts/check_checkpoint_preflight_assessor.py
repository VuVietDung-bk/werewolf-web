"""Reject fabricated/mismatched generator admission using a closed real100report."""
import argparse,copy,hashlib,json,tempfile
from pathlib import Path

from checkpoint_g_preflight import generator_preflight,validate_generator_admission
from inspect_checkpoint_runner_resources import inspect


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',type=Path,required=True);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    if args.report.exists():p.error('Choose a new report')
    original=args.input.read_bytes();data=json.loads(original);c=inspect(args.input);services=data['services'];pool=services['pool_settings']['api']
    fixed={'http_transport_processes':services['HTTP_transport_processes'],'http_client_pool_count':data['runner_diagnostics']['http_client_pool_count'],
        'http_actor_routing':data['runner_diagnostics'].get('http_actor_routing','uuid-modulo'),'rate':5,'expected_pg_settings':services['postgresql_settings']}
    contract={'fixed':fixed,'candidate':{'api_workers':services['api_workers'],'api_pool_size':pool['size'],'api_pool_overflow':pool['max_overflow']},
        'provenance_before':data['provenance'],'ordered_cases':[{'rooms':4,'players_per_room':25}],'generator_preflight_report':'preflight.json'}
    pf=generator_preflight(data,c,next_rooms=4,next_players=25,next_rate=5);assert pf['ready']
    pf.update(reference='input.json',reference_SHA256=hashlib.sha256(original).hexdigest(),provenance=data['provenance'],
        preflight_helper_sha256=hashlib.sha256(Path(__file__).with_name('checkpoint_g_preflight.py').read_bytes()).hexdigest())
    checks=[]
    with tempfile.TemporaryDirectory(prefix='ma-soi-preflight-assessor-') as tmp:
        directory=Path(tmp);(directory/'input.json').write_bytes(original)
        def assess(value,record):
            encoded=json.dumps(record).encode();(directory/'preflight.json').write_bytes(encoded)
            value['generator_preflight_SHA256']=hashlib.sha256(encoded).hexdigest()
            return validate_generator_admission(value,directory)
        assert assess(copy.deepcopy(contract),copy.deepcopy(pf))['recomputed_from_raw']
        checks.append('accept original100/4pool data only after recomputing actualCPU/cadence/loop/queue and matching source/settings')
        mutations=[
            ('failedpreflight',lambda v,r:r.update(ready=False)),
            ('fabricatedCPUprojection',lambda v,r:r['projection'].update(parent_mean_cores=0)),
            ('falsecheckhiddenunderreadytrue',lambda v,r:r['checks'].update(parent_CPU_lt_0_80=False)),
            ('targetdimensions',lambda v,r:r['next_workload'].update(rooms=10)),
            ('changedpreflightimplementation',lambda v,r:r.update(preflight_helper_sha256='0'*64)),
            ('rawreferencepathescape',lambda v,r:r.update(reference='../outside.json')),
            ('rawreferencehash',lambda v,r:r.update(reference_SHA256='0'*64)),
            ('stalesource',lambda v,r:r['provenance'].update(backend_source_sha256='0'*64)),
            ('wrongrouting',lambda v,r:v['fixed'].update(http_actor_routing='balanced')),
            ('wrongprocessallocation',lambda v,r:v['fixed'].update(http_transport_processes=8)),
            ('unsafe250CPUprojection',lambda v,r:(v['ordered_cases'][0].update(rooms=10),v['fixed'].update(rate=12.5))),
        ]
        for label,mutate in mutations:
            value=copy.deepcopy(contract);record=copy.deepcopy(pf);mutate(value,record)
            try:assess(value,record)
            except (AssertionError,KeyError,ValueError,OSError):checks.append('reject '+label+' even with a refreshedpreflightJSONdigest')
            else:raise AssertionError('Accepted '+label)
        value=copy.deepcopy(contract);value.pop('generator_preflight_report')
        try:validate_generator_admission(value,directory)
        except AssertionError:checks.append('reject process-backedscale with missingpreflight')
        else:raise AssertionError('Missingpreflight accepted')
        value['fixed']['http_transport_processes']=0;assert validate_generator_admission(value,directory) is None
        checks.append('legacy0process contracts keep originalassessment semantics')
    assert args.input.read_bytes()==original;checks.append('originalclosedraw report remainsbyte-identical')
    result={'date':'2026-11-29','result':'pass','checks':checks,'input':args.input.name,'input_sha256':hashlib.sha256(original).hexdigest(),
        'helper_sha256':hashlib.sha256(Path(__file__).with_name('checkpoint_g_preflight.py').read_bytes()).hexdigest(),
        'assessor_sha256':hashlib.sha256(Path(__file__).with_name('assess_checkpoint_scale.py').read_bytes()).hexdigest(),
        'limits':['Read-only assessment guards, no newload or applicationcapacity approval. Original failed/successful cases remain unchanged.']}
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'result':'pass','checks':len(checks)}))


if __name__=='__main__':main()
