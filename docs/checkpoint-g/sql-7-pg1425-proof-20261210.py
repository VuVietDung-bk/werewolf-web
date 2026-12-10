"""Renew actual source/policy-bound fault/browser/negative proof before a new cohort."""
import hashlib
import json
import os
from pathlib import Path
import socket
import sys

import psycopg

ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'docs/checkpoint-g'
sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'backend')]
from run_checkpoint_g_load import provenance
from checkpoint_g_execution import execute_logged,confirmed_success


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    before=provenance(True);prefix='sql-7-pg1425-proof-20261210'
    native=json.loads((OUT/'sql-7-canonical-policy-native-tests-v3-20261207.json').read_text())
    regress=json.loads((OUT/'sql-7-canonical-policy-regression-20261207.json').read_text())
    assert native['result']==regress['result']=='pass'
    assert native['provenance']['runner_source_sha256']==regress['provenance']['runner_source_sha256']==before['runner_source_sha256']
    validation=json.loads((OUT/'sql-7-pg1425-validation-20261210.json').read_text())
    assert validation['result']=='pass' and validation['source_unchanged'] and validation['provenance']==before
    assert validation['guard_counts']=={'tests':6,'failures':0,'errors':0,'skipped':0}
    assert validation['backend_counts']=={'tests':290,'failures':0,'errors':0,'skipped':0}
    manifest=json.loads((OUT/'sql-7-canonical-policy-final-manifest-20261207.json').read_text())
    assert all(sha(ROOT/name)==pin for name,pin in manifest['helpers_current_sha256'].items())
    fixture=json.loads((OUT/'sql-7-owned200-fixture-pg1425-20261210.json').read_text());binary=Path(fixture['nginx']['binary'])
    assert sha(binary)==fixture['nginx']['binary_sha256']
    assert fixture['postgresql_version']=='14.25 (Ubuntu 14.25-0ubuntu0.22.04.2)'
    assert validation['postgresql_runtime_version']==fixture['postgresql_version']
    for port in (8028,8029,4178,56380,*range(8031,8047)):
        with socket.socket() as p:assert p.connect_ex(('127.0.0.1',port))!=0
    with psycopg.connect('postgresql://nobody@127.0.0.1:55432/ma_soi_ux2',autocommit=True) as db:
        assert Path(db.execute('SHOW data_directory').fetchone()[0])==Path(fixture['postgres']['data'])
        assert db.execute("SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend' AND pid<>pg_backend_pid()").fetchone()[0]==0
    common=['--api-workers','8','--api-pool-size','20','--outbox-pool-size','1','--outbox-pool-overflow','0',
        '--api-routing','nginx','--nginx-bin',str(binary),'--websocket-routing','room-hash']
    recovery=OUT/(prefix+'-recovery.json')
    stages=[('recovery','check_checkpoint_workers.py',common+['--faults','--browser-faults']),
        ('browser','check_checkpoint_sql2_browser.py',common+['--extended','--ack-replies']),
        ('negative','check_checkpoint_expanded_topology_participation.py',['--api-workers','8','--api-pool-size','20',
            '--nginx-bin',str(binary),'--websocket-routing','room-hash','--proof-report',str(recovery)])]
    pins={name:sha(ROOT/'scripts'/name) for name in ('check_checkpoint_workers.py','check_checkpoint_faults.py',
        'check_checkpoint_fault_browser.py','check_checkpoint_sql2_browser.py','check_checkpoint_expanded_topology_participation.py')}
    with (OUT/(prefix+'-contract.json')).open('x') as f:json.dump({'date':'2026-12-07','provenance':before,'source_pins':pins,
        'websocket_routing':'room-hash','api_workers':8,'APIpool':[20,0],'outbox_pool':[1,0],
        'nginx_sha256':sha(binary),'stages':[r[0] for r in stages],
        'limits':['Source/policy/behavior proof only, not latency/capacity. No source/test edits during execution.']},f,indent=2);f.write('\n')
    rows=[]
    for label,script,options in stages:
        assert provenance(True)==before and all(sha(ROOT/'scripts'/name)==digest for name,digest in pins.items())
        target=OUT/(prefix+'-'+label+'.json')
        execution=execute_logged([sys.executable,str(ROOT/'scripts'/script),*options,'--report',str(target)],
            log=target.with_suffix('.txt'),status=target.with_name(target.stem+'-exit.json'),report_name=target.name,cwd=ROOT,
            env={**os.environ,'APP_ENV':'local','PYTHONPATH':str(ROOT/'backend')+':'+str(ROOT/'scripts'),
                'DATABASE_URL':'postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2'})
        assert confirmed_success(execution),'Proof stage failed: '+label
        result=json.loads(target.read_text());assert result['result']=='pass'
        if label=='browser':
            log=target.with_suffix('.txt').read_text()
            assert not any(marker in log for marker in ('Task exception was never retrieved','Future exception was never retrieved','Traceback (most recent call last)'))
        if label!='negative':
            assert result['provenance']==before and result['websocket_routing']=='room-hash'
            assert result['edge']['expected_config_sha256']==result['edge']['config_sha256']
        rows.append({'label':label,'file':target.name,'sha256':sha(target),'checks':len(result['checks']),'execution':execution})
    assert provenance(True)==before
    with (OUT/(prefix+'.json')).open('x') as f:json.dump({'result':'pass','provenance':before,'artifacts':rows,
        'matching_fault_proof':recovery.name,'matching_fault_proof_sha256':sha(recovery),'websocket_routing':'room-hash',
        'native_tests':'sql-7-canonical-policy-native-tests-v3-20261207.json','source_unchanged':True,'postgresql_runtime_version':fixture['postgresql_version'],'owned_fixture':'sql-7-owned200-fixture-pg1425-20261210.json','capacity_qualified':False},f,indent=2);f.write('\n')
    print(json.dumps({'result':'pass','stages':[{k:r[k] for k in ('label','checks')} for r in rows]}),flush=True)


if __name__=='__main__':main()
