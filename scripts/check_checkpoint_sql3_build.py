"""CPU-only query construction probe; fake DB, no PostgreSQL connections or IO."""
import argparse
import asyncio
import json
from pathlib import Path
import time
from types import SimpleNamespace
from uuid import uuid4

async def exercise():
    from app.chat_reads import unread_channels
    from app.chat_activity import channel_activity
    class Rows:
        def all(self):return []
    class FakeDB:
        async def scalars(self,query,params=None):query._generate_cache_key();return Rows()
        async def execute(self,query,params=None):query._generate_cache_key();return Rows()
    db=FakeDB();uid=uuid4();room=SimpleNamespace(id=uuid4(),owner_user_id=uuid4(),status='playing');result={}
    for name,fn in [('unread',lambda:unread_channels(db,room.id,uid)),('activity',lambda:channel_activity(db,room,uid,team_labels={'Đội A'}))]:
        await fn();start=time.process_time()
        for _ in range(400):await fn()
        result[name]={'iterations':400,'cpu_ms_per_call':round((time.process_time()-start)*1000/400,6)}
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report')
    result={'result':'pass','measurements':asyncio.run(exercise()),'limits':['CPU-only fake DB; constructs/reads SQLAlchemy structural cache keys, no SQL execution, not API latency.', 'One warmup, 400 iterations per helper, no cProfile instrumentation. SQLAlchemy private cache-key method is fixture-only.']}
    args.report.parent.mkdir(exist_ok=True,parents=True);args.report.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result['measurements']))

if __name__=='__main__':main()
