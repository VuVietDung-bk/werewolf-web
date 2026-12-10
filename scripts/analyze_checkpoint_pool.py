"""Inspect per-PID pressure without mistaking request queue for conditional wait."""
import argparse
import hashlib
import json
from pathlib import Path

from assess_checkpoint_sql6 import resources
from checkpoint_g_profiles import merge_metric


def inspect(data):
    assert data['result']=='pass', 'An incomplete run is not evidence of stable throughput'
    processes=data['services']['api_processes']
    profiles=data['api_profiles']
    assert {p['pid'] for p in profiles}==set(processes.values())
    result=[]
    for profile in profiles:
        pid=str(profile['pid']);name=profile['worker']
        assert processes[name]==profile['pid']
        trace=profile['pool_trace'];phases={}
        for key,row in profile['http'].items():
            phases.setdefault(key.split(' ',1)[0],[]).append(row)
        phase_metrics={}
        for phase,rows in phases.items():
            metrics={key:merge_metric([r[key] for r in rows]) for key in ('service','pool_queue_ms','sql_count')}
            phase_metrics[phase]={key:{k:v for k,v in metric.items() if k!='raw_samples'} for key,metric in metrics.items()}
        phase_counts={key.rsplit(':',1)[0]:count for key,count in data['actual_worker_requests_by_phase'].items() if key.rsplit(':',1)[1]==pid}
        assert sum(phase_counts.values())==data['actual_worker_requests'][pid]
        result.append({'worker':name,'pid':profile['pid'],
            'protocol_HTTP':data['actual_worker_requests'][pid],'protocol_HTTP_by_phase':phase_counts,
            'conditional_blocked_queue':{k:v for k,v in trace['metrics']['blocked_queue_get'].items() if k!='raw_samples'},
            'physical_connect':{k:v for k,v in trace['metrics']['physical_connect'].items() if k!='raw_samples'},
            'peak_checked_out':trace['peak_checked_out'],'peak_waiting':trace['peak_waiting'],
            'event_loop_lag':{k:v for k,v in profile['event_loop_lag'].items() if k!='raw_samples'},
            'request_metrics_by_phase':phase_metrics,
            'top_queue_routes':[{'route':key,**{m:{k:v for k,v in row[m].items() if k!='raw_samples'} for m in ('service','pool_queue_ms','sql_count')}}
                for key,row in sorted(profile['http'].items(),key=lambda r:r[1]['pool_queue_ms']['total'],reverse=True)[:10]],
            'final_checked_out':trace['checked_out_at_snapshot'],'final_waiting':trace['waiting_at_snapshot'],
            'errors':{'sql':profile['errors'],'pool':trace['errors']}})
    return {'workers':result,'resources':resources(data)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input',type=Path);parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report; never replace evidence')
    data=json.loads(args.input.read_text())
    report={'result':'pass','input':args.input.name,'input_sha256':hashlib.sha256(args.input.read_bytes()).hexdigest(),
        'analyzer_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'provenance':data['provenance'],**inspect(data),
        'limits':['Conditional blocked queue.get is a different distribution from cumulative queue per request, which includes zero samples.',
            'Protocol HTTP counts exclude browser/control traffic; API profiler routes include it.',
            'Uneven HTTP allocation is an observation, not proof that allocation alone caused queueing.',
            'Request phases are exact tags; pool occupancy sample phase is only the latest tag seen by that PID.']}
    with args.report.open('x') as sink:json.dump(report,sink,indent=2);sink.write('\n')
    print(json.dumps({'result':'pass','worker_count':len(report['workers']),'report':str(args.report)}))


if __name__=='__main__':main()
