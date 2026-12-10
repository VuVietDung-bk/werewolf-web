"""Controlled metadata parity/plans: small fresh tables, JIT and ANALYZE."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import time
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import httpx
import psycopg
from psycopg import sql
from sqlalchemy import event, text

ROOT = Path(__file__).resolve().parents[1]
TABLES = ['room_channels', 'room_deliveries', 'game_events', 'chat_messages',
          'private_messages', 'notice_messages', 'role_requests', 'vote_activity',
          'channel_reads', 'room_members', 'rooms']


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


async def measure(journal):
    from load_checkpoint_g import seed
    from app.channels import channel_snapshot
    from app.db.models import User
    from app.db.session import session_factory
    from app.main import app
    factory = session_factory(); engine = factory.kw['bind']; captured = []
    def before(conn, cursor, statement, parameters, context, many):
        if 'metadata_activity' in statement: captured.append((statement, parameters))
    event.listen(engine.sync_engine, 'before_cursor_execute', before)
    rooms = await seed(2, 25); room = rooms[0]; cases = []; phases = []

    async def relation_stats(db):
        return [dict(r) for r in (await db.execute(text('''SELECT c.relname, c.reltuples,
            s.n_live_tup, s.last_analyze, s.last_autoanalyze FROM pg_class c
            JOIN pg_stat_user_tables s ON s.relid=c.oid WHERE c.relname=ANY(:tables) ORDER BY c.relname'''), {'tables': TABLES})).mappings()]

    async def one(phase, actor, name):
        samples = {}; plans = {}; outputs = []
        from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
        from sqlalchemy.pool import NullPool
        from app.db.session import database_url
        case_engine = create_async_engine(database_url(), poolclass=NullPool)
        case_factory = async_sessionmaker(case_engine, expire_on_commit=False)
        event.listen(case_engine.sync_engine, 'before_cursor_execute', before)
        async with case_factory() as db:
            await db.connection(execution_options={'isolation_level': 'REPEATABLE READ'})
            await db.execute(text("SET LOCAL statement_timeout='20000ms'"))
            user = await db.get(User, actor.id)
            # One new physical connection per case avoids inheriting prepared
            # history from other actors/data phases. Warm auto naturally first.
            await db.execute(text('SET LOCAL plan_cache_mode=auto'))
            await db.execute(text('SET LOCAL jit=on'))
            for _ in range(12):
                await channel_snapshot(room.id, user, db)
            for cache_mode in ('auto', 'force_custom_plan', 'force_generic_plan'):
                await db.execute(text('SET LOCAL plan_cache_mode=' + cache_mode))
                for iteration in range(4):
                    for setting in (('on', 'off') if iteration % 2 == 0 else ('off', 'on')):
                        key = cache_mode + ':' + setting
                        await db.execute(text('SET LOCAL jit=' + setting))
                        begin = len(captured); started = time.perf_counter()
                        value = await channel_snapshot(room.id, user, db)
                        samples.setdefault(key, []).append((time.perf_counter()-started)*1000)
                        outputs.append(value.model_dump(mode='json'))
                        assert len(captured)-begin == 1
                        if iteration == 3:
                            statement, params = captured[-1]
                            raw = (await (await db.connection()).exec_driver_sql(
                                'EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) '+statement, params)).scalar_one()[0]
                            safe = json.loads(re.sub(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',
                                                    '<fixture-uuid>', json.dumps(raw)))
                            plans[key] = {'planning_ms': raw['Planning Time'], 'execution_ms': raw['Execution Time'],
                                'total_cost': raw['Plan']['Total Cost'], 'JIT': raw.get('JIT'),
                                'shared_hit_blocks': raw['Plan'].get('Shared Hit Blocks', 0),
                                'fingerprint': hashlib.sha256(statement.encode()).hexdigest()[:16], 'plan': safe}
            assert all(o == outputs[0] for o in outputs)
            prepared = (await db.execute(text('SELECT coalesce(sum(generic_plans),0),coalesce(sum(custom_plans),0) FROM pg_prepared_statements'))).one()
        event.remove(case_engine.sync_engine, 'before_cursor_execute', before)
        await case_engine.dispose()
        cases.append({'phase': phase, 'actor': name, 'parity': True, 'semantic_sha256': digest(outputs[0]),
                      'wall_ms_samples': samples, 'wall_ms_median': {k: statistics.median(v) for k,v in samples.items()},
                      'plans': plans, 'prepared_plan_totals': list(prepared)})
        with journal.open('a') as progress:
            json.dump(cases[-1], progress, default=str); progress.write('\n')
        print('metadata JIT probe', phase, name, {k: round(statistics.median(v),3) for k,v in samples.items()}, flush=True)

    try:
        # Own disposable tables only: freeze auto-statistics during this controlled
        # experiment; no autovacuum/server/default changes in the actual load run.
        async with factory() as db:
            for table in TABLES: await db.execute(text('ALTER TABLE '+table+' SET (autovacuum_enabled=false)'))
            await db.commit()
        for phase in ('fresh-empty', 'small-history', 'sparse-reads', 'full-reads', 'analyzed-history'):
            if phase == 'small-history':
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test', trust_env=False) as client:
                    for i in range(150):
                        sender = room.players[i%25]
                        body = {'client_request_id': str(uuid4()), 'text': f'JIT fixture {i}',
                                'channel': ('common', 'team', 'host')[i%3]}
                        response = await client.post(room.v1+'/chat/messages', json=body,
                            headers={'Origin':'http://localhost:5173', 'Cookie':'ma_soi_session='+sender.cookie})
                        assert response.status_code == 200, response.status_code
            if phase in ('sparse-reads', 'full-reads'):
                async with factory() as db:
                    channel_filter = "AND c.kind='common'" if phase == 'sparse-reads' else ''
                    await db.execute(text("""INSERT INTO channel_reads(room_id,user_id,channel_id,position)
                        SELECT d.room_id,d.user_id,c.id,max(d.position)
                        FROM room_deliveries d JOIN room_channels c
                          ON c.room_id=d.room_id AND c.id=(d.channel_ids->>0)::uuid
                        WHERE jsonb_array_length(d.channel_ids)=1 """ + channel_filter + """
                        GROUP BY d.room_id,d.user_id,c.id
                        ON CONFLICT(room_id,user_id,channel_id) DO UPDATE SET position=EXCLUDED.position"""))
                    await db.commit()
            if phase == 'analyzed-history':
                async with factory() as db:
                    await db.execute(text('ANALYZE')); await db.commit()
            async with factory() as db: before_stats = await relation_stats(db)
            for actor, name in ((room.players[0], 'actor'), (room.host, 'host')): await one(phase, actor, name)
            async with factory() as db: after_stats = await relation_stats(db)
            phases.append({'phase': phase, 'relation_stats_before': before_stats, 'relation_stats_after': after_stats})
        return {'result':'pass','cases':cases,'phases':phases,'limits':[
            'Own two-room25player fixture, fresh empty then150common/team/DM messages from25players (6each), sparse/full read checkpoints, then explicit ANALYZE.',
            'Per-table autovacuum disabled only in this disposable diagnostic to freeze statistics; never altered in load/production.',
            'Fresh physical connection per actor/case, auto warm12calls, then auto/custom/generic each JIT on/off4alternating samples in one repeatable-read snapshot. Full output parity.',
            'Query elapsed/plans isolate settings and statistics; no HTTP SLO or capacity acceptance. SQL/params/cookies not persisted.',
            'Prepared-plan totals cover all prepared statements on the connection, not just metadata.']}
    finally:
        event.remove(engine.sync_engine,'before_cursor_execute',before)
        await engine.dispose()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    if args.report.exists():parser.error('Use a new report')
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('127.0.0.1','localhost') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':parser.error('Owned cluster only')
    name='ma_soi_metadata_jit_'+uuid4().hex[:12]
    env={**os.environ,'DATABASE_URL':urlunsplit(parsed._replace(path='/'+name)),'APP_ENV':'local'};os.environ.update(env)
    with psycopg.connect(urlunsplit(parsed._replace(scheme='postgresql',path='/postgres')),autocommit=True) as db:
        db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        try:
            subprocess.run([str(ROOT/'.venv/bin/alembic'),'-c','backend/alembic.ini','upgrade','head'],cwd=ROOT,env=env,check=True,capture_output=True)
            from check_checkpoint_sql3_plans import source_hash
            original=source_hash();journal=args.report.with_suffix('.cases.jsonl');assert not journal.exists();result=asyncio.run(measure(journal));assert source_hash()==original
            result['backend_source_sha256']=original
        except Exception as error:result={'result':'fail','error_type':type(error).__name__,'message':str(error)[:500]}
        finally:db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    result['partial_case_journal']=args.report.with_suffix('.cases.jsonl').name
    result['owned_database_dropped']=True;result['test_source_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with args.report.open('x') as f:json.dump(result,f,indent=2,default=str);f.write('\n')
    print(json.dumps({'result':result['result'],'cases':len(result.get('cases',[])),'error_type':result.get('error_type'),'message':result.get('message'),'owned_database_dropped':True}),flush=True)


if __name__=='__main__':main()
