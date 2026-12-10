"""Read complete blocks from closed indent=2 checkpoint JSON, skipping SQL raw."""
import argparse
import hashlib
import json
import mmap
import os
from pathlib import Path
import re

LIMIT = 8 * 1024 * 1024
MAX_SELECTED_BLOCK_BYTES = 256 * 1024 * 1024
TOP_LEVEL_BOUNDARY = re.compile(rb'\n(?=  "(?:[^"\\\r\n]|\\.)*":|\})')


def block(text, name):
    token = '\n  ' + json.dumps(name) + ':'
    start = text.find(token)
    if start < 0: raise ValueError('Requested block outside bounded slice: ' + name)
    return json.JSONDecoder().raw_decode(text[start + len(token):].lstrip())[0]


def selected_block(mapping, name):
    # The writer uses indent=2 and escapes newlines inside JSON strings. Root
    # key anchors cannot be confused with deeper objects or string contents.
    token = ('\n  '+json.dumps(name)+':').encode()
    start = mapping.find(token)
    if start < 0:
        raise ValueError('Missing top-level block: '+name)
    if mapping.find(token,start+len(token)) >= 0:
        raise ValueError('Duplicate top-level block: '+name)
    value_start = start+len(token)
    boundary = TOP_LEVEL_BOUNDARY.search(mapping,value_start)
    if boundary is None:
        raise ValueError('Incomplete top-level block: '+name)
    size = boundary.start()-value_start
    if size > MAX_SELECTED_BLOCK_BYTES:
        raise ValueError('Selected block exceeds memory cap: '+name)
    text = mapping[value_start:boundary.start()].decode().lstrip()
    value, end = json.JSONDecoder().raw_decode(text)
    if text[end:].strip() not in ('',','):
        raise ValueError('Invalid selected block terminator: '+name)
    return value, {'start':value_start,'bytes':size}


