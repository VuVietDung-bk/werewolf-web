"""Conservative load-generator admission, separate from application SLO/SQL gates."""

def generator_preflight(data,capacity,*,next_rooms,next_players,next_rate):
    if data.get('result')!='pass':return {'ready':False,'checks':{'complete_protocol':False}}
    workload=data['workload'];background=workload['background'];burst=workload['burst'];m=capacity['measured_steady_burst']
    expected=data['services'].get('HTTP_transport_processes',0)
    children=capacity['HTTP_transport_processes'];loops=capacity['HTTP_child_loop_lag'];q=capacity['client_pool_wait_blocked']
    same_shape=(next_players==workload['players_per_room'] and
        abs(next_rate/next_rooms-background['chat_per_second_target']/workload['rooms'])<1e-9)
    factor=next_rooms/workload['rooms'] if same_shape else None
    checks={'complete_protocol':len(data['checks'])==12 and all(r['result']=='pass' for r in data['checks']),
        'parent_CPU_lt_0_80':m['parent_mean_cores']<.80,
        'all_HTTP_children_present':len(children)==len(loops)==expected,
        'each_HTTP_child_CPU_lt_0_80':all(r['mean_cores']<.80 for r in children.values()),
        'parent_loop_p95_le_50ms':capacity['runner_event_loop_lag']['p95_ms'] is not None and capacity['runner_event_loop_lag']['p95_ms']<=50,
        'each_child_loop_p95_le_50ms':all(r['p95_ms'] is not None and r['p95_ms']<=50 for r in loops.values()),
        'client_blocked_p95_le_50ms':q['n']==0 or q['p95_ms']<=50,
        'launch_lag_p99_le_half_interval':background['launch_schedule_lag']['p99_ms']<=500/background['chat_per_second_target'],
        'all_HTTP_child_CPU_coverage_ge90pct':m['HTTP_all_children_observed_seconds']>=.9*m['sampled_seconds'],
        'projection_same_room_size_and_per_room_rate':same_shape}
    from checkpoint_g_workload import REALISTIC, STRESS, validate_observation
    if workload.get('profile',STRESS) == REALISTIC:
        try:
            human = workload['human_activity']
            validate_observation(workload, rooms=workload['rooms'], players=workload['players_per_room'],
                duration=background['schedule_seconds'], chat_interval=human['manifest']['chat_interval_seconds'])
            checks['human_schedule_exact'] = True
        except (AssertionError,KeyError,TypeError,ValueError):
            checks['human_schedule_exact'] = False
        lag = workload.get('human_activity',{}).get('other_action_launch_lag',{})
        checks['human_action_launch_p95_le_500ms'] = lag.get('p95_ms') is not None and lag['p95_ms']<=500
    else:
        checks['burst_launch_span_le_1_25s'] = burst['launch_span_seconds']<=1.25
    projected=None
    if same_shape:
        projected={'actor_room_multiplier':factor,'parent_mean_cores':m['parent_mean_cores']*factor,
            'HTTP_children_mean_cores':{k:r['mean_cores']*factor for k,r in children.items()},
            'API_mean_cores_sum':m['API_mean_cores_sum']*factor}
        checks.update(projected_parent_CPU_lt_0_80=projected['parent_mean_cores']<.80,
            projected_each_HTTP_child_CPU_lt_0_80=all(v<.80 for v in projected['HTTP_children_mean_cores'].values()))
    return {'ready':all(checks.values()),'checks':checks,'projection':projected,
        'next_workload':{'rooms':next_rooms,'players_each':next_players,'rate':next_rate},
        'limits':['Conservative generator fidelity guard, never application SLO/SQLpool/error approval.',
            'CPU projection assumes same room size/per-room rate; actual higher-level cadence/queue/loop/CPU and retained samples must still be reviewed.',
            'API CPU projection is diagnostic only, not a throughput guarantee. ChildCPU is separate from the parent; coverage and sampled peak limits remain.']}


