"""Assess every predeclared SQL.6 run, preserving per-run and per-phase statistics.

Reads artifacts only. Protocol correctness, normal-run latency and diagnostic
pool waiting are independent gates. A failing gate is never hidden by averaging.
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

from run_checkpoint_g_load import ROOT
from checkpoint_g_profiles import merge_metric


def assert_frozen_provenance(contract, observed):
    # Legacy contracts may lack a pre-run snapshot. New contracts pin all three
    # hashes; uniform source within a cohort alone is not sufficient.
    before = contract.get('provenance_before')
    if before is not None:
        for key in ('backend_source_sha256', 'runner_source_sha256', 'frontend_build_sha256'):
            assert observed[key] == before[key], 'Source/build differs from frozen contract: ' + key
        for key in ('python','cpu_affinity_count','configured_cgroup_limits','node_version'):
            if key in before:
                assert observed[key] == before[key], 'Runtime/machine differs from frozen contract: ' + key
        if 'dependencies' in before:
            assert observed['dependencies'] == before['dependencies'], 'Dependencies differ from frozen contract'


def compact(metric):
    return {key:value for key,value in metric.items() if key not in ('raw_samples',)}


def resources(data):
    samples=data['resource_samples']['samples'];workers=data['services']['api_processes']
    result={}
    for name,pid in workers.items():
        rows=[s['processes'][name] for s in samples if name in s['processes']]
        assert len(rows)>=2,('Missing process samples',name)
        result[name]={'pid':pid,'cpu_delta_seconds':round(rows[-1]['cpu_seconds']-rows[0]['cpu_seconds'],3),
            'peak_rss_bytes':max(r['rss_bytes'] for r in rows),'peak_fds':max(r['open_fds'] for r in rows),
            'protocol_http':data['actual_worker_requests'][str(pid)],
            'protocol_ws_handshakes':data['actual_worker_websocket_handshakes'].get(str(pid),0)}
    edge_resources=None
    if data['services'].get('api_routing')=='nginx':
        rows=[s['processes']['edge'] for s in samples]
        assert len(rows)>=2
        edge_resources={'cpu_delta_seconds':round(rows[-1]['cpu_seconds']-rows[0]['cpu_seconds'],3),
            'peak_rss_bytes':max(r['rss_bytes'] for r in rows),'peak_fds':max(r['open_fds'] for r in rows)}
    pages={}
    for name in ('desktop','mobile'):
        rows=[s for s in data['browser_samples']['samples'] if s['page']==name]
        assert rows and all(r['open_sockets']==1 for r in rows),('Missing/extra sampled WS',name)
        pages[name]={'samples':len(rows),'peak_dom_elements':max(r['dom_elements'] for r in rows),
            'peak_message_rows':max(r['message_rows'] for r in rows),
            'first_heap_bytes':rows[0]['js_heap_used_bytes'],'last_heap_bytes':rows[-1]['js_heap_used_bytes'],
            'peak_heap_bytes':max(r['js_heap_used_bytes'] for r in rows),
            'peak_cdp_nodes':max(r['cdp_nodes'] for r in rows),'sampled_open_sockets':[1]}
    transports={}
    for name,pid in data['services'].get('resource_process_map',{}).items():
        if not name.startswith('runner_http_'):continue
        points=[(s['seconds'],s['processes'].get(name)) for s in samples if s['processes'].get(name)]
        assert len(points)>=2,('Missing HTTP transport process samples',name)
        first,last=points[0],points[-1]
        transports[name]={'pid':pid,'cpu_delta_seconds':round(last[1]['cpu_seconds']-first[1]['cpu_seconds'],3),
            'sampled_seconds':round(last[0]-first[0],3),'peak_rss_bytes':max(p[1]['rss_bytes'] for p in points),
            'peak_fds':max(p[1]['open_fds'] for p in points)}
    from checkpoint_g_cost import validate_and_summarize
    owned_cost=validate_and_summarize(data,{})
    return {'owned_PG_Redis_cost':owned_cost,'edge_process':edge_resources,'api_processes':result,'api_cpu_delta_sum_seconds':round(sum(r['cpu_delta_seconds'] for r in result.values()),3),
        'HTTP_transport_processes':transports,
        'HTTP_transport_cpu_delta_sum_seconds':round(sum(r['cpu_delta_seconds'] for r in transports.values()),3),
        'sampled_peak_HTTP_transport_rss_sum_bytes':max(sum((v or {}).get('rss_bytes',0) for k,v in s['processes'].items()
            if k.startswith('runner_http_')) for s in samples),
        'sampled_peak_api_rss_sum_bytes':max(sum(s['processes'][name]['rss_bytes'] for name in workers) for s in samples),
        'window_seconds':round(samples[-1]['seconds']-samples[0]['seconds'],3),'pages':pages,
        'limits':['CPU covers the entire sampler window; RSS sums include shared pages.',
            'Short growing-history smoke cannot prove absence of a long-term memory leak; heap may grow between GC cycles.']}


def case_rate(contract,case):
    """Human cadence is per actor, including mixed-population prerequisites."""
    from checkpoint_g_workload import REALISTIC, STRESS
    fixed=contract['fixed']
    if fixed.get('workload_profile',STRESS)==REALISTIC:
        rate=case['rooms']*case['players_per_room']/fixed['chat_interval_seconds']
        if 'rate' in fixed:assert fixed['rate']==rate,'Explicit rate conflicts with per-player cadence'
        return rate
    return fixed['rate']


def assess(data,case,contract,*,directory=None):
    assert data['result']=='pass' and len(data['checks'])==12,('Incomplete behavior checks',case['label'])
    assert all(row['result']=='pass' for row in data['checks'])
    w=data['workload'];f=contract['fixed'];api=contract['candidate']
    observed_services=data['services']
    if 'expected_pg_version' in f:
        assert observed_services.get('postgresql_version')==f['expected_pg_version'],'PostgreSQL version differs from frozen contract'
    if 'expected_pg_settings' in f:
        assert observed_services.get('postgresql_settings')==f['expected_pg_settings'],'PostgreSQL settings differ from frozen contract'
    from checkpoint_g_policy import validate_runtime_policy
    validate_runtime_policy(data,f)
    from checkpoint_g_profiles import validate_http_transports
    transport=validate_http_transports(data,f,directory)
    from checkpoint_g_execution import validate_case_execution
    execution=validate_case_execution(directory,contract,case)
    for key,expected in [('rooms',case['rooms']),('players_per_room',case['players_per_room']),
        ('burst_commands',case['burst']),('pagination_limit',f['page_size']),('extra_browser_sockets',f['browser_samples'])]:
        assert w[key]==expected,(case['label'],key)
    bg=w['background']
    from checkpoint_g_workload import REALISTIC, STRESS, validate_observation, validate_activity_http
    profile = f.get('workload_profile', STRESS)
    assert w.get('profile', STRESS) == profile, 'Cannot substitute a realistic workload for a historical stress contract'
    rate=case_rate(contract,case)
    assert bg['schedule_seconds']==case['duration_seconds'] and bg['chat_per_second_target']==rate
    human = None
    if profile == REALISTIC:
        human = validate_observation(w, rooms=case['rooms'], players=case['players_per_room'],
            duration=case['duration_seconds'], chat_interval=f['chat_interval_seconds'])
        human['http_actions'] = validate_activity_http(data,human['action_counts'])
    else:
        assert profile == STRESS
        assert bg['offered']==round(case['duration_seconds']*rate)
    assert w['total_sockets_during_measurement']==case['rooms']*(case['players_per_room']+1)+2
    services=data['services'];pools=services['pool_settings']
    routing=f.get('api_routing','shared')
    assert services.get('api_routing','shared')==routing
    if routing=='nginx':
        edge=services['edge']
        assert edge['requests']>0 and edge['mutation_requests_with_retry']==0
        assert edge['binary_sha256']==f['proxy_binary_sha256']
        assert edge['actual_process']['verified_uid']!=0 and not edge['actual_process']['children']
        assert edge['actual_process']['pid'] not in services['api_processes'].values()
        assert services['front_url']=='http://127.0.0.1:8029'
        assert data['resource_samples']['samples'] and all('edge' in row['processes'] for row in data['resource_samples']['samples'])
    policy=f.get('worker_ws_policy','all')
    assert services.get('worker_ws_policy','all')==policy
    if policy=='observed':
        proof=services['worker_ws_proof']
        assert proof.get('websocket_routing','round-robin')==f.get('websocket_routing','round-robin')
        assert proof.get('api_routing','shared')==routing
        if routing=='nginx':assert proof['proxy_binary_sha256']==f['proxy_binary_sha256']
        assert proof['result']=='pass' and proof['sha256']==f['worker_ws_proof_sha256']
        assert proof['api_workers']==api['api_workers'] and api['api_workers'] in (4,8,10,16) and proof['api_pool_size']==api['api_pool_size']
        if 'outbox_pool_size' in proof:
            assert [proof['outbox_pool_size'],proof['outbox_pool_overflow']]==f.get('outbox_pool',[10,10])
        assert proof['api_pool_overflow']==api['api_pool_overflow'] and proof['test_sources_verified']
        assert proof['backend_source_sha256']==data['provenance']['backend_source_sha256']
        assert proof['frontend_build_sha256']==data['provenance']['frontend_build_sha256']
    expected_ceiling=api['api_workers']*(api['api_pool_size']+api['api_pool_overflow'])
    assert services['api_workers']==api['api_workers'] and services['aggregate_api_pool_ceiling']==expected_ceiling
    assert services['api_profiler_enabled']==case['api_profiler']
    for name,size,overflow in [('api',api['api_pool_size'],api['api_pool_overflow']),
                              ('outbox',*f.get('outbox_pool',[10,10])),('runner',*f.get('runner_pool',[10,10]))]:
        assert pools[name]['size']==size and pools[name]['max_overflow']==overflow and pools[name]['timeout_seconds']==30
    assert data['metadata_mode']==f['metadata_mode'] and data['selected_channel_mode']
    if 'metadata_batch_ms' in f:assert data['metadata_batch_ms']==f['metadata_batch_ms']
    if 'read_ack_batch_ms' in f:assert data['read_ack_batch_ms']==f['read_ack_batch_ms']
    assert data['connection_budget']['result']=='pass'
    budget=data['connection_budget']
    api_component=next(c for c in budget['components'] if c['name']=='api')
    assert (api_component['processes'],api_component['pool_size'],api_component['max_overflow'])==(api['api_workers'],api['api_pool_size'],api['api_pool_overflow'])
    assert budget['required_total']<=budget['effective_capacity'] and budget['headroom']>=10
    assert not data['feed_errors'] and not data['resyncs'] and not data['duplicate_invalidation_ids']
    assert all(int(k.rsplit(':',1)[1]) in (200,201,204) for k in data['http_statuses'])
    assert all(v is None for v in data['process_exit_codes_before_cleanup'].values())
    cleanup=data['cleanup'];assert cleanup['owned_database_dropped'] and cleanup['owned_services_stopped'] and not cleanup['existing_services_reused']
    from checkpoint_g_shutdown import validate_shutdown_policy
    validate_shutdown_policy(data, f)
    from checkpoint_g_cost import validate_and_summarize
    validate_and_summarize(data, f)
    r=data['reconciliation']
    for key in ('missing_acked_intents','missing_recipient_pairs','wrong_recipient_pairs','missing_outbox','pending_outbox'):assert r[key]==0,key
    assert r['schema']=='0034_vote_visibility' and not r['inactive_history_included_in_latency']
    browser=data['browser_samples'];assert not browser['page_errors'] and not browser['failures']
    pairs=[p for page in browser['pages'] for p in page['source_pairs'] if p['phase'] in ('steady','burst')]
    host_category = 'host_action' if profile == REALISTIC else 'host_burst'
    render=browser['render_from_intent'];host=data['http_latency'][host_category]
    host_count = sum(human['action_counts'].get(k,0) for k in ('host_note','vote_open','vote_close')) if human else case['burst']
    assert len(pairs)==render['n'] and host['n']==host_count and host['n']>0 and render['n']>0
    for page in browser['pages']:assert page['open_sockets']==page['max_open_sockets']==page['created_sockets']==1
    runner=data['runner_diagnostics']
    routing=f.get('http_actor_routing','uuid-modulo')
    assert runner.get('http_actor_routing','uuid-modulo')==routing
    if routing=='balanced' or 'http_registered_actors' in runner:
        populations=runner['http_actor_shard_populations']
        assert runner['http_actor_registration_complete']
        assert runner['http_registered_actors']==sum(populations)==w['rooms']*(w['players_per_room']+1)
        assert len(populations)==f['http_client_pool_count'] and all(type(n) is int and n>=0 for n in populations)
        if routing=='balanced':assert max(populations)-min(populations)<=1
    if 'http_client_pool_count' in f:
        count=f['http_client_pool_count']
        from checkpoint_g_runner import http_pool_budget
        maximum,idle=http_pool_budget(count,f.get('http_pool_max_connections',200),
                                     f.get('http_pool_keepalive_connections',100))
        assert runner['http_client_pool_count']==count
        assert runner['http_pool_max_connections_each']*count==runner['http_pool_max_connections']==maximum
        assert runner['http_pool_keepalive_connections_each']*count==runner['http_pool_keepalive_connections']==idle
    assert not runner['pool_wait_errors'] and not runner['http_transport_exceptions']
    assert runner['current_client_pool_waiters']==runner['http_inflight_at_report']==0
    if 'http_keepalive_expiry_seconds' in f:
        assert runner['http_keepalive_expiry_seconds']==f['http_keepalive_expiry_seconds']
    limits=contract['normal_run_gates']
    result={'label':case['label'],'api_profiler':case['api_profiler'],'workload':w,
        'render':render,'host':host,'render_slo_pass':render['p99_ms']<=limits['every_run_render_p99_max_ms'],
        'host_slo_pass':host['p95_ms']<=limits['every_run_host_p95_max_ms'],
        'protocol_and_render_integrity':'pass','reconciliation':r,'checks':len(data['checks']),
        'render_by_phase':browser['render_by_phase'],'http_latency_by_phase':data['phase_http_latency'],
        'runner':runner,'resources':resources(data),'connection_budget':data['connection_budget'],
        'HTTP_transport_validation':transport,'execution_evidence':execution,'workload_profile':profile,'human_activity_validation':human}
    if case['api_profiler']:
        assert len(data['api_profiles'])==api['api_workers']
        profile=data['api_profile'];trace=profile['pool_trace']
        assert trace['checked_out_at_snapshot']==trace['waiting_at_snapshot']==0
        result['diagnostic_error_counts']={'sql':profile['errors'],'pool':trace['errors']}
        result['pool_metrics']={k:compact(v) for k,v in trace['metrics'].items()}
        queue=trace['metrics']['blocked_queue_get']
        result['diagnostic_conditional_queue_target_pass']=(queue['n']==0 or queue['p95_ms']<=contract['diagnostic_queue_p95_target_ms']) and not profile['errors'] and not trace['errors']
        result['total_sql']=sum(row['n'] for row in profile['sql'])
        # Per-request queue is cumulative across checkouts, with zero samples
        # for requests that never queued. It is not the conditional queue.get metric.
        phase_rows=defaultdict(list)
        for key,row in profile['http'].items():phase_rows[key.split(' ',1)[0]].append(row['pool_queue_ms'])
        result['HTTP_request_cumulative_pool_queue_by_phase']={phase:compact(merge_metric(rows)) for phase,rows in phase_rows.items()}
        result['HTTP_query_budget']={key:{'requests':row['service']['n'],
            'queries':compact(row['sql_count']),'service':compact(row['service']),
            'cumulative_queue':compact(row['pool_queue_ms'])} for key,row in profile['http'].items()}
        result['per_worker_pool']={p['worker']:{'pid':p['pid'],'metrics':{k:compact(v) for k,v in p['pool_trace']['metrics'].items()},
            'peak_checked_out':p['pool_trace']['peak_checked_out'],'peak_waiting':p['pool_trace']['peak_waiting']} for p in data['api_profiles']}
    return result


def assess_current_generator(data, case, contract, path):
    """Review this run itself; a prior admission is not its fidelity evidence."""
    if data.get('result') != 'pass':
        return {'required': bool(contract['fixed'].get('http_transport_processes', 0)),
                'ready': False, 'checks': {'complete_protocol': False}}
    if not contract['fixed'].get('http_transport_processes', 0):
        return {'required': False, 'ready': True, 'limits': ['Legacy native-transport assessment unchanged.']}
    from checkpoint_g_preflight import generator_preflight
    from inspect_checkpoint_runner_resources import inspect
    result = generator_preflight(data, inspect(path), next_rooms=case['rooms'],
        next_players=case['players_per_room'], next_rate=case_rate(contract,case))
    return {'required': True, 'reference': path.name, **result}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract',type=Path,default=ROOT/'docs/checkpoint-g/sql-6-contract.json')
    parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    if args.report.exists():parser.error('Report exists; choose a new path')
    contract=json.loads(args.contract.read_text());results=[];fingerprints=[];pg_settings=[];artifacts={}
    for case in contract['ordered_cases']:
        path=args.contract.parent/(contract.get('report_prefix','sql-6-')+case['label']+'.json');data=json.loads(path.read_text())
        assert_frozen_provenance(contract, data['provenance'])
        artifacts[path.name]=hashlib.sha256(path.read_bytes()).hexdigest()
        if data['result']=='pass':
            row=assess(data,case,contract,directory=args.contract.parent)
            row['generator_fidelity']=assess_current_generator(data,case,contract,path)
            results.append(row)
            artifacts.update(row['HTTP_transport_validation'].get('raw_sidecar_sha256',{}))
            if row.get('execution_evidence'):
                artifacts[row['execution_evidence']['file']]=row['execution_evidence']['sha256']
        else:
            results.append({'label':case['label'],'api_profiler':case['api_profiler'],
                'protocol_and_render_integrity':'fail','render_slo_pass':False,'host_slo_pass':False,
                'diagnostic_conditional_queue_target_pass':False,'error':data.get('error'),
                'generator_fidelity':{'ready':False,'checks':{'complete_protocol':False}},
                'completed_checks':len(data['checks']),'feed_errors':data.get('feed_errors'),
                'cleanup':data['cleanup'],'limits':['Incomplete run is retained as failure and cannot satisfy latency, integrity or diagnostic gates.']})
        fingerprints.append({k:data['provenance'][k] for k in ('backend_source_sha256','runner_source_sha256','frontend_build_sha256')})
        pg_settings.append(data['services']['postgresql_settings'])
    assert all(p==fingerprints[0] for p in fingerprints),'Cohort source/build differs'
    assert all(p==pg_settings[0] for p in pg_settings),'Cohort PostgreSQL settings differ'
    normals=[r for r in results if not r['api_profiler']];profiles=[r for r in results if r['api_profiler']]
    assert len(normals)==4 and len(profiles)==2
    slo=all(r['render_slo_pass'] and r['host_slo_pass'] for r in normals)
    queue=all(r['diagnostic_conditional_queue_target_pass'] for r in profiles)
    behavior=all(r['protocol_and_render_integrity']=='pass' for r in results)
    fidelity=all(r['generator_fidelity']['ready'] for r in results)
    report={'date':contract['date'],'checkpoint':'SQL.6','behavior_result':'pass' if behavior else 'fail',
        'normal_run_latency_gate_pass':slo,'diagnostic_pool_queue_target_pass':queue,
        'generator_fidelity_gate_pass':fidelity,
        'ready_for_SQL7':behavior and slo and queue and fidelity,'g5_full_acceptance':False,
        'provenance':fingerprints[0],'contract':contract,'runs':results,'artifact_sha256':artifacts,
        'assessor_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'limits':['All six declared runs retained. Percentiles are never averaged across runs.',
            'Diagnostic gate uses conditional blocked queue.get, excluding physical connection creation; not the all-request zero-inclusive mean.',
            'Short smoke and sampled headless browsers do not prove 500-player capacity or long-term leak freedom.']}
    with args.report.open('x') as sink:json.dump(report,sink,ensure_ascii=False,indent=2);sink.write('\n')
    print(json.dumps({k:report[k] for k in ('behavior_result','normal_run_latency_gate_pass','diagnostic_pool_queue_target_pass','ready_for_SQL7')}))


if __name__=='__main__':main()
