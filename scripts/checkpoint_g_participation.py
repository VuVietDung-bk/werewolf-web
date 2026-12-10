"""Separate load allocation observations from pinned WebSocket functionality proof."""
import hashlib
import json
from pathlib import Path

PINNED_CHECK='all-four-pinned-pids-share-opaque-cursors-and-read-receipts-without-outsider-access'
WORKERS={'api','api_2','api_3','api_4'}


def pinned_check(workers):
    names={4:'four',8:'eight',10:'ten',16:'sixteen'}
    if workers not in names:raise ValueError('Pinned proof requires four/eight/ten/sixteen workers')
    return PINNED_CHECK.replace('all-four-',f'all-{names[workers]}-')


def _restarted(before,after,workers=4):
    expected={'api',*('api_'+str(i) for i in range(2,workers+1))}
    return (set(before)==set(after)==expected
        and len(set(before.values()))==len(set(after.values()))==workers
        and all(type(v) is int and v>0 for v in (*before.values(),*after.values()))
        and all(before[key]!=after[key] for key in expected))


def pinned_ws_proof(path,*,workers,pool,provenance,outbox_pool=None,routing="shared",proxy_binary_sha256=None,websocket_routing='round-robin'):
    try:
        raw=Path(path).read_bytes();data=json.loads(raw)
        assert workers in (4,8,10,16) and workers==data['api_workers'] and data['result']=='pass'
        assert data.get('api_routing','shared')==routing
        assert websocket_routing in ('round-robin','room-hash')
        assert data.get('websocket_routing','round-robin')==websocket_routing
        assert websocket_routing!='room-hash' or routing=='nginx'
        if routing=='nginx':
            assert data['edge'].get('websocket_routing','round-robin')==websocket_routing
            if 'websocket_routing' in data:
                assert data['edge']['expected_config_sha256']==data['edge']['config_sha256']
                digest=data['edge']['config_sha256']
                assert isinstance(digest,str) and len(digest)==64 and all(c in '0123456789abcdef' for c in digest)
            if websocket_routing=='room-hash':
                assert data['edge']['websocket_allowed_methods']==['GET']
                assert data['edge']['websocket_retry_policy']==f'GET handshake error/timeout, <={workers}tries and <=2s; none after101'
            assert data['edge']['requests']>0 and data['edge']['mutation_requests_with_retry']==0
            assert proxy_binary_sha256==data['edge']['binary_sha256']
            assert data['edge'].get('upstream_workers',4)==workers
            assert data['edge']['actual_process']['verified_uid']!=0 and not data['edge']['actual_process']['children']
        assert len(data['checks'])>=21 and all(row['result']=='pass' for row in data['checks'])
        assert any(row['case']==pinned_check(workers) for row in data['checks'])
        for key in ('backend_source_sha256','frontend_build_sha256'):
            assert data['provenance'][key]==provenance[key]
        assert data['provenance']['dependencies']==provenance['dependencies']
        api=next(c for c in data['budget']['components'] if c['name']=='api')
        assert (api['processes'],api['pool_size'],api['max_overflow'],api['timeout_seconds'])==(workers,pool.size,pool.max_overflow,pool.timeout_seconds)
        outbox=next(c for c in data['budget']['components'] if c['name']=='outbox')
        if outbox_pool is not None:
            assert (outbox['processes'],outbox['pool_size'],outbox['max_overflow'],outbox['timeout_seconds'])==(1,outbox_pool.size,outbox_pool.max_overflow,outbox_pool.timeout_seconds)
        assert _restarted(data['initial_api_pids'],data['final_api_pids'],workers)
        faults=data['fault_evidence'];restart=faults['restart'];browser=faults['browser']
        for filename,record in (('check_checkpoint_workers.py',data),('check_checkpoint_faults.py',faults),('check_checkpoint_fault_browser.py',browser)):
            assert record['test_source_sha256']==hashlib.sha256(Path(__file__).with_name(filename).read_bytes()).hexdigest()
        assert _restarted(restart['initial_api_pids'],restart['replacement_api_pids'],workers)
        assert _restarted(browser['old_api_pids'],browser['replacement_api_pids'],workers)
        assert faults['redis']['api_subscribers_after_restart']>=workers
        audit=data['database_audit']
        assert audit['events']==audit['outbox_rows']==audit['published_rows'] and audit['events']>0 and audit['idle_in_transaction']==0
    except (OSError,ValueError,KeyError,TypeError,AssertionError,StopIteration):
        raise ValueError('Pinned WebSocket proof is invalid or does not match this candidate') from None
    return {'result':'pass','path':Path(path).name,'sha256':hashlib.sha256(raw).hexdigest(),
        'proxy_binary_sha256':proxy_binary_sha256,'api_routing':routing,'websocket_routing':websocket_routing,'api_workers':workers,'api_pool_size':pool.size,'api_pool_overflow':pool.max_overflow,
        'outbox_pool_size':outbox['pool_size'],'outbox_pool_overflow':outbox['max_overflow'],
        'backend_source_sha256':provenance['backend_source_sha256'],
        'frontend_build_sha256':provenance['frontend_build_sha256'],'checks':len(data['checks']),
        'test_sources_verified':True}


def participation_error(expected,http,ws,*,minimum_sockets,policy='all',proof=None):
    if set(http)!=expected:return 'Not every API worker served workload HTTP requests'
    if not set(ws)<=expected:return 'Unexpected worker accepted workload WebSockets'
    if any(type(v) is not int or v<=0 for v in (*http.values(),*ws.values())):
        return 'Invalid worker request/handshake counter'
    if sum(ws.values())<minimum_sockets:return 'Missing model WebSocket handshakes'
    if policy=='all':
        if set(ws)!=expected:return 'Not every API worker accepted workload WebSockets'
    elif policy=='observed':
        if len(expected) not in (4,8,10,16) or not proof or proof.get('result')!='pass' or proof.get('api_workers')!=len(expected):
            return 'Observed WebSocket allocation requires matching pinned four/eight/ten/sixteen-worker proof'
    else:return 'Unknown WebSocket participation policy'
    return None
