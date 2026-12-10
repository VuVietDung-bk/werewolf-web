"""Verify exact owned FD accounting and compare allocation-free directory counts."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import time

from checkpoint_g_diagnostics import process_sample
from checkpoint_g_runner import RunnerProbe


def compare():
    descriptors=[]
    try:
        descriptors=[os.open('/dev/null',os.O_RDONLY) for _ in range(128)]
        path=f'/proc/{os.getpid()}/fd';expected=len(os.listdir(path));samples=[]
        for order in (('path','names'),('names','path'),('path','names'),('names','path')):
            row={}
            for kind in order:
                start=time.process_time()
                for _ in range(1500):
                    count=len(list(Path(path).iterdir())) if kind=='path' else len(os.listdir(path))
                    assert count==expected
                row[kind+'_CPU_seconds']=time.process_time()-start
            samples.append(row)
        return {'iterations_per_method':6000,'held_fixture_FDs':128,'exact_FDs_each_read':expected,'paired_samples':samples,
            'baseline_total_CPU_seconds':sum(r['path_CPU_seconds'] for r in samples),
            'candidate_total_CPU_seconds':sum(r['names_CPU_seconds'] for r in samples)}
    finally:
        for descriptor in descriptors:os.close(descriptor)


async def lifecycle():
    descriptors=[]
    async with RunnerProbe() as probe:
        base=process_sample(os.getpid())['open_fds']
        try:
            descriptors=[os.open('/dev/null',os.O_RDONLY) for _ in range(48)]
            actual=process_sample(os.getpid())['open_fds'];assert actual==base+48
            await asyncio.sleep(.12)
            assert probe.peak_fds>=base+48
            for descriptor in descriptors:os.close(descriptor)
            descriptors.clear()
            assert process_sample(os.getpid())['open_fds']==base
            assert process_sample(2147483647) is None
            return {'FDs_before':base,'FDs_during':actual,'sampler_peak':probe.peak_fds,'FDs_after':base,'missing_process':None}
        finally:
            for descriptor in descriptors:os.close(descriptor)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    if args.report.exists():p.error('Choose a new report')
    paired=compare();live=asyncio.run(lifecycle())
    result={'result':'pass','checks':['all12000directory reads count exactly the same heldFDs with both implementations',
        'actual48FD growth and closure observed by process sampler and async peak monitor',
        'missing process remainsNone rather than a fabricatedzero; all owned descriptors closed'],
        'CPU_comparison':paired,'actual_FD_lifecycle':live,
        'sources_sha256':{name:hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in ('checkpoint_g_diagnostics.py','checkpoint_g_runner.py',Path(__file__).name)},
        'limits':['FD counts are exact snapshots, peaks still sampled. No timing threshold or workload/gate change.',
            'Micro CPU comparison is diagnostic only; production/API performance and load qualification need fresh matching source/cohorts.']}
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'result':'pass','checks':len(result['checks']),'baseline_CPU':paired['baseline_total_CPU_seconds'],'candidate_CPU':paired['candidate_total_CPU_seconds']}))


if __name__=='__main__':main()