def inspect(path):
    with path.open('rb') as f:
        before = os.fstat(f.fileno())
        if not before.st_size:
            raise ValueError('Input report is empty')
        with mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as mapping:
            if not mapping[-min(4096,len(mapping)):].rstrip().endswith(b'}'):
                raise ValueError('Input report is not closed')
            resource, resource_extent = selected_block(mapping,'resource_samples')
            provenance, provenance_extent = selected_block(mapping,'provenance')
            runner, runner_extent = selected_block(mapping,'runner_diagnostics')
        observed = os.fstat(f.fileno())
    after = path.stat()
    identity = lambda s:(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns)
    assert identity(before)==identity(observed)==identity(after), 'Report changed during observation'
    samples = resource['samples']; assert len(samples) > 1
    phases = {}; intervals = []; transports = {}
    transport_names=sorted({n for sample in samples for n in sample['processes'] if n.startswith('runner_http_')})
    for left, right in zip(samples, samples[1:]):
        duration = right['seconds'] - left['seconds']
        if duration <= 0: raise ValueError('Resource clock is not increasing')
        if left['phase'] != right['phase']: continue
        a, b = left['processes'], right['processes']
        if not a.get('runner') or not b.get('runner'): raise ValueError('Missing parent sample')
        parent = b['runner']['cpu_seconds'] - a['runner']['cpu_seconds']
        api_names = [n for n in a if n == 'api' or n.startswith('api_')]
        if any(not a[n] or not b.get(n) for n in api_names): raise ValueError('Missing API sample')
        api = sum(b[n]['cpu_seconds'] - a[n]['cpu_seconds'] for n in api_names)
        if parent < 0 or api < 0: raise ValueError('CPU counter reset')
        http=0.; observed=0
        for name in transport_names:
            if not a.get(name) or not b.get(name):continue
            cpu=b[name]['cpu_seconds']-a[name]['cpu_seconds']
            if cpu<0:raise ValueError('HTTP transport CPU counter reset')
            http+=cpu;observed+=1
            if left['phase'] in ('steady','burst'):
                child=transports.setdefault(name,{'sampled_seconds':0.,'CPU_seconds':0.,'peak_RSS_bytes':0,'peak_FDs':0})
                child['sampled_seconds']+=duration;child['CPU_seconds']+=cpu
                child['peak_RSS_bytes']=max(child['peak_RSS_bytes'],a[name]['rss_bytes'],b[name]['rss_bytes'])
                child['peak_FDs']=max(child['peak_FDs'],a[name]['open_fds'],b[name]['open_fds'])
        row = phases.setdefault(left['phase'], {'seconds':0., 'parent_CPU_seconds':0., 'API_CPU_seconds':0.,
            'HTTP_CPU_seconds':0.,'HTTP_all_children_observed_seconds':0., 'intervals':0})
        row['seconds'] += duration; row['parent_CPU_seconds'] += parent; row['API_CPU_seconds'] += api; row['intervals'] += 1
        row['HTTP_CPU_seconds']+=http
        if observed==len(transport_names):row['HTTP_all_children_observed_seconds']+=duration
        if left['phase'] in ('steady','burst'): intervals.append((duration,parent,api,http,observed==len(transport_names)))
    for row in phases.values():
        row['parent_mean_cores'] = row['parent_CPU_seconds']/row['seconds']
        row['API_mean_cores_sum'] = row['API_CPU_seconds']/row['seconds']
        row['HTTP_mean_cores_sum_observed'] = row['HTTP_CPU_seconds']/row['seconds']
    duration=sum(x[0] for x in intervals)
    assert duration > 0
    parent=sum(x[1] for x in intervals); api=sum(x[2] for x in intervals)
    for row in transports.values():row['mean_cores']=row['CPU_seconds']/row['sampled_seconds']
    return {'input':str(path),'input_bytes':before.st_size,'input_mtime_ns':before.st_mtime_ns,
        'provenance':provenance,'measured_steady_burst':{'sampled_seconds':duration,'parent_CPU_seconds':parent,
            'parent_mean_cores':parent/duration,'API_CPU_seconds':api,'API_mean_cores_sum':api/duration,
            'HTTP_CPU_seconds':sum(x[3] for x in intervals),
            'HTTP_mean_cores_sum_observed':sum(x[3] for x in intervals)/duration,
            'HTTP_all_children_observed_seconds':sum(x[0] for x in intervals if x[4])},
        'HTTP_transport_processes':transports,
        'HTTP_child_loop_lag':{str(c['pid']):c['event_loop_lag'] for c in runner.get('http_transport_children',[])},
        'HTTP_parent_IPC_write':runner.get('http_transport_parent_IPC_write'),
        'by_phase':phases,'runner_event_loop_lag':runner['runner_event_loop_lag'],
        'client_pool_wait_blocked':runner['client_pool_wait_blocked'],
        'selected_blocks':{'resource_samples':resource_extent,'provenance':provenance_extent,'runner_diagnostics':runner_extent},
        'selected_block_cap_bytes':MAX_SELECTED_BLOCK_BYTES,
        'limits':['Memory-map immutable indent=2 report; decode only selected top-level JSON values, each capped at256MiB. SQL samples are not decoded.',
            'Whole-file JSON validity/hash is not claimed by this reader; selected values, closure and stable file identity are checked.',
            'Mean CPU cores use sampled counters; phase-boundary intervals excluded, sampling/timestamp skew remains.',
            'CPU utilization is diagnostic evidence, not an independent latency/queue approval or proof of underdrive.',
            'Extrapolation to more actors needs same per-room offered rate and workload; report itself does not set a new gate.']}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',type=Path,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    if args.output.exists():p.error('Use a new output')
    result=inspect(args.input);result['inspector_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with args.output.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'input':args.input.name,'measured_steady_burst':result['measured_steady_burst'],
                      'loop_lag_p95_ms':result['runner_event_loop_lag']['p95_ms']}))


if __name__=='__main__':main()
