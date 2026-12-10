"""Persist child exit evidence before any offline report parsing can fail."""
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import time


def execute_logged(argv, *, log, status, report_name, env=None, cwd=None):
    assert not log.exists() and not status.exists()
    began = time.monotonic()
    with log.open('x') as output:
        process = subprocess.Popen(argv,cwd=cwd,env=env,stdout=output,stderr=subprocess.STDOUT)
        code = process.wait()
    record = {'state':'exited','pid':process.pid,'returncode':code,'report':report_name,
              'elapsed_seconds':round(time.monotonic()-began,3),
              'argv_sha256':hashlib.sha256(json.dumps(argv).encode()).hexdigest()}
    with status.open('x') as sink:
        json.dump(record,sink,indent=2)
        sink.write('\n')
        sink.flush()
        os.fsync(sink.fileno())
    return record


def confirmed_success(record):
    return record.get('state')=='exited' and type(record.get('returncode')) is int and record['returncode']==0


def validate_case_execution(directory, contract, case):
    """New formal cohorts require durable exit evidence; legacy scope is kept."""
    if not contract.get('require_execution_exit_zero'):
        return None
    assert directory is not None
    directory=Path(directory).resolve()
    report=contract['report_prefix']+case['label']+'.json'
    path=directory/(contract['report_prefix']+case['label']+'-exit.json')
    assert path.parent.resolve()==directory and not path.is_symlink()
    raw=path.read_bytes()
    evidence=json.loads(raw)
    assert confirmed_success(evidence), 'Missing observed child exit0'
    assert evidence['report']==report, 'Exit belongs to a different raw report'
    assert type(evidence['pid']) is int and evidence['pid']>1
    assert math.isfinite(evidence['elapsed_seconds']) and evidence['elapsed_seconds']>=case['duration_seconds']
    digest=evidence['argv_sha256']
    assert isinstance(digest,str) and len(digest)==64 and all(c in '0123456789abcdef' for c in digest)
    return {'file':path.name,'sha256':hashlib.sha256(raw).hexdigest(),
            'returncode':0,'pid':evidence['pid'],'elapsed_seconds':evidence['elapsed_seconds']}
