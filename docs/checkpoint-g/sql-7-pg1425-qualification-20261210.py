"""Fresh SQL.7 qualification with recorded execution and immediate gates.

Never retries a case, replaces failed raw, changes workload or advances on
diagnostic eligibility alone. G.5 completion still requires the final audit.
"""
import argparse
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import socket
import psycopg
import sys

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'docs/checkpoint-g'
sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'backend')]
from run_checkpoint_g_load import provenance
from checkpoint_g_execution import validate_case_execution
from checkpoint_g_preflight import generator_preflight
from inspect_checkpoint_runner_resources import inspect,MAX_SELECTED_BLOCK_BYTES

PYTHON=str(ROOT/'.venv/bin/python')
ENV={**os.environ,'APP_ENV':'local','PYTHONPATH':str(ROOT/'backend')+':'+str(ROOT/'scripts'),
     'DATABASE_URL':'postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2'}


def read(name):
    return json.loads((OUT/name).read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(name,data):
    with (OUT/name).open('x') as sink:
        json.dump(data,sink,indent=2)
        sink.write('\n')


def progress(code,task,detail,report):
    p=ROOT/'CHECKLIST.md'
    s=p.read_text()
    row=f'| - [x] | {code} | {task} | [{detail}](docs/checkpoint-g/{report}) |'
    pattern=r'(?m)^\| - \[[ x]\] \| '+re.escape(code)+r' \|.*$'
    if re.search(pattern,s):
        s=re.sub(pattern,lambda _:row,s)
    else:
        matches=list(re.finditer(r'(?m)^\| - \[[ x]\] \| SQL\.7\.R13(?:-[A-Za-z0-9]+)* \|.*$',s))
        assert matches
        index=matches[-1].end()+1
        s=s[:index]+row+'\n'+s[index:]
    p.write_text(s)
    with (OUT/'sql-7-pg1425-qualification-progress-20261210.md').open('a') as sink:
        sink.write(f'\n{code}: {task}. {detail}. [Report]({report}).\n')


def contract_for(prefix,cases,step):
    c=copy.deepcopy(BASE)
    c.update(report_prefix=prefix,ordered_cases=cases,step=step)
    return c


def idle_fixture():
    fixture=read('sql-7-owned200-fixture-pg1425-20261210.json')
    assert sha(OUT/'sql-7-owned200-fixture-pg1425-20261210.json')==BASE['owned_fixture_sha256']
    for port in (8028,8029,4178,56380,*range(8031,8047)):
        with socket.socket() as probe:assert probe.connect_ex(('127.0.0.1',port))!=0
    with psycopg.connect('postgresql://nobody@127.0.0.1:55432/postgres',autocommit=True) as db:
        assert Path(db.execute('SHOW data_directory').fetchone()[0])==Path(fixture['postgres']['data'])
        assert db.execute("SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend' AND pid<>pg_backend_pid()").fetchone()[0]==0


def run_case(c,case):
    from datetime import datetime,timezone
    deadline=datetime(2026,12,10,8,30,34,tzinfo=timezone.utc).timestamp()
    remaining=deadline-datetime.now(timezone.utc).timestamp()
    if remaining<case['duration_seconds']+60+120:
        name=c['report_prefix']+case['label']+'-timebox-stop.json'
        save(name,{'result':'stopped_before_case_for_user_timebox','remaining_seconds':remaining,
            'required_measurement_seconds':case['duration_seconds'],'cleanup_and_report_reserve_seconds':180,
            'deadline_UTC':'2026-12-10T08:30:34+00:00','measured_child_started':False,'capacity_qualified':False})
        progress('SQL.7.R21-TIMEBOX','Dừng mở lượt mới theo giới hạn29giờ','Không đủ thời gian đo+cleanup+báo cáo; không nghiệm thu thay',name)
        raise SystemExit(0)
    idle_fixture()
    assert sha(Path(__file__))==BASE['controller_sha256']
    assert sha(CASE_HELPER)==BASE['load_case_helper_sha256']
    result=LOADER.run_case(c,case,PROOF,BINARY)
    assert sha(Path(__file__))==BASE['controller_sha256'] and sha(CASE_HELPER)==BASE['load_case_helper_sha256']
    if result['returncode']!=0 or result['result']!='pass':
        save(c['report_prefix']+case['label']+'-execution-stop.json',{
            'state':'stopped','case':case,'raw':result['raw'],'returncode':result['returncode'],
            'error':result.get('error'),'higher_load_started':False,
            'limits':['Raw and execution evidence retained; no retry, numeric acceptance or higher stage.']})
        raise SystemExit('Case execution/protocol failed; preserve artifacts and stop')
    a=result.get('assessment',{})
    gate=result.get('generator',{}).get('ready') and (
        a.get('diagnostic_conditional_queue_target_pass') if case['api_profiler'] else
        a.get('render_slo_pass') and a.get('host_slo_pass'))
    if not gate:
        name=c['report_prefix']+case['label']+'-numeric-stop.json'
        save(name,{'state':'stopped_at_failed_gate','case':case,'raw':result['raw'],
            'generator':result.get('generator'),
            'render_slo_pass':a.get('render_slo_pass'),'host_slo_pass':a.get('host_slo_pass'),
            'queue_gate':a.get('diagnostic_conditional_queue_target_pass'),
            'higher_load_started':False,'limits':['No retry, no next declared case or level after this failed gate.']})
        progress('SQL.7.R21-PG-QSTOP','Qualification đã dừng','Gate chưa đạt; giữ raw, không tăng tải',name)
        raise SystemExit('Numeric/fidelity gate failed; preserve raw and stop')
    return result


def assess_contract(name,script,code,task):
    assert provenance(True)==BASE['provenance_before']
    output=name.replace('-contract.json','-assessment.json')
    assert not (OUT/output).exists()
    with (OUT/output.replace('.json','-runner.txt')).open('x') as log:
        rc=subprocess.run([PYTHON,'scripts/'+script,'--contract',str(OUT/name),'--report',str(OUT/output)],
                          cwd=ROOT,env=ENV,stdout=log,stderr=subprocess.STDOUT).returncode
    if rc or not (OUT/output).exists():
        raise SystemExit('Offline assessment failed; keep artifacts, no higher load')
    result=read(output)
    key='ready_for_SQL7' if 'ready_for_SQL7' in result else 'ready_for_next_level'
    detail=f'{key}={result[key]}; '+('đủ gate của bước này' if result[key] else 'chưa đạt; không tăng tải')
    progress(code,task,detail,output)
    print(json.dumps({'stage':code,key:result[key]}),flush=True)
    return result,output


def admission(reference,reference_contract,rooms,rate,label):
    data=read(reference)
    case=next(case for case in reference_contract['ordered_cases']
              if reference_contract['report_prefix']+case['label']+'.json'==reference)
    context={**reference_contract,'require_execution_exit_zero':True}
    execution=validate_case_execution(OUT,context,case)
    assert data['provenance']==BASE['provenance_before']
    capacity=inspect(OUT/reference)
    result=generator_preflight(data,capacity,next_rooms=rooms,next_players=25,next_rate=rate)
    result.update(reference=reference,reference_SHA256=sha(OUT/reference),provenance=data['provenance'],
        preflight_helper_sha256=sha(ROOT/'scripts/checkpoint_g_preflight.py'),
        resource_inspector_sha256=sha(ROOT/'scripts/inspect_checkpoint_runner_resources.py'),
        reference_execution_evidence=execution)
    name=f'sql-7-pg1425-qualified-{label}-preflight-20261210.json'
    save(name,result)
    print(json.dumps({'admission':label,'ready':result['ready'],'checks':result['checks']}),flush=True)
    return result,name


def main():
    global BASE,LOADER,CASE_HELPER,PROOF,BINARY
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--validate-only',action='store_true');args=parser.parse_args()
    current=provenance(True)
    validation=read('sql-7-pg1425-validation-20261210.json')
    assert validation['result']=='pass' and validation['source_unchanged'] and validation['provenance']==current
    assert validation['guard_counts']=={'tests':6,'failures':0,'errors':0,'skipped':0}
    assert validation['backend_counts']=={'tests':290,'failures':0,'errors':0,'skipped':0}
    from checkpoint_g_execution import confirmed_success
    diagnostic=read('sql-7-pg1425-diagnostic-20261210-normal100-assessment.json')
    assert diagnostic['provenance']==current and diagnostic['required_gate_pass']
    assert confirmed_success(diagnostic['execution'])
    assert sha(OUT/diagnostic['execution']['report'])==diagnostic['raw_sha256']
    assert confirmed_success(read('sql-7-pg1425-diagnostic-20261210-controller-exit.json'))
    tested=read('sql-7-pg1425-required-exit-gate-tests-20261210.json')
    assert tested['result']=='pass' and tested['provenance']==current
    assert tested['guard_controller_sha256']==sha(OUT/'sql-7-pg1425-check-exit-gate-20261210.py')
    assert confirmed_success(read('sql-7-pg1425-required-exit-gate-tests-20261210-exit.json'))
    for name,digest in tested['sources_sha256'].items():
        assert sha(ROOT/'scripts'/name)==digest
    proof=read('sql-7-pg1425-proof-20261210.json')
    assert proof['result']=='pass' and proof['provenance']==current and proof['source_unchanged']
    PROOF=OUT/proof['matching_fault_proof']
    BINARY=read('sql-7-owned200-fixture-pg1425-20261210.json')['nginx']['binary']
    selection={'contract':read('sql-7-pg1425-diagnostic-20261210-normal100-contract.json'),
        'normal_reference':'sql-7-pg1425-diagnostic-20261210-normal100-normal.json'}
    BASE=copy.deepcopy(selection['contract'])
    BASE['date']='2026-12-10'
    fixture=read('sql-7-owned200-fixture-pg1425-20261210.json')
    assert BASE['fixed']['expected_pg_version']==fixture['postgresql_version']==validation['postgresql_runtime_version']==proof['postgresql_runtime_version']
    assert fixture['postgresql_version']=='14.25 (Ubuntu 14.25-0ubuntu0.22.04.2)'
    BASE['limits']=['Fresh qualification, not diagnostics or a production4CPU/pilot claim.',
        'Source/policy/resources/cadence remain frozen; every raw, cost, fidelity, queue, SLO and execution gate retained.',
        'Every declared failed run retained; stop before any higher load and require the final completion audit.']
    BASE.pop('ordered_cases',None)
    BASE.pop('report_prefix',None)
    CASE_HELPER=OUT/'sql-7-canonical-load-case-20261207.py'
    spec=importlib.util.spec_from_file_location('fresh_cost_case_loader',CASE_HELPER)
    LOADER=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(LOADER)
    LOADER.ENV=ENV
    BASE.update(require_execution_exit_zero=True,preflight_helper_sha256=sha(ROOT/'scripts/checkpoint_g_preflight.py'),controller_sha256=sha(Path(__file__)),
        load_case_helper_sha256=sha(CASE_HELPER),
        offline_helper_sha256={name:sha(ROOT/'scripts'/name) for name in
          ('checkpoint_g_execution.py','inspect_checkpoint_runner_resources.py','assess_checkpoint_sql6.py',
           'assess_checkpoint_scale.py','checkpoint_g_preflight.py')},
        assessor_sha256={name:sha(ROOT/'scripts'/name) for name in ('assess_checkpoint_sql6.py','assess_checkpoint_scale.py')})
    assert sha(PROOF)==BASE['fixed']['worker_ws_proof_sha256']
    assert sha(Path(BINARY))==BASE['fixed']['proxy_binary_sha256']
    if args.validate_only:
        idle_fixture()
        assert BASE['candidate']=={'api_workers':8,'api_pool_size':20,'api_pool_overflow':0,'api_timeout_seconds':30,'aggregate_api_pool_ceiling':160}
        assert BASE['normal_run_gates']=={'every_run_render_p99_max_ms':2000,'every_run_host_p95_max_ms':500,'missing_or_wrong_sources':0,'HTTP_transport_or_page_errors':0}
        assert BASE['diagnostic_queue_p95_target_ms']==50
        save('sql-7-pg1425-qualification-prelaunch-20261210.json',{'result':'prelaunch_pass',
            'provenance':current,'candidate':BASE['candidate'],'controller_sha256':sha(Path(__file__)),
            'case_helper_sha256':sha(CASE_HELPER),'normal_run_gates':BASE['normal_run_gates'],
            'queue_P95_max_ms':50,'require_execution_exit_zero':True,
            'current_diagnostic_SHA256':sha(OUT/'sql-7-pg1425-diagnostic-20261210-normal100-assessment.json'),
            'actual_exit_guard_tests':len(tested['checks']),
            'no_services_started':True,'capacity_qualified':False})
        print(json.dumps({'result':'prelaunch_pass','candidate':BASE['candidate'],'no_services_started':True}),flush=True)
        return
    save('sql-7-pg1425-qualification-controller-contract-20261210.json',{
        'base':BASE,'current_diagnostic_sha256':sha(OUT/'sql-7-pg1425-diagnostic-20261210-normal100-assessment.json'),
        'current_diagnostic_exit_sha256':sha(OUT/'sql-7-pg1425-diagnostic-20261210-controller-exit.json'),
        'execution_gate_tests_sha256':sha(OUT/'sql-7-pg1425-required-exit-gate-tests-20261210.json'),
        'stages':['six70sprerequisites','50pair120s','100pair180s','250pair300s','500pair600s','500normalrepeat600s'],
        'limits':['Advance only on immediate gate, source/config identity, execution, own generator and raw completeness.',
                  'Numeric failures stop increasing load. Full G.5/SQL.7 closure requires separate requirements audit.']})
    cases=[{'label':f'{rooms}rooms-{mode}','rooms':rooms,'players_per_room':players,'duration_seconds':70,
            'burst':0,'api_profiler':mode=='profiled'}
           for rooms,players in ((2,6),(4,8)) for mode in ('normal1','normal2','profiled')]
    c=contract_for('sql-6-pg1425-qualified-20261210-',cases,'SQL.7.R21-PG-QP')
    name='sql-6-pg1425-qualified-20261210-contract.json'
    save(name,c)
    for case in cases:
        run_case(c,case)
    previous,previous_name=assess_contract(name,'assess_checkpoint_sql6.py','SQL.7.R21-PG-QP','Sáu prerequisite mới, có exit0')
    if not previous['ready_for_SQL7']:
        return
    reference=selection['normal_reference']
    reference_contract=selection['contract']
    for level,rooms,seconds in ((50,2,120),(100,4,180),(250,10,300),(500,20,600)):
        pf,pf_name=admission(reference,reference_contract,rooms,rooms,str(level))
        if not pf['ready']:
            progress(f'SQL.7.R21-PG-QA{level}',f'Admission trước {level} người','Thiếu headroom bộ phát; chưa tăng tải',pf_name)
            return
        old=next(case for case in previous['contract']['ordered_cases'] if case['api_profiler'])
        prof=next(row for row in previous['runs'] if row['api_profiler'])
        maximum=max(metric['n'] for worker in prof['per_worker_pool'].values() for metric in worker['metrics'].values())
        raw=read(previous['contract']['report_prefix']+old['label']+'.json')
        childmax=max(max(m['n'] for m in read(ref['file'])['profile']['metrics'].values())
                     for ref in raw['runner_diagnostics']['http_transport_profiles'])
        # Human chat is per player: changing6->25 also raises each room's
        # message rate. Preserve the2x margin on the quadratic fanout envelope,
        # rather than scaling only by actor count. Same25-player steps keep the
        # original rooms*time*2 factor. Actual per-PID cap validation still rules.
        player_factor=25/old['players_per_room']
        fanout_factor=max(1,player_factor,player_factor**2)
        factor=rooms/old['rooms']*fanout_factor*seconds/old['duration_seconds']*2
        retention={'player_factor':player_factor,'per_room_chat_rate_factor':player_factor,
                   'fanout_envelope_factor':fanout_factor,'overall_factor_including_2xmargin':factor,
                   'previous_API_max_metric_n':maximum,'projected_API_max_n_2xmargin':maximum*factor,
                   'previous_HTTP_max_metric_n':childmax,'projected_HTTP_max_n_2xmargin':childmax*factor,
                   'limit_per_PID':1_000_000,'resource_reader_block_cap_bytes':MAX_SELECTED_BLOCK_BYTES}
        if max(maximum,childmax)*factor>1_000_000:
            save(f'sql-7-pg1425-qualified-{level}-retention-stop-20261210.json',retention)
            return
        cases=[{'label':mode,'rooms':rooms,'players_per_room':25,'duration_seconds':seconds,'burst':0,
                'api_profiler':mode=='profiled'} for mode in ('profiled','normal')]
        c=contract_for(f'sql-7-pg1425-qualified-{level}-20261210-',cases,
                       f'SQL.7.{ {50:1,100:2,250:3,500:4}[level]}')
        c.update(prerequisite_report=previous_name,prerequisite_gate='ready_for_SQL7' if level==50 else 'ready_for_next_level',
                 generator_preflight_report=pf_name,generator_preflight_SHA256=sha(OUT/pf_name),retention_preflight=retention)
        name=f'sql-7-pg1425-qualified-{level}-20261210-contract.json'
        save(name,c)
        for case in cases:
            run_case(c,case)
        previous,previous_name=assess_contract(name,'assess_checkpoint_scale.py',f'SQL.7.R21-PG-QN{level}',f'Đo {level} người, 1tin/người/25s')
        if not previous['ready_for_next_level']:
            return
        progress({50:'SQL.7.1',100:'SQL.7.2',250:'SQL.7.3',500:'SQL.7.4'}[level],
                 f'{rooms} phòng ×25player={level}; {seconds}s',
                 'Cả hai modes đạt behavior/SLO/queue/fidelity/raw/cost/exit0',previous_name)
        reference=c['report_prefix']+'normal.json'
        reference_contract=c
    pf,pf_name=admission(reference,reference_contract,20,20,'500-repeat')
    if not pf['ready']:
        return
    repeat=copy.deepcopy(previous['contract'])
    repeat.update(step='SQL.7.5',prerequisite_report=previous_name,prerequisite_gate='ready_for_next_level',
        generator_preflight_report=pf_name,generator_preflight_SHA256=sha(OUT/pf_name),
        ordered_cases=[{**previous['contract']['ordered_cases'][0],'reference_only':True},
                       {**previous['contract']['ordered_cases'][1],'label':'normal-repeat'}])
    name='sql-7-pg1425-qualified-500-repeat-20261210-contract.json'
    save(name,repeat)
    run_case(repeat,repeat['ordered_cases'][1])
    final,final_name=assess_contract(name,'assess_checkpoint_scale.py','SQL.7.R21-PG-QREPEAT','Lặp500/600s, cùng cấu hình')
    if final['ready_for_next_level']:
        progress('SQL.7.5','Lặp500người/600s','Đủ gate; chưa tự đóng G.5, cần audit từng yêu cầu',final_name)
    print(json.dumps({'repeat500_ready':final['ready_for_next_level'],'completion_audit_required':True}),flush=True)


if __name__=='__main__':
    main()
