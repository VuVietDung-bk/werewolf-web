"""Read-only corruption checks of proxy measurement gates against real raw data."""
import argparse
import copy
import hashlib
import json
from pathlib import Path

from assess_checkpoint_sql6 import assess


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report')
    directory=Path(__file__).resolve().parents[1]/'docs/checkpoint-g'
    path=directory/'sql-6-proxy-four-profiled.json';original=path.read_bytes();data=json.loads(original)
    contract=json.loads((directory/'sql-6-proxy-contract.json').read_text());case=contract['ordered_cases'][0]
    accepted=assess(data,case,contract);assert accepted['diagnostic_conditional_queue_target_pass']
    assert accepted['resources']['edge_process']['peak_rss_bytes']>0
    checks=['accept matching raw source/config/behavior and report separate measured proxy resources']
    def remove_edge(d):d['resource_samples']['samples'][0]['processes'].pop('edge')
    for label,mutate in [
        ('wrong routing',lambda d:d['services'].update(api_routing='shared')),
        ('wrong binary',lambda d:d['services']['edge'].update(binary_sha256='0'*64)),
        ('command retry',lambda d:d['services']['edge'].update(mutation_requests_with_retry=1)),
        ('proxy UID0',lambda d:d['services']['edge']['actual_process'].update(verified_uid=0)),
        ('unsampled child',lambda d:d['services']['edge']['actual_process'].update(children=[123])),
        ('proxy PID aliases API',lambda d:d['services']['edge']['actual_process'].update(pid=next(iter(d['services']['api_processes'].values())))),
        ('wrong front',lambda d:d['services'].update(front_url='http://127.0.0.1:8028')),
        ('missing proxy sample',remove_edge),
        ('mismatched proof binary',lambda d:d['services']['worker_ws_proof'].update(proxy_binary_sha256='0'*64)),
        ('mismatched proof routing',lambda d:d['services']['worker_ws_proof'].update(api_routing='shared')),
    ]:
        value=copy.deepcopy(data);mutate(value)
        try:assess(value,case,contract)
        except (AssertionError,KeyError):checks.append('reject '+label)
        else:raise AssertionError('Accepted '+label)
    for metric,field,limit,result_field in [
        ('queue','p95_ms',50.001,'diagnostic_conditional_queue_target_pass'),
        ('render','p99_ms',2000.001,'render_slo_pass'),
        ('host','p95_ms',500.001,'host_slo_pass')]:
        value=copy.deepcopy(data)
        target=value['api_profile']['pool_trace']['metrics']['blocked_queue_get'] if metric=='queue' else value['browser_samples']['render_from_intent'] if metric=='render' else value['http_latency']['host_burst']
        target[field]=limit
        assert assess(value,case,contract)[result_field] is False
        checks.append('unchanged '+metric+' threshold rejects just-over-limit metric')
    assert path.read_bytes()==original
    checks.append('original raw report remains byte-identical')
    result={'result':'pass','checks':[{'case':v,'result':'pass'} for v in checks],
        'input_sha256':{path.name:hashlib.sha256(original).hexdigest()},
        'limits':['Read-only assessor corruption tests, not additional application or capacity runs.']}
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'result':'pass','checks':len(checks)}))


if __name__=='__main__':main()
