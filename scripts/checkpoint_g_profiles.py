"""Combine complete worker distributions; never average per-worker percentiles."""
from collections import Counter
import hashlib
import json
from pathlib import Path


def merge_metric(rows):
    from load_checkpoint_g import stats
    if not rows:raise ValueError('No metric to combine')
    unit=rows[0]['unit'];values=[]
    for row in rows:
        if row['unit']!=unit or row['n']!=row['sampled'] or row['n']!=len(row.get('raw_samples',[])):
            raise ValueError('Incomplete worker samples; cannot combine percentiles')
        values.extend(row['raw_samples'])
    summary=stats(values)
    if unit=='count':summary={k.removesuffix('_ms'):v for k,v in summary.items()}
    return {**summary,'n':len(values),'sampled':len(values),'unit':unit,
        'total':round(sum(row['total'] for row in rows),3),'maximum':max(row['maximum'] for row in rows),
        'raw_samples':values}


def metric_map(rows):
    return {key:merge_metric([row[key] for row in rows if key in row]) for key in sorted(set().union(*(r.keys() for r in rows)))}


def nested_map(rows):
    return {key:metric_map([row[key] for row in rows if key in row]) for key in sorted(set().union(*(r.keys() for r in rows)))}


def counters(rows):
    result=Counter()
    for row in rows:result.update(row)
    return dict(result)


def validate_http_transports(data, fixed, directory=None):
    """Validate actual child allocation, complete sidecars and final cleanup."""
    from checkpoint_g_runner import http_pool_budget
    count=fixed.get('http_client_pool_count',1)
    maximum,idle=http_pool_budget(count,fixed.get('http_pool_max_connections',200),
                                 fixed.get('http_pool_keepalive_connections',100))
    expected=fixed.get('http_transport_processes',0)
    assert data['services'].get('HTTP_transport_processes',0)==expected
    if not expected:return {'processes':0}
    assert directory is not None,'HTTP child sidecars need their report directory'
    directory=Path(directory).resolve();runner=data['runner_diagnostics'];cleanup=data['cleanup']
    assert runner['http_client_pool_count']==count
    assert runner['http_pool_max_connections']==runner['http_pool_max_connections_each']*count==maximum
    assert runner['http_pool_keepalive_connections']==runner['http_pool_keepalive_connections_each']*count==idle
    assert runner['http_transport_processes']==runner['http_transport_spawned_processes']==expected
    assert runner['http_transport_metrics_complete'] and not runner.get('http_transport_diagnostic_error')
    assert runner['http_transport_current_pending_operations']==0
    assert data['services']['HTTP_transport_DB_engines']==0
    assert cleanup['owned_HTTP_transport_processes_stopped'] and cleanup['owned_HTTP_transport_processes_graceful']
    assert cleanup['HTTP_transport_directory_removed']
    pids=runner['http_transport_pids'];refs=runner['http_transport_profiles']
    assert len(pids)==len(set(pids))==len(refs)==expected
    assert set(pids).isdisjoint(data['services']['api_processes'].values())
    profiles=[];artifacts={};shards=[]
    for ref in refs:
        path=directory/ref['file']
        assert path.name==ref['file'] and path.resolve().parent==directory and not path.is_symlink()
        raw=path.read_bytes();assert len(raw)==ref['bytes']
        assert hashlib.sha256(raw).hexdigest()==ref['sha256']
        wrapper=json.loads(raw);assert wrapper['provenance']==data['provenance']
        row=wrapper['profile'];index=row['index'];pid=row['pid']
        if 'runner_event_loop' in fixed:
            assert row['event_loop']['implementation']=='asyncio', 'HTTP sidecar loop changed'
            assert row['event_loop']['class'].startswith('asyncio.') and row['event_loop']['uvloop_version'] is None
            summary=next(child for child in runner['http_transport_children'] if child['pid']==pid)
            assert summary['event_loop']==row['event_loop'], 'HTTP loop summary differs from raw child profile'
        assert type(index) is int and 0<=index<expected and pids[index]==pid
        assert ref['index']==index and ref['pid']==pid
        assert data['services']['resource_process_map'][f'runner_http_{index+1}']==pid
        assert row['database_env_present'] is False and row['closed_clients'] is False
        assert row['requests_started']==row['requests_completed']==row['HTTP_calls_entered']
        assert row['request_tasks_at_snapshot']==row['current_waiters']==0
        assert not row['request_errors'] and not row['pool_wait_errors']
        if 'shard_requests' in row or fixed.get('http_actor_routing')=='balanced':
            per_shard=row['shard_requests']
            assert sorted(s['index'] for s in per_shard)==sorted(p['index'] for p in row['pools'])
            assert sum(s['started'] for s in per_shard)==row['requests_started']
            assert sum(s['entered'] for s in per_shard)==row['HTTP_calls_entered']
            assert sum(s['completed'] for s in per_shard)==row['requests_completed']
            assert all(s['current']==0 and s['started']==s['entered']==s['completed'] and s['peak']>=0 for s in per_shard)
        for pool in row['pools']:
            assert type(pool['index']) is int and pool['index']%expected==index
            assert pool['max_connections']==maximum//count
            assert pool['max_keepalive_connections']==idle//count
            assert pool['keepalive_expiry']==fixed['http_keepalive_expiry_seconds']
            shards.append(pool['index'])
        for metric in row['metrics'].values():
            assert type(metric['n']) is int and type(metric['sampled']) is int
            assert metric['n']==metric['sampled']==len(metric['raw_samples'])
        profiles.append(row);artifacts[path.name]=ref['sha256']
    assert sorted(p['index'] for p in profiles)==list(range(expected))
    assert sorted(shards)==list(range(fixed['http_client_pool_count']))
    assert sum(p['requests_started'] for p in profiles)==data['http_attempts']
    assert runner['parent_local_HTTP_metrics']['client_pool_wait_all']['n']==0
    for key in ('client_pool_wait_all','client_pool_wait_blocked'):
        merged=merge_metric([p['metrics'][key] for p in profiles])
        assert {k:v for k,v in merged.items() if k!='raw_samples'}==runner[key]
    final=runner['http_transport_cleanup']
    assert final['all_children_exited'] and final['all_children_graceful'] and final['temporary_directory_removed']
    assert set(final['exit_codes'])=={str(pid) for pid in pids} and all(v==0 for v in final['exit_codes'].values())
    return {'processes':expected,'pids':pids,'global_shards':len(shards),'DB_engines':0,
        'raw_sidecar_sha256':artifacts,'complete_weighted_queue_merge':True,'all_children_exit0':True}


