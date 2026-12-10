"""Formal assessments reject missing/nonzero exits even with healthy real raw."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

from assess_checkpoint_sql6 import assess
from checkpoint_g_execution import validate_case_execution

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'docs/checkpoint-g'


def rejected(call):
    try:
        call()
    except (AssertionError,FileNotFoundError,ValueError):
        return
    raise AssertionError('Unconfirmed execution accepted')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    assert not args.report.exists()
    c=copy.deepcopy(json.loads((OUT/'sql-7-pg1425-diagnostic-20261210-normal100-contract.json').read_text()))
    case=next(v for v in c['ordered_cases'] if v['label']=='normal')
    raw_path=OUT/(c['report_prefix']+'normal.json')
    data=json.loads(raw_path.read_text())
    status=OUT/(c['report_prefix']+'normal-exit.json')
    before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (raw_path,status)}
    c['require_execution_exit_zero']=True
    checks=[]
    result=assess(data,case,c,directory=OUT)
    assert result['execution_evidence']['returncode']==0
    assert result['execution_evidence']['sha256']==before[status.name]
    checks.append('full assessment accepts actual normal2 exit0 bound to its case and records exit-artifact SHA')
    original=json.loads(status.read_text())
    with tempfile.TemporaryDirectory(prefix='ma-soi-execution-gate-') as directory:
        directory=Path(directory)
        for ref in data['runner_diagnostics']['http_transport_profiles']:
            shutil.copyfile(OUT/ref['file'],directory/ref['file'])
        rejected(lambda:assess(data,case,c,directory=directory))
        checks.append('full assessment rejects missing exit despite complete healthy raw and8valid sidecars')
        path=directory/status.name
        bad={**original,'returncode':7}
        path.write_text(json.dumps(bad))
        rejected(lambda:assess(data,case,c,directory=directory))
        checks.append('full assessment rejects actual case context with exit7 despite green raw')
        for label,fields in [
            ('unknown exit',{'returncode':None}),('boolean false',{'returncode':False}),
            ('running process',{'state':'running'}),('wrong report',{'report':'another.json'}),
            ('invalid PID',{'pid':0}),('too short',{'elapsed_seconds':1}),
            ('bad argv digest',{'argv_sha256':'not-a-digest'}),
        ]:
            path.write_text(json.dumps({**original,**fields}))
            rejected(lambda:validate_case_execution(directory,c,case))
            checks.append('reject '+label+' in formal exit evidence')
        path.unlink()
        other=directory/'owned-other.json'
        other.write_text(json.dumps(original))
        path.symlink_to(other)
        rejected(lambda:validate_case_execution(directory,c,case))
        checks.append('reject symlinked exit artifact')
    assert validate_case_execution(None,{},case) is None
    checks.append('legacy contracts keep their historical scope, new required policy is explicit')
    assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (raw_path,status)}
    checks.append('actual raw and observed-exit artifacts remain byte-identical')
    from run_checkpoint_g_load import provenance
    report={'result':'pass','checks':checks,'provenance':provenance(True),'original_artifact_sha256':before,
        'sources_sha256':{name:hashlib.sha256((ROOT/'scripts'/name).read_bytes()).hexdigest() for name in
            ('checkpoint_g_execution.py','assess_checkpoint_sql6.py','assess_checkpoint_scale.py','check_checkpoint_execution_gate.py')},
        'guard_controller_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'actual_case_input':'PG14.25 current normal100,241db6/SDK8fb1/API8x20; original guard logic unchanged, only artifact binding/path/metadata adapted',
        'limits':['Offline formal-gate regression; no measured workload, API, DB, UI or numeric threshold changed.']}
    with args.report.open('x') as sink:
        json.dump(report,sink,indent=2)
        sink.write('\n')
    print(json.dumps({'result':'pass','checks':len(checks)}))


if __name__=='__main__':
    main()
