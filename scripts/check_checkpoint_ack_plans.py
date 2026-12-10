"""Compare joined ACK proof with separate point reads on owned long history."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit,urlunsplit
from uuid import UUID,uuid4

import psycopg
from psycopg import sql

ROOT=Path(__file__).resolve().parents[1]


async def measure(state):
    from sqlalchemy import event,select,text
    from app.chat_reads import _ACK_SOURCE_QUERIES
    from app.db.models import ChatMessage,PrivateMessage,NoticeMessage,ContentRevision,RoomDelivery
    from app.db.session import session_factory
    factory=session_factory();engine=factory.kw['bind'];captured=[];cases=[]
    def capture(conn,cursor,statement,params,context,many):captured.append((statement,params))
    event.listen(engine.sync_engine,'before_cursor_execute',capture)
    def key(row):
        if row is None:return None
        source,deleted,position=row
        return str(source.id),str(source.event_id),deleted.isoformat() if deleted else None,position
    async def check(index,kind,model,who,sid,mode):
        room=state['rooms'][index];rid=UUID(room['id']);uid=UUID(room[who])
        async with factory() as db:
            await db.connection(execution_options={'isolation_level':'REPEATABLE READ'})
            await db.execute(text("SET LOCAL statement_timeout='20000ms'"))
            start=len(captured);source=await db.get(model,sid)
            if source is not None and source.room_id==rid:
                revision=await db.get(ContentRevision,source.event_id)
                position=await db.scalar(select(RoomDelivery.position).where(RoomDelivery.room_id==rid,
                    RoomDelivery.user_id==uid,RoomDelivery.source_event_id==source.event_id))
                old=(source,revision.deleted_at if revision else None,position)
            else:old=None
            old_count=len(captured)-start;start=len(captured)
            new=(await db.execute(_ACK_SOURCE_QUERIES[kind],{'ack_room':rid,'ack_actor':uid,'ack_source':sid})).one_or_none()
            assert key(old)==key(new),(index,kind,who,mode)
            assert len(captured)-start==1
            statement,params=captured[-1]
            raw=(await (await db.connection()).exec_driver_sql('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) '+statement,params)).scalar_one()[0]
            safe=json.loads(re.sub(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}','<fixture-uuid>',json.dumps(raw)))
            cases.append({'room':index+1,'actor':who,'kind':kind,'mode':mode,'parity':'pass',
                'separate_query_count':old_count,'merged_query_count':1,
                'source_exists':new is not None,'deleted':bool(new and new[1]),'has_actor_delivery':bool(new and new[2] is not None),
                'semantic_sha256':hashlib.sha256(json.dumps(key(new)).encode()).hexdigest(),
                'plan':safe,'execution_ms':raw['Execution Time'],'planning_ms':raw['Planning Time']})
    try:
        for index,room in enumerate(state['rooms']):
            for kind,model in (('chat',ChatMessage),('private_message',PrivateMessage),('announcement',NoticeMessage)):
                async with factory() as db:
                    first=await db.scalar(select(model.id).where(model.room_id==UUID(room['id'])).order_by(model.sequence).limit(1))
                    last=await db.scalar(select(model.id).where(model.room_id==UUID(room['id'])).order_by(model.sequence.desc()).limit(1))
                    foreign=await db.scalar(select(model.id).where(model.room_id==UUID(state['rooms'][1-index]['id'])).limit(1))
                for who in ('host','actor'):
                    for sid,mode in ((first,'first-including-cross-type-collision'),(last,'deleted-tail'),(foreign,'wrong-room'),(uuid4(),'missing')):
                        await check(index,kind,model,who,sid,mode)
        return {'result':'pass','cases':cases,'fixture_counts':state['counts'],
            'limits':state['fixture_limits']+['Point-read proof parity and EXPLAIN only; role-request version receipts/vote activity are covered by full backend/browser suites.',
                'Separate reference uses one DB transaction per case; no HTTP timings or capacity claim.']}
    finally:event.remove(engine.sync_engine,'before_cursor_execute',capture);await engine.dispose()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report')
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('localhost','127.0.0.1') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':parser.error('Owned PostgreSQL test cluster only')
    name='ma_soi_ack_plan_'+uuid4().hex[:12];admin=urlunsplit(parsed._replace(scheme='postgresql',path='/postgres'))
    env={**os.environ,'DATABASE_URL':urlunsplit(parsed._replace(path='/'+name)),'APP_ENV':'local'};os.environ.update(env)
    with psycopg.connect(admin,autocommit=True) as db:
        db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        try:
            subprocess.run([str(ROOT/'.venv/bin/alembic'),'-c','backend/alembic.ini','upgrade','head'],cwd=ROOT,env=env,check=True,capture_output=True)
            from check_checkpoint_sql3_plans import create_fixture,source_hash
            result=asyncio.run(measure(asyncio.run(create_fixture())));result['backend_source_sha256']=source_hash()
        finally:db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    result.update(owned_database_dropped=True,test_source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    with args.report.open('x') as sink:json.dump(result,sink,indent=2);sink.write('\n')
    print(json.dumps({'result':result['result'],'cases':len(result['cases']),'owned_database_dropped':True}))


if __name__=='__main__':main()
