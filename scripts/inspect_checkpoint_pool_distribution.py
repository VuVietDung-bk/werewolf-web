"""Closed per-PID pool sampling, aligned by absolute monotonic profiler origins."""
import argparse,bisect,hashlib,json,statistics
from pathlib import Path


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',type=Path,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    if args.output.exists():p.error('Choose a new output')
    raw=args.input.read_bytes();data=json.loads(raw);profiles=data['api_profiles'];rows=[];series=[]
    for profile in profiles:
        trace=profile['pool_trace'];samples=[(profile['started_monotonic']+r['seconds'],r) for r in trace['samples']]
        assert samples and len(trace['samples'])<5000
        series.append((profile['worker'],[t for t,r in samples],samples))
        rows.append({'worker':profile['worker'],'pid':profile['pid'],'peak_checked_out':trace['peak_checked_out'],'peak_waiting':trace['peak_waiting'],
            'blocked_n':trace['metrics']['blocked_queue_get']['n'],'blocked_p95_ms':trace['metrics']['blocked_queue_get']['p95_ms'],
            'hold_p95_ms':trace['metrics']['hold']['p95_ms'],'hold_sql_p95_ms':trace['metrics']['hold_sql']['p95_ms'],
            'hold_other_p95_ms':trace['metrics']['hold_non_sql']['p95_ms'],'loop_p95_ms':profile['event_loop_lag']['p95_ms']})
    start=max(s[2][0][0] for s in series);end=min(s[2][-1][0] for s in series);aligned=[];t=start
    ceiling=data['services']['aggregate_api_pool_ceiling']
    while t<=end:
        values=[];skews=[]
        for name,times,samples in series:
            index=bisect.bisect_left(times,t);choices=range(max(0,index-1),min(len(times),index+1))
            chosen=min(choices,key=lambda i:abs(times[i]-t));skews.append(abs(times[chosen]-t));values.append(samples[chosen][1])
        if max(skews)<=.15 and sum(v['phase'] in ('steady','burst') for v in values)>=len(values)*.75:
            checked=sum(v['checked_out'] for v in values);waiting=sum(v['waiting'] for v in values)
            aligned.append({'offset_seconds':round(t-start,3),'largest_timestamp_skew_ms':round(max(skews)*1000,3),
                'checked_out_estimate':checked,'waiting_estimate':waiting,'unused_ceiling_estimate':ceiling-checked,
                'workers_waiting':sum(v['waiting']>0 for v in values),'workers_with_spare_slots':sum(v['checked_out']<data['services']['api_db_pool_size'] for v in values)})
        t+=.25
    q=data['api_profile']['pool_trace']['metrics']['blocked_queue_get']
    waiting=[r for r in aligned if r['waiting_estimate']>0]
    result={'date':'2026-11-29','input':args.input.name,'input_sha256':hashlib.sha256(raw).hexdigest(),'provenance':data['provenance'],
        'conditional_queue':{k:v for k,v in q.items() if k!='raw_samples'},'per_worker':rows,'aligned_snapshots':aligned,
        'aligned_waiting_snapshots':len(waiting),'aligned_total_snapshots':len(aligned),
        'median_estimated_unused_slots_when_waiting':statistics.median(r['unused_ceiling_estimate'] for r in waiting) if waiting else None,
        'limits':['Pool snapshots are250ms samples fromdifferent PIDs, nearest timestamps differ by<=150ms. Sums are estimates, not exact simultaneous occupancy.',
            'Phase filter requires>=75%workers taggedsteady/burst; minorityphase and sampling aliasing remain.',
            'Holdother includes transaction reset/rollback/application scheduling, not automatically idle time. Percentiles across different metrics must not be subtracted.',
            'Diagnostic basis for a controlled topology trial, not application/generator/capacity qualification. All50ms/SQLerror/normalSLO gates unchanged.']}
    with args.output.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'input':args.input.name,'waiting_snapshots':len(waiting),'total':len(aligned),'estimated_median_unused_when_waiting':result['median_estimated_unused_slots_when_waiting'],'per_PID_queue_p95_range':[min(r['blocked_p95_ms'] for r in rows),max(r['blocked_p95_ms'] for r in rows)]}))


if __name__=='__main__':main()
