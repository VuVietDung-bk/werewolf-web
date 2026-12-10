"""Measure installed httpcore async detection without changing its implementation."""
import argparse
import asyncio
import importlib.abc
from importlib.metadata import PackageNotFoundError,version
import json
from pathlib import Path
import sys
import time

from httpcore._synchronization import current_async_library


class MissingModuleProbe(importlib.abc.MetaPathFinder):
    def __init__(self):self.lookups=0
    def find_spec(self,fullname,path=None,target=None):
        if fullname=='sniffio':self.lookups+=1
        return None


def installed(name):
    try:return version(name)
    except PackageNotFoundError:return None


async def run():
    probe=MissingModuleProbe();sys.meta_path.insert(0,probe);rows=[]
    try:
        for repeat in range(3):
            before=probe.lookups;cpu=time.process_time();elapsed=time.perf_counter()
            for _ in range(20000):assert current_async_library()=='asyncio'
            rows.append({'repeat':repeat+1,'calls':20000,'cpu_seconds':time.process_time()-cpu,
                         'elapsed_seconds':time.perf_counter()-elapsed,'sniffio_import_lookups':probe.lookups-before})
    finally:sys.meta_path.remove(probe)
    return {'result':'pass','checks':['All60000detections return asyncio in an actual running asyncio loop','Probe removed from sys.meta_path'],
            'dependencies':{name:installed(name) for name in ('httpx','httpcore','anyio','sniffio')},'measurements':rows,
            'limits':['Tiny local import/detection microprobe with one additive counter; not HTTP latency/capacity acceptance.','Do not infer an API/runner speedup solely from detection timings.']}


def main():
    p=argparse.ArgumentParser();p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    if args.report.exists():p.error('Choose a new report')
    d=asyncio.run(run())
    with args.report.open('x') as f:json.dump(d,f,indent=2);f.write('\n')
    print(json.dumps(d))


if __name__=='__main__':main()
