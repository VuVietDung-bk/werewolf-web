"""18 long-history parity/plans for the measured metadata CTE candidate."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import subprocess
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]


async def measure(state):
    from app import channel_metadata as metadata
    import check_checkpoint_unread_split as probe
    from check_checkpoint_metadata_fence import fence_query
    original_builder = metadata._metadata_query
    original_unread = metadata._UNREAD_QUERY
    original_queries = metadata._METADATA_QUERIES
    original_prototype = probe._split_unread_query
    # Reuse the established 18-case fixture and EXPLAIN collector. Change only
    # its test-local candidate builder; the unread predicates stay byte-for-byte
    # the application's current expression, no split/rewrite applied here.
    probe._split_unread_query = lambda: original_unread
    metadata._metadata_query = lambda expanded, unread: fence_query(expanded, unread, mode='both')
    try:
        result = await probe.measure(state)
        assert metadata._UNREAD_QUERY is original_unread
        assert metadata._METADATA_QUERIES is original_queries
        result['limits'] = [
            '18cases on two rooms25players,40400sources plus corrections, long delivery/read history and explicit ANALYZE.',
            'Same repeatable-read snapshot per case, three alternating function calls and EXPLAIN for current subqueries versus both scoped materialized CTEs.',
            'Reuse the established helper collector only; its unread prototype hook returns the unchanged app expression.',
            'Includes actor/host all-unread/tail/all-read, changed team and finished scope; exact full snapshot parity and identical SQL counts.',
            'No long-history role-request/vote rows: full backend/browser/fault/load validation required after any adoption.',
            'Warm-cache function/plan measurement, not HTTP latency/capacity. No app file changes or runtime defaults changed.']
        return result
    finally:
        metadata._metadata_query = original_builder
        metadata._UNREAD_QUERY = original_unread
        metadata._METADATA_QUERIES = original_queries
        probe._split_unread_query = original_prototype


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    if args.report.exists(): parser.error('Use a new report')
    parsed = urlsplit(os.environ.get('DATABASE_URL', ''))
    if parsed.hostname not in ('localhost', '127.0.0.1') or parsed.port != 55432 or parsed.path != '/ma_soi_ux2':
        parser.error('Owned cluster only')
    name = 'ma_soi_metadata_fence_history_' + uuid4().hex[:12]
    env = {**os.environ, 'DATABASE_URL': urlunsplit(parsed._replace(path='/' + name)), 'APP_ENV': 'local'}
    os.environ.update(env)
    with psycopg.connect(urlunsplit(parsed._replace(scheme='postgresql', path='/postgres')), autocommit=True) as db:
        db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        try:
            subprocess.run([str(ROOT/'.venv/bin/alembic'), '-c', 'backend/alembic.ini', 'upgrade', 'head'], cwd=ROOT, env=env, check=True, capture_output=True)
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
    result['helpers_sha256'] = {name: hashlib.sha256((ROOT/'scripts'/name).read_bytes()).hexdigest() for name in (
        'check_checkpoint_metadata_fence.py', 'check_checkpoint_unread_split.py', 'check_checkpoint_sql3_plans.py')}
    with args.report.open('x') as f: json.dump(result, f, indent=2); f.write('\n')
    print(json.dumps({'result': result['result'], 'cases': len(result.get('cases', [])), 'error_type': result.get('error_type'), 'owned_database_dropped': True}), flush=True)


if __name__ == '__main__': main()
