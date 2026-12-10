"""Current-source smoke/100 diagnostics with explicit SDK policy, no capacity promotion."""
import argparse
import copy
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
from assess_checkpoint_sql6 import assess,assess_current_generator,assert_frozen_provenance

STAGES=('normal100',)
BASE='sql-7-pg1425-diagnostic-20261210'


def read(name):return json.loads((OUT/name).read_text())


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        while chunk:=f.read(1024*1024):h.update(chunk)
    return h.hexdigest()


def save(name,data):
    with (OUT/name).open('x') as f:json.dump(data,f,indent=2);f.write('\n')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--stage',choices=STAGES,required=True);args=p.parse_args()
    index=STAGES.index(args.stage);prefix=BASE+'-'+args.stage;current=provenance(True)
    proof=read('sql-7-pg1425-proof-20261210.json')
    assert proof['result']=='pass' and proof['provenance']==current and proof['source_unchanged']
    assert proof['websocket_routing']=='room-hash'
    if index:
        previous=read(BASE+'-'+STAGES[index-1]+'-assessment.json')
        assert previous['provenance']==current and previous['required_gate_pass']
        assert confirmed_success(read(BASE+'-'+STAGES[index-1]+'-controller-exit.json'))
    fixture=read('sql-7-owned200-fixture-pg1425-20261210.json');binary=Path(fixture['nginx']['binary'])
    assert sha(binary)==fixture['nginx']['binary_sha256']
    for port in (8028,8029,4178,56380,*range(8031,8047)):
        with socket.socket() as probe:assert probe.connect_ex(('127.0.0.1',port))!=0
    with psycopg.connect('postgresql://nobody@127.0.0.1:55432/ma_soi_ux2',autocommit=True) as db:
        assert Path(db.execute('SHOW data_directory').fetchone()[0])==Path(fixture['postgres']['data'])
        assert db.execute("SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend' AND pid<>pg_backend_pid()").fetchone()[0]==0
    rooms,players,seconds=4,25,180
    from datetime import datetime,timezone
    assert datetime.now(timezone.utc).timestamp()+seconds+180 < datetime(2026,12,10,8,30,34,tzinfo=timezone.utc).timestamp(),'Timebox: do not start a case that cannot finish safely'
    profiled=False;case={'label':'profiled' if profiled else 'normal','rooms':rooms,
        'players_per_room':players,'duration_seconds':seconds,'burst':0,'api_profiler':profiled}
    base=read('sql-7-parent-gc-profiler250-20261205-contract.json')
    contract={key:copy.deepcopy(base[key]) for key in ('candidate','fixed','normal_run_gates','diagnostic_queue_p95_target_ms')}
    contract['fixed'].update(websocket_routing='room-hash',runner_event_loop='uvloop',
        proxy_binary_sha256=sha(binary),worker_ws_proof_sha256=proof['matching_fault_proof_sha256'])
    contract['candidate'].update(api_workers=8,api_pool_size=20)
    contract['fixed']['expected_pg_version']=fixture['postgresql_version']
    assert proof['postgresql_runtime_version']==fixture['postgresql_version']
    assert contract['candidate']=={'api_workers':8,'api_pool_size':20,'api_pool_overflow':0,'api_timeout_seconds':30,'aggregate_api_pool_ceiling':160}
    assert contract['normal_run_gates']=={'every_run_render_p99_max_ms':2000,'every_run_host_p95_max_ms':500,
        'missing_or_wrong_sources':0,'HTTP_transport_or_page_errors':0} and contract['diagnostic_queue_p95_target_ms']==50
    contract.update(date='2026-12-10',step='SQL.7.R21-PG1425-'+args.stage,provenance_before=current,
        report_prefix=prefix+'-',ordered_cases=[case],require_execution_exit_zero=True,
        controller_sha256=sha(Path(__file__)),assessor_sha256=sha(ROOT/'scripts/assess_checkpoint_sql6.py'),
        preflight_helper_sha256=sha(ROOT/'scripts/checkpoint_g_preflight.py'),
        load_case_helper_sha256=sha(ROOT/'scripts/checkpoint_g_execution.py'),
        proof_summary='sql-7-pg1425-proof-20261210.json',proof_summary_sha256=sha(OUT/'sql-7-pg1425-proof-20261210.json'),
        owned_fixture='sql-7-owned200-fixture-pg1425-20261210.json',owned_fixture_sha256=sha(OUT/'sql-7-owned200-fixture-pg1425-20261210.json'),
        retention_preflight=base['retention_preflight'],
        limits=['Smoke/100diagnostic only; no qualification or250/500 promotion from these runs.',
            'Explicit canonical room-hash/parentuvloop, stdlibHTTPchildren. No runtime config/loop adapter.',
            'Same human25s/player, fixed API8x20/HTTP800/PG200; all numerical/fidelity/raw/exit gates retained.',
            'Normal latency and profiler conditional DBqueue are independent; profiler render is not the normalSLO.'])
    save(prefix+'-contract.json',contract)
    target=OUT/(prefix+'-'+case['label']+'.json');assert not target.exists()
    proof_path=OUT/proof['matching_fault_proof'];assert sha(proof_path)==proof['matching_fault_proof_sha256']
    options=['--rooms',str(rooms),'--players',str(players),'--duration',str(seconds),'--workload-profile','realistic-v1',
        '--chat-interval-seconds','25','--page-size','30','--ui-workload','--metadata-mode','snapshot','--browser-samples','2',
        '--api-workers','8','--api-pool-size','20','--api-pool-overflow','0','--outbox-pool-size','1','--outbox-pool-overflow','0',
        '--runner-pool-size','1','--runner-pool-overflow','0','--http-client-pools','20','--http-transport-processes','8',
        '--http-actor-routing','balanced','--http-max-connections','800','--http-max-keepalive-connections','400',
        '--worker-ws-policy','observed','--worker-ws-proof',str(proof_path),'--api-routing','nginx','--nginx-bin',str(binary),
        '--websocket-routing','room-hash','--runner-event-loop','uvloop','--resource-sampling','--report',str(target)]
    if profiled:options.append('--diagnostics')
    execution=execute_logged([sys.executable,str(ROOT/'scripts/run_checkpoint_g_load.py'),*options],
        log=OUT/(prefix+'-runner.txt'),status=target.with_name(target.stem+'-exit.json'),report_name=target.name,cwd=ROOT,
        env={**os.environ,'APP_ENV':'local','PYTHONPATH':str(ROOT/'backend')+':'+str(ROOT/'scripts'),
            'DATABASE_URL':'postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2'})
    assert provenance(True)==current and sha(Path(__file__))==contract['controller_sha256']
    assert sha(ROOT/'scripts/assess_checkpoint_sql6.py')==contract['assessor_sha256']
    result={'date':'2026-12-07','stage':args.stage,'provenance':current,'execution':execution,'capacity_qualified':False,'limits':contract['limits']}
    if target.exists():
        raw=read(target.name);assert_frozen_provenance(contract,raw['provenance'])
        result.update(protocol_result=raw['result'],checks=len(raw['checks']),cleanup=raw['cleanup'],raw_sha256=sha(target),error=raw.get('error'))
        if raw['result']=='pass' and confirmed_success(execution):
            result.update(assessment=assess(raw,case,contract,directory=OUT),
                generator=assess_current_generator(raw,case,contract,target))
    a=result.get('assessment',{})
    result['required_gate_pass']=bool(result.get('protocol_result')=='pass' and confirmed_success(execution)
        and result.get('generator',{}).get('ready') and (a.get('diagnostic_conditional_queue_target_pass') if profiled
            else a.get('render_slo_pass') and a.get('host_slo_pass')))
    save(prefix+'-assessment.json',result)
    print(json.dumps({'stage':args.stage,'protocol':result.get('protocol_result'),'checks':result.get('checks'),
        'required_gate_pass':result['required_gate_pass'],'render':a.get('render'),'host':a.get('host'),
        'queue':a.get('pool_metrics',{}).get('blocked_queue_get')}),flush=True)


if __name__=='__main__':main()