def validate_generator_admission(contract,directory):
    """New process-backed scale contracts must prove admission against raw data."""
    import hashlib
    import json
    from pathlib import Path
    from inspect_checkpoint_runner_resources import inspect
    fixed=contract['fixed'];name=contract.get('generator_preflight_report')
    if name is None:
        assert not fixed.get('http_transport_processes',0),'HTTP process scale requires explicit generator preflight'
        return None
    directory=Path(directory).resolve()
    def owned(name):
        path=directory/name
        assert path.name==name and path.resolve().parent==directory and not path.is_symlink(),'Invalid generator reference path'
        return path
    path=owned(name);raw=path.read_bytes();digest=hashlib.sha256(raw).hexdigest()
    assert digest==contract['generator_preflight_SHA256'],'Generator preflight digest mismatch'
    data=json.loads(raw)
    assert data['ready'] is True,'Generator admission did not pass'
    helper=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    assert data['preflight_helper_sha256']==helper,'Generator preflight implementation changed'
    ref=owned(data['reference']);reference=ref.read_bytes();refhash=hashlib.sha256(reference).hexdigest()
    assert refhash==data['reference_SHA256'],'Generator raw reference changed'
    observed=json.loads(reference)
    assert observed['provenance']==data['provenance']==contract['provenance_before'],'Generator reference source/runtime changed'
    services=observed['services'];candidate=contract['candidate']
    from checkpoint_g_policy import validate_runtime_policy
    validate_runtime_policy(observed,fixed)
    from checkpoint_g_workload import REALISTIC, STRESS
    workload = observed['workload']
    assert workload.get('profile',STRESS)==fixed.get('workload_profile',STRESS),'Generator admission workload profile changed'
    if workload.get('profile') == REALISTIC:
        assert workload['human_activity']['manifest']['chat_interval_seconds']==fixed['chat_interval_seconds']
    assert services['api_workers']==candidate['api_workers']
    assert services['pool_settings']['api']['size']==candidate['api_pool_size']
    assert services['pool_settings']['api']['max_overflow']==candidate['api_pool_overflow']
    assert services.get('HTTP_transport_processes',0)==fixed.get('http_transport_processes',0)
    runner=observed['runner_diagnostics']
    assert runner['http_client_pool_count']==fixed['http_client_pool_count']
    from checkpoint_g_runner import http_pool_budget
    maximum,idle=http_pool_budget(fixed['http_client_pool_count'],fixed.get('http_pool_max_connections',200),
                                 fixed.get('http_pool_keepalive_connections',100))
    assert runner['http_pool_max_connections']==runner['http_pool_max_connections_each']*fixed['http_client_pool_count']==maximum
    assert runner['http_pool_keepalive_connections']==runner['http_pool_keepalive_connections_each']*fixed['http_client_pool_count']==idle
    if 'http_keepalive_expiry_seconds' in fixed:
        assert runner['http_keepalive_expiry_seconds']==fixed['http_keepalive_expiry_seconds']
    assert runner.get('http_actor_routing','uuid-modulo')==fixed.get('http_actor_routing','uuid-modulo')
    if 'expected_pg_settings' in fixed:assert services['postgresql_settings']==fixed['expected_pg_settings']
    if 'expected_pg_version' in fixed:
        assert services.get('postgresql_version')==fixed['expected_pg_version'],'Generator reference PostgreSQL version differs from frozen contract'
    cases=contract['ordered_cases'];assert cases
    assert len({(c['rooms'],c['players_per_room']) for c in cases})==1
    first=cases[0]
    if fixed.get('workload_profile',STRESS)==REALISTIC:
        rate=first['rooms']*first['players_per_room']/fixed['chat_interval_seconds']
        if 'rate' in fixed:assert fixed['rate']==rate,'Explicit admission rate conflicts with human cadence'
    else:rate=fixed['rate']
    expected=generator_preflight(observed,inspect(ref),next_rooms=first['rooms'],next_players=first['players_per_room'],next_rate=rate)
    assert expected['ready'] and data['checks']==expected['checks'] and data['projection']==expected['projection'],'Generator admission does not match raw CPU/cadence/queue/loop evidence'
    assert data['next_workload']==expected['next_workload'],'Generator preflight targets another workload'
    return {'ready':True,'recomputed_from_raw':True,'reference':ref.name,
        'artifact_sha256':{path.name:digest,ref.name:refhash},'helper_sha256':helper}
