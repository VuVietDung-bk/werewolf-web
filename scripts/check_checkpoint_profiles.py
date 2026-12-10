"""Self-check merging of worker samples, including skewed populations and truncation."""
import argparse
import json
from pathlib import Path
from checkpoint_g_diagnostics import Measurements
from checkpoint_g_profiles import merge_metric


def exercise():
    a,b=Measurements(),Measurements()
    a.add(100)
    for _ in range(99):b.add(0)
    combined=merge_metric([a.report(include_samples=True),b.report(include_samples=True)])
    assert combined['n']==100 and combined['p95_ms']==0 and combined['p99_ms']==1
    assert combined['p95_ms']!=(a.report()['p95_ms']+b.report()['p95_ms'])/2
    empty=Measurements()
    assert merge_metric([empty.report(include_samples=True),a.report(include_samples=True)])['p95_ms']==100
    invalid=a.report(include_samples=True);invalid['n']+=1
    try:merge_metric([invalid,b.report(include_samples=True)])
    except ValueError:pass
    else:raise AssertionError('Truncated samples were silently combined')
    return {'result':'pass','checks':['merge all weighted raw samples rather than average percentiles',
        'sparse and zero-observation worker metrics preserve the distribution',
        'missing/truncated samples reject aggregation'],'skewed_merge':{k:v for k,v in combined.items() if k!='raw_samples'}}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report')
    result=exercise();args.report.parent.mkdir(parents=True,exist_ok=True)
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'result':result['result'],'checks':len(result['checks'])}))


if __name__=='__main__':main()
