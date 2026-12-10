"""Compare live pending VALUES with a cacheable typed-array query on an owned DB."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import time
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

import psycopg
from psycopg import sql
from sqlalchemy import BigInteger, Integer, bindparam, column, func, select, true, values
from sqlalchemy.dialects.postgresql import ARRAY, UUID as PG_UUID, dialect

from app.db.models import RoomDelivery, RoomDeliveryStream

ROOT = Path(__file__).resolve().parents[1]


def array_query():
    requested = func.unnest(
        bindparam('pending_users', type_=ARRAY(PG_UUID(as_uuid=True))),
        bindparam('pending_afters', type_=ARRAY(BigInteger)),
    ).table_valued(column('user_id', PG_UUID(as_uuid=True)), column('after', BigInteger)).render_derived(name='requested')
    pending = select(RoomDelivery).where(
        RoomDelivery.room_id == bindparam('pending_room', type_=PG_UUID(as_uuid=True)),
        RoomDelivery.user_id == requested.c.user_id,
        RoomDelivery.position > requested.c.after,
    ).order_by(RoomDelivery.position).limit(bindparam('pending_limit', type_=Integer)).lateral('pending')
    return select(pending).select_from(requested.join(pending, true())).order_by(pending.c.user_id, pending.c.position)


ARRAY_QUERY = array_query()


def values_query(room_id, boundaries, limit):
    requested = values(column('user_id', PG_UUID(as_uuid=True)), column('after', BigInteger)).data(list(boundaries.items())).alias('requested')
    pending = select(RoomDelivery).where(RoomDelivery.room_id == room_id,
        RoomDelivery.user_id == requested.c.user_id, RoomDelivery.position > requested.c.after
    ).order_by(RoomDelivery.position).limit(limit).lateral('pending')
    return select(pending).select_from(requested.join(pending, true())).order_by(pending.c.user_id, pending.c.position)


def parameters(room, boundaries, limit):
    pairs = list(boundaries.items())
    return {'pending_room': room, 'pending_users': [p[0] for p in pairs],
            'pending_afters': [p[1] for p in pairs], 'pending_limit': limit}


def sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


async def measure(state):
    from app.db.session import session_factory
    rooms = [UUID(r['id']) for r in state['rooms']]
    results = []
    async with session_factory()() as db:
        await db.connection(execution_options={'isolation_level': 'REPEATABLE READ'})
        for room in rooms:
            heads = dict((await db.execute(select(RoomDeliveryStream.user_id, RoomDeliveryStream.position).where(RoomDeliveryStream.room_id == room))).all())
            users = sorted(heads, key=str)
            foreign = (await db.scalars(select(RoomDeliveryStream.user_id).where(RoomDeliveryStream.room_id != room))).first()
            cases = [
                ('single-unread', {users[0]: 0}, 50),
                ('eight-unread', {u: 0 for u in users[:8]}, 50),
                ('all-unread', {u: 0 for u in users}, 50),
                ('mixed-cursors', {u: max(0, heads[u] - (i % 4) * 31) for i, u in enumerate(users)}, 50),
                ('all-read', heads, 50),
                ('beyond-head', {u: heads[u] + 1 for u in users}, 50),
                ('small-batch', {u: max(0, heads[u] - 3) for u in users}, 2),
                ('foreign-audience', {foreign: 0, uuid4(): 0, users[0]: heads[users[0]]}, 50),
                ('large-int64', {u: 2**53 + 7 for u in users}, 50),
            ]
            for name, boundaries, limit in cases:
                params = parameters(room, boundaries, limit)
                old = values_query(room, boundaries, limit)
                assert old._generate_cache_key() is None
                assert ARRAY_QUERY._generate_cache_key() is not None
                old_rows = [dict(r) for r in (await db.execute(old)).mappings()]
                new_rows = [dict(r) for r in (await db.execute(ARRAY_QUERY, params)).mappings()]
                assert old_rows == new_rows, name
                assert all(r['room_id'] == room and r['user_id'] in boundaries and r['position'] > boundaries[r['user_id']] for r in new_rows)
                assert all(sum(r['user_id'] == u for r in new_rows) <= limit for u in boundaries)
                times = {'values': [], 'arrays': []}
                for repeat in range(6):
                    for kind in (('values', 'arrays') if repeat % 2 == 0 else ('arrays', 'values')):
                        began = time.process_time()
                        q, p = (values_query(room, boundaries, limit), {}) if kind == 'values' else (ARRAY_QUERY, params)
                        rows = [dict(r) for r in (await db.execute(q, p)).mappings()]
                        times[kind].append((time.process_time() - began) * 1000)
                        assert rows == old_rows
                plans = {}
                for kind, q in [('values', old), ('arrays', ARRAY_QUERY.params(**params))]:
                    compiled = q.compile(dialect=dialect())
                    plan = (await db.connection()).exec_driver_sql(
                        'EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ' + str(compiled), compiled.params)
                    plan = (await plan).scalar_one()[0]
                    plans[kind] = plan
                results.append({'room': str(room), 'case': name, 'requested_users': len(boundaries),
                    'limit': limit, 'rows': len(old_rows), 'identical': True, 'row_digest': sha(old_rows),
                    'CPU_ms_samples': times, 'CPU_ms_median': {k: statistics.median(v) for k, v in times.items()},
                    'plans': plans})
        await db.rollback()
    # Isolate compiler CPU from all network waits; baseline really has no key.
    construction = []
    for count in (1, 8, 26):
        boundaries = {uuid4(): i for i in range(count)}
        room = uuid4(); sql_dialect = dialect()
        for kind in ('values', 'arrays'):
            cache = {}
            started = time.process_time()
            for _ in range(500):
                query = values_query(room, boundaries, 50) if kind == 'values' else ARRAY_QUERY
                query._compile_w_cache(dialect=sql_dialect, compiled_cache=cache, column_keys=[], for_executemany=False)
            construction.append({'users': count, 'kind': kind, 'iterations': 500,
                'CPU_seconds': time.process_time() - started, 'cache_entries': len(cache)})
    return {'result': 'pass', 'cases': results, 'compiler_probe': construction,
        'limits': ['18 parity cases on one repeatable-read snapshot per measurement transaction; exact row contents/order and per-user limit.',
                   'Six alternating CPU samples per query/case include Python and driver work, not DB CPU; diagnostic only.',
                   'Pure compiler probe uses a test-local compiled cache and private SQLAlchemy API of the installed version.',
                   'No application source changed; no HTTP capacity or scale gate claimed.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    if args.report.exists(): parser.error('Use a new report')
    parsed = urlsplit(os.environ.get('DATABASE_URL', ''))
    if parsed.hostname not in ('127.0.0.1', 'localhost') or parsed.port != 55432 or parsed.path != '/ma_soi_ux2':
        parser.error('Owned fixture cluster only')
    name = 'ma_soi_delivery_query_' + uuid4().hex[:12]
    env = {**os.environ, 'DATABASE_URL': urlunsplit(parsed._replace(path='/' + name)), 'APP_ENV': 'local'}
    os.environ.update(env)
    admin = urlunsplit(parsed._replace(scheme='postgresql', path='/postgres'))
    with psycopg.connect(admin, autocommit=True) as db:
        db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        try:
            subprocess.run([str(ROOT/'.venv/bin/alembic'), '-c', 'backend/alembic.ini', 'upgrade', 'head'], env=env, cwd=ROOT, check=True, capture_output=True)
            from check_checkpoint_sql3_plans import create_fixture, source_hash
            before = source_hash(); state = asyncio.run(create_fixture(players=25))
            result = asyncio.run(measure(state))
            assert source_hash() == before
            result['backend_source_sha256'] = before
        except Exception as error:
            result = {'result': 'fail', 'error_type': type(error).__name__, 'message': str(error)[:700]}
        finally:
            db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    result['owned_database_dropped'] = True
    result['test_source_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with args.report.open('x') as f: json.dump(result, f, indent=2, default=str); f.write('\n')
    print(json.dumps({k: result[k] for k in result if k not in ('cases', 'compiler_probe', 'limits')}), flush=True)


if __name__ == '__main__': main()
