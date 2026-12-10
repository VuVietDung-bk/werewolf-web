"""Test-local actor registry filtering: parity and plans before any application change."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlsplit,urlunsplit
from uuid import UUID,uuid4

import psycopg
from psycopg import sql

ROOT=Path(__file__).resolve().parents[1]


async def measure(state):
    from sqlalchemy import String,bindparam,cast,event,or_,select,text
    from sqlalchemy.dialects.postgresql import insert
    from app.chat import read_chat_context
    from app.chat_access import load_chat_access
    from app.channels import ChannelSnapshot,channel_snapshot,visible_channels
    from app.db.models import ChannelRead,PlayerState,Room,RoomChannel,User
    from app import channel_metadata as metadata_module
    from app.db.session import session_factory
    baseline_queries=metadata_module._METADATA_QUERIES
    actor=bindparam('activity_user',type_=User.id.type)
    candidate_queries={key:query if key[0] else query.where(or_(RoomChannel.kind!='moderator_dm',RoomChannel.channel_key==cast(actor,String))) for key,query in baseline_queries.items()}
    factory=session_factory();engine=factory.kw['bind'];label=None;captured=[];cases=[]
    def before(conn,cursor,statement,params,context,many):
        if label:captured.append((label,statement,params))
    event.listen(engine.sync_engine,'before_cursor_execute',before)
    async def case(room,who,mode):
        nonlocal label
        rid=UUID(room['id']);uid=UUID(room[who]);timings={'baseline':[],'candidate':[]};counts={};plans={};digest=None
        async with factory() as db:
            await db.connection(execution_options={'isolation_level':'REPEATABLE READ'})
            await db.execute(text("SET LOCAL statement_timeout='20000ms'"));user=await db.get(User,uid)
            for iteration in range(3):
                outputs={}
                # Alternate order; never compare two independently seeded DBs.
                for name in (('baseline','candidate') if iteration%2==0 else ('candidate','baseline')):
                    metadata_module._METADATA_QUERIES=baseline_queries if name=='baseline' else candidate_queries
                    start_index=len(captured);label=name;began=time.perf_counter()
                    try:
                        value=await channel_snapshot(rid,user,db)
                    finally:label=None
                    timings[name].append(round((time.perf_counter()-began)*1000,3))
                    outputs[name]=value.model_dump(mode='json');counts[name]=len(captured)-start_index
                    if name not in plans:
                        rows=captured[start_index:]
                        merged=[(statement,params) for _,statement,params in rows if 'metadata_activity' in statement]
                        assert len(merged)==1,'Merged read must be one SQL statement'
                        statement,params=merged[0]
                        raw=(await (await db.connection()).exec_driver_sql('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) '+statement,params)).scalar_one()[0]
                        # Plans can contain bound fixture UUIDs. Never persist SQL
                        # text/params, session tokens or unredacted UUID literals.
                        safe=json.loads(re.sub(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',
                            '<fixture-uuid>',json.dumps(raw)))
                        plans[name]={'planning_ms':raw['Planning Time'],'execution_ms':raw['Execution Time'],
                            'shared_hit_blocks':raw['Plan'].get('Shared Hit Blocks',0),'actual_rows':raw['Plan'].get('Actual Rows'),
                            'fingerprint':hashlib.sha256(statement.encode()).hexdigest()[:16],'plan':safe}
                assert outputs['baseline']==outputs['candidate'],(mode,who,'Metadata differs from reference')
                assert not outputs['candidate']['context']['activity']
                assert len({c['id'] for c in outputs['candidate']['channels']})==len(outputs['candidate']['channels'])
                digest=hashlib.sha256(json.dumps(outputs['candidate'],sort_keys=True).encode()).hexdigest()
            assert counts['baseline']==counts['candidate']
            metadata_module._METADATA_QUERIES=baseline_queries
        cases.append({'room':state['rooms'].index(room)+1,'actor':who,'mode':mode,'parity':'pass','semantic_sha256':digest,
            'function_SQL_counts_without_auth':counts,'function_wall_ms':timings,'statement_plans':plans})
        print('Metadata parity passed:',len(cases),mode,who,flush=True)
    try:
        for room in state['rooms']:
            rid=UUID(room['id'])
            for mode in ('all-unread','tail-unread','all-read'):
                async with factory() as db:
                    await db.execute(text('DELETE FROM channel_reads WHERE room_id=:rid'),{'rid':rid})
                    rows=(await db.execute(text('''SELECT d.user_id,c.id,array_agg(d.position ORDER BY d.position) positions
                        FROM room_deliveries d JOIN room_channels c ON c.room_id=d.room_id AND d.channel_ids @> jsonb_build_array(c.id::text)
                        JOIN game_events e ON e.id=d.source_event_id
                        WHERE d.room_id=:rid AND e.kind IN ('chat.sent','player.private_message_sent','event.custom_announcement')
                        GROUP BY d.user_id,c.id'''),{'rid':rid})).all()
                    if mode!='all-unread':
                        await db.execute(insert(ChannelRead),[dict(room_id=rid,user_id=uid,channel_id=cid,
                            position=positions[-1] if mode=='all-read' else positions[-5] if len(positions)>4 else 0) for uid,cid,positions in rows])
                    await db.commit()
                for who in ('actor','host'):await case(room,who,mode)
            async with factory() as db:
                player=await db.get(PlayerState,(rid,UUID(room['actor'])))
                player.team_chat_override_set=True;player.team_chat_label_override='Đội B';await db.commit()
            await case(room,'actor','changed-team')
            async with factory() as db:
                stored=await db.get(Room,rid);stored.status='finished';await db.commit()
            for who in ('actor','host'):await case(room,who,'finished')
        assert engine.sync_engine.pool.checkedout()==0
        return {'result':'pass','cases':cases,'fixture_counts':state['counts'],'fixture_limits':state['fixture_limits'],
            'limits':['Same-transaction current merged snapshot versus test-local actor registry predicate,3 alternating calls per case,18 cases.',
                'Warm-cache sequential function/EXPLAIN measurements, not HTTP percentiles or500-player capacity.',
                'No long-history request/vote rows; full backend/browser/UI workload cover those source types.']}
    finally:
        metadata_module._METADATA_QUERIES=baseline_queries
        event.remove(engine.sync_engine,'before_cursor_execute',before);await engine.dispose()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report')
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('localhost','127.0.0.1') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':parser.error('Owned PostgreSQL test cluster only')
    nonce=uuid4().hex[:12];name='ma_soi_metadata_scope_'+nonce
    admin=urlunsplit(parsed._replace(scheme='postgresql',path='/postgres'))
    env={**os.environ,'DATABASE_URL':urlunsplit(parsed._replace(path='/'+name)),'APP_ENV':'local'}
    os.environ.update(env)
    with psycopg.connect(admin,autocommit=True) as db:
        db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        try:
            subprocess.run([str(ROOT/'.venv/bin/alembic'),'-c','backend/alembic.ini','upgrade','head'],cwd=ROOT,env=env,check=True,capture_output=True)
            from check_checkpoint_sql3_plans import create_fixture,source_hash
            before=source_hash();state=asyncio.run(create_fixture(players=25));result=asyncio.run(measure(state));result['backend_source_sha256']=source_hash();assert source_hash()==before
        except Exception as error:
            result={'result':'fail','cases':[],'error_type':type(error).__name__,'sqlstate':getattr(getattr(error,'orig',None),'sqlstate',None),'limits':['Failed measurement preserved; no application source modified or capacity accepted.']}
        finally:db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    result['owned_database_dropped']=True
    result['test_source_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'result':result['result'],'cases':len(result['cases']),'owned_database_dropped':True}),flush=True)


if __name__=='__main__':main()
