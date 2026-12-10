"""CPU-only actor/auth query construction probe; no DB or permission cache."""
import argparse
import asyncio
import json
from pathlib import Path
import time
from types import SimpleNamespace
from uuid import uuid4

from run_checkpoint_g_load import provenance


async def exercise():
    from app.auth import lookup_session
    from app.chat_access import load_chat_access
    uid=uuid4();room=SimpleNamespace(id=uuid4(),owner_user_id=uid)
    class Rows:
        def __init__(self,row):self.row=row
        def one_or_none(self):return self.row
    class FakeDB:
        def __init__(self,row):self.row=row
        async def execute(self,query,params=None):
            query._generate_cache_key()
            return Rows(self.row)
    access_db=FakeDB((room,None,None,None,None,None));auth_db=FakeDB((SimpleNamespace(id=uid),None))
    result={}
    for name,fn in [('access',lambda:load_chat_access(access_db,room.id,uid)),
        ('access_fresh',lambda:load_chat_access(access_db,room.id,uid,fresh=True)),
        ('auth',lambda:lookup_session(auth_db,'fake-probe-cookie'))]:
        await fn();trials=[]
        for _ in range(3):
            start=time.process_time()
            for _ in range(1000):await fn()
            trials.append(round((time.process_time()-start)*1000/1000,6))
        result[name]={'iterations_per_trial':1000,'cpu_ms_per_call':trials}
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report')
    result={'measurements':asyncio.run(exercise()),'provenance':provenance(False),
        'limits':['Fake execute computes SQLAlchemy structural cache keys; no SQL execution or IO.',
            'CPU process time is not HTTP latency or evidence of cached authorization.',
            'One warmup then three trials per helper; models retain fresh values in real requests.']}
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps(result['measurements']))


if __name__=='__main__':main()
