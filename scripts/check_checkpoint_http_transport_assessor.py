"""Corruption guards using actual HTTP process sidecars; originals stay immutable."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import tempfile

from checkpoint_g_profiles import validate_http_transports
from assess_checkpoint_sql6 import resources


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True);parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report')
    raw=args.input.read_bytes();original=json.loads(raw);assert original['result']=='pass'
    fixed={'http_transport_processes':8,'http_client_pool_count':20,'http_keepalive_expiry_seconds':4}
    refs=original['runner_diagnostics']['http_transport_profiles']
    originals={ref['file']:(args.input.parent/ref['file']).read_bytes() for ref in refs}
    accepted=validate_http_transports(original,fixed,args.input.parent)
    assert accepted['processes']==8 and accepted['global_shards']==20
    checks=['accept actual8PIDs/20shards complete raw distributions and exit0 cleanup']
    assert len(resources(original)['HTTP_transport_processes'])==8
    checks.append('actual parent sampler provides separate CPU/RSS/FD observations for all8children')
    mutations=[
        ('missing child reference',lambda d:d['runner_diagnostics']['http_transport_profiles'].pop()),
        ('path escape',lambda d:d['runner_diagnostics']['http_transport_profiles'][0].update(file='../outside.json')),
        ('raw digest mismatch',lambda d:d['runner_diagnostics']['http_transport_profiles'][0].update(sha256='0'*64)),
        ('raw byte size mismatch',lambda d:d['runner_diagnostics']['http_transport_profiles'][0].update(bytes=1)),
        ('child PID aliases API',lambda d:d['runner_diagnostics']['http_transport_pids'].__setitem__(0,next(iter(d['services']['api_processes'].values())))),
        ('missing child resource identity',lambda d:d['services']['resource_process_map'].pop('runner_http_1')),
        ('unjoined request',lambda d:d['runner_diagnostics'].update(http_transport_current_pending_operations=1)),
        ('nonzero child exit',lambda d:d['runner_diagnostics']['http_transport_cleanup']['exit_codes'].update({str(d['runner_diagnostics']['http_transport_pids'][0]):2})),
        ('unfinished child cleanup',lambda d:d['cleanup'].update(owned_HTTP_transport_processes_graceful=False)),
        ('missing global request',lambda d:d.update(http_attempts=d['http_attempts']+1)),
        ('mismatched weighted summary',lambda d:d['runner_diagnostics']['client_pool_wait_all'].update(n=-1)),
    ]
    for label,mutate in mutations:
        value=copy.deepcopy(original);mutate(value)
        try:validate_http_transports(value,fixed,args.input.parent)
        except (AssertionError,KeyError,ValueError,FileNotFoundError):checks.append('reject '+label)
        else:raise AssertionError('Accepted '+label)
    profile_mutations=[
        ('truncated raw samples',lambda w:w['profile']['metrics']['client_pool_wait_all']['raw_samples'].pop()),
        ('foreign provenance',lambda w:w['provenance'].update(runner_source_sha256='0'*64)),
        ('wrong shard cap',lambda w:w['profile']['pools'][0].update(max_connections=11)),
        ('DB credentials in child',lambda w:w['profile'].update(database_env_present=True)),
        ('closed clients before success snapshot',lambda w:w['profile'].update(closed_clients=True)),
        ('HTTP error hidden from root',lambda w:w['profile']['request_errors'].update(CancelledError=1)),
        ('pool error hidden from root',lambda w:w['profile']['pool_wait_errors'].update(PoolTimeout=1)),
        ('live child waiter',lambda w:w['profile'].update(current_waiters=1)),
        ('unbalanced child request counters',lambda w:w['profile'].update(requests_completed=-1)),
    ]
    with tempfile.TemporaryDirectory(prefix='ma-soi-http-assessor-') as directory:
        directory=Path(directory)
        for name,content in originals.items():(directory/name).write_bytes(content)
        for label,mutate in profile_mutations:
            value=copy.deepcopy(original);ref=value['runner_diagnostics']['http_transport_profiles'][0]
            wrapper=json.loads(originals[ref['file']]);mutate(wrapper)
            content=json.dumps(wrapper).encode();(directory/ref['file']).write_bytes(content)
            ref.update(bytes=len(content),sha256=hashlib.sha256(content).hexdigest())
            try:validate_http_transports(value,fixed,directory)
            except (AssertionError,KeyError,ValueError):checks.append('reject '+label+' even with updated sidecar digest')
            else:raise AssertionError('Accepted '+label)
            (directory/ref['file']).write_bytes(originals[ref['file']])
        value=copy.deepcopy(original);(directory/refs[0]['file']).unlink()
        try:validate_http_transports(value,fixed,directory)
        except FileNotFoundError:checks.append('reject missing raw sidecar instead of fabricating zero metrics')
        else:raise AssertionError('Missing sidecar accepted')
    assert args.input.read_bytes()==raw
    assert all((args.input.parent/name).read_bytes()==content for name,content in originals.items())
    checks.append('all original raw reports and child sidecars remain byte-identical')
    report={'result':'pass','checks':checks,'accepted':accepted,
        'input_sha256':{args.input.name:hashlib.sha256(raw).hexdigest(),
                        **{name:hashlib.sha256(content).hexdigest() for name,content in originals.items()}},
        'test_source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'assessor_sources_sha256':{name:hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
            for name in ('checkpoint_g_profiles.py','assess_checkpoint_sql6.py')},
        'limits':['Read-only assessment/corruption checks of actual protocol smoke data; no new performance or capacity approval.']}
    with args.report.open('x') as f:json.dump(report,f,indent=2);f.write('\n')
    print(json.dumps({'result':'pass','checks':len(checks)}))


if __name__=='__main__':main()