def combine_profiles(profiles):
    if not profiles or len({p['pid'] for p in profiles})!=len(profiles):raise ValueError('Missing or duplicate worker profiles')
    sql={}
    for profile in profiles:
        for row in profile['sql']:sql.setdefault(row['fingerprint'],[]).append(row)
    sql_rows=[]
    for fingerprint,rows in sql.items():
        if any(row['operation']!=rows[0]['operation'] or row['tables']!=rows[0]['tables'] for row in rows):raise ValueError('SQL fingerprint metadata differs')
        sql_rows.append({'fingerprint':fingerprint,'operation':rows[0]['operation'],'tables':rows[0]['tables'],**merge_metric(rows)})
    traces=[p['pool_trace'] for p in profiles]
    return {'worker_pids':[p['pid'] for p in profiles],
        'aggregation':'All raw samples combined; no averaging of percentiles. Truncation rejects this report.',
        'http':nested_map([p['http'] for p in profiles]),'sql':sorted(sql_rows,key=lambda r:r['total'],reverse=True),
        'pool_acquire':merge_metric([p['pool_acquire'] for p in profiles]),
        'event_loop_lag':merge_metric([p['event_loop_lag'] for p in profiles]),
        'pool_trace':{'metrics':metric_map([p['metrics'] for p in traces]),'by_route':nested_map([p['by_route'] for p in traces]),
            'peak_checked_out':sum(p['peak_checked_out'] for p in traces),'peak_waiting':sum(p['peak_waiting'] for p in traces),
            'peak_kind':'sum of per-worker peaks; upper bound, not simultaneous occupancy',
            'checked_out_at_snapshot':sum(p['checked_out_at_snapshot'] for p in traces),
            'waiting_at_snapshot':sum(p['waiting_at_snapshot'] for p in traces),
            'errors':counters([p['errors'] for p in traces]),'samples':[],
            'limits':['Use raw per-worker profiles for occupancy samples and exact per-worker peaks.']},
        'rpc_triggers':counters([p['rpc_triggers'] for p in profiles]),'errors':counters([p['errors'] for p in profiles]),
        'sql_error_context':[{'pid':p['pid'],'worker':p['worker'],**row} for p in profiles for row in p.get('sql_error_context',[])],
        'limits':['Combined API SQL/loop/queue samples are distributions across workers, not process CPU or simultaneous peak sums.',
            'Pool peak fields are conservative upper bounds; use per-PID profiles and parent sampler for actual resource observations.']}
