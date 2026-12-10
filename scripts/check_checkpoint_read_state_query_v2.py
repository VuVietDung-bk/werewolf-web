"""AI v2 real-PG one-query badge prototype with denied-work guard; compare errors and private unread IDs."""
import argparse
import asyncio
from datetime import timedelta
import hashlib
import importlib.util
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
from fastapi import HTTPException
from sqlalchemy import delete, event, select, text, update
from sqlalchemy.dialects import postgresql

ROOT = Path(__file__).resolve().parents[1]


async def measure(journal):
    from check_checkpoint_sql3_plans import create_fixture
    from app import auth, chat_reads
    from app.chat_access import load_authenticated_chat_access
    from app.db.events import append_event
    from app.db.models import (ChannelRead, ChatMessage, RoleRequest, RoleSnapshot, Room,
        RoomChannel, RoomDeliveryStream, RoomMember, Session)
    from app.db.session import session_factory
    from app.db.pool_config import PoolSettings
    path = ROOT / 'docs/checkpoint-g/sql-7-read-state-query-candidate-v2-20261130.py'
    spec = importlib.util.spec_from_file_location('badge_query_candidate', path)
    candidate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(candidate)
    original_sql = str(chat_reads._UNREAD_QUERY.compile(dialect=postgresql.dialect()))
    assert original_sql == str(candidate.unread_query().compile(dialect=postgresql.dialect()))
    state = await create_fixture(players=8)
    factory = session_factory()
    engine = factory.kw['bind']
    rooms, actors = [], []
    async with factory() as db:
        for ri, data in enumerate(state['rooms']):
            rid = UUID(data['id'])
            people = (await db.scalars(select(RoomMember.user_id).where(RoomMember.room_id == rid)
                .order_by(RoomMember.seat_number))).all()
            entries = []
            for label, uid in [('host', UUID(data['host'])), ('player', people[0]), ('other-player', people[-1])]:
                session, token = auth.new_session(uid)
                db.add(session)
                await db.flush()
                entries.append({'label': label, 'user': uid, 'token': token, 'session': session.id, 'expires': session.expires_at})
            rooms.append(rid)
            actors.append(entries)
        empty = Room(owner_user_id=actors[0][0]['user'], code=uuid4().hex[:12], name='Empty badge scope', seat_limit=2)
        db.add(empty)
        await db.commit()
        empty_id = empty.id
    record = False
    counts = {'queries': 0, 'checkouts': 0}
    captured = []
    def capture_sql(_conn, _cursor, statement, parameters, _context, _many):
        if record:
            counts['queries'] += 1
            captured.append((statement, parameters))
    def capture_checkout(*_args):
        if record:
            counts['checkouts'] += 1
    event.listen(engine.sync_engine, 'before_cursor_execute', capture_sql)
    event.listen(engine.sync_engine, 'checkout', capture_checkout)
    results, plans, extra = [], [], []

    async def baseline(db, rid, token):
        scope = await load_authenticated_chat_access(db, rid, token)
        access = scope.access
        return set() if access.room.status == 'finished' else await chat_reads.unread_channels(db, rid, scope.user.id)

    async def execute(fn, rid, token):
        nonlocal record
        async with factory() as db:
            await db.connection()
            counts.update(queries=0, checkouts=0)
            captured.clear()
            record = True
            start = time.process_time()
            try:
                value = await fn(db, rid, token)
                output = {'status': 200, 'unread_channel_ids': sorted(str(cid) for cid in value)}
            except HTTPException as error:
                output = {'status': error.status_code, 'detail': error.detail}
            finally:
                cpu = (time.process_time() - start) * 1000
                record = False
            return output, cpu, dict(counts), list(captured)

    async def compare(label, rid, token, *, explain=False):
        a, _, ac, aq = await execute(baseline, rid, token)
        b, _, bc, bq = await execute(candidate.read_state, rid, token)
        assert a == b, (label, a, b)
        assert ac['checkouts'] == bc['checkouts']
        assert bc['queries'] <= ac['queries']
        if a['status'] == 200:
            assert bc['queries'] == 1
            async with factory() as db:
                known = {str(cid) for cid in (await db.scalars(select(RoomChannel.id).where(RoomChannel.room_id == rid))).all()}
            assert set(a['unread_channel_ids']) <= known
        times = {'baseline': [], 'candidate': []}
        counters = {'baseline': [], 'candidate': []}
        for repeat in range(6):
            for mode in (('baseline', 'candidate') if repeat % 2 == 0 else ('candidate', 'baseline')):
                output, cpu, count, _ = await execute(baseline if mode == 'baseline' else candidate.read_state, rid, token)
                assert output == a and count == (ac if mode == 'baseline' else bc), label
                times[mode].append(cpu)
                counters[mode].append(count)
        row = {'case': label, 'status': a['status'], 'unread_count': len(a.get('unread_channel_ids', [])),
            'identical_response_and_error': True,
            'response_sha256': hashlib.sha256(json.dumps(a, sort_keys=True).encode()).hexdigest(),
            'CPU_ms_samples': times, 'CPU_ms_median': {k: statistics.median(v) for k, v in times.items()}, 'actual_counters': counters}
        results.append(row)
        with journal.open('a') as f:
            json.dump(row, f); f.write('\n')
        if explain and aq:
            work = {}
            async with factory() as db:
                connection = await db.connection()
                for mode, statements in (('baseline', aq), ('candidate', bq)):
                    work[mode] = []
                    for statement, params in statements:
                        plan = (await connection.exec_driver_sql('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) ' + statement, params)).scalar_one()[0]
                        root = plan['Plan']
                        def compact(node):
                            return {k: node[k] for k in ('Node Type','Relation Name','Subplan Name','Actual Rows','Actual Loops') if k in node} | {'Plans': [compact(c) for c in node.get('Plans',[])]}
                        def nodes(node):
                            yield node
                            for child in node.get('Plans',[]):yield from nodes(child)
                        if mode=='candidate' and a['status']!=200:
                            assert all(n.get('Actual Loops',0)==0 for n in nodes(root) if n.get('Relation Name') in
                                ('room_channels','channel_reads','chat_messages','private_messages','notice_messages','vote_activity','role_requests','room_deliveries')), 'Denied badge query evaluated unread sources'
                        work[mode].append({'rows': root['Actual Rows'], 'execution_ms': plan['Execution Time'], 'planning_ms': plan['Planning Time'],
                            'shared_hit_blocks': root.get('Shared Hit Blocks', 0), 'shared_read_blocks': root.get('Shared Read Blocks', 0), 'plan_shape': compact(root)})
            old_buffers = sum(p['shared_hit_blocks'] + p['shared_read_blocks'] for p in work['baseline'])
            new_buffers = sum(p['shared_hit_blocks'] + p['shared_read_blocks'] for p in work['candidate'])
            assert new_buffers <= max(old_buffers * 2, old_buffers + 20), (label, 'possible rescan', old_buffers, new_buffers)
            plans.append({'case': label, 'work': work, 'no_giant_rescan_buffer_guard': True})
        print(json.dumps({'case': label, 'status': a['status'], 'unread': row['unread_count'],
            'CPU_ms': row['CPU_ms_median'], 'SQL': [ac['queries'], bc['queries']]}), flush=True)
        return a

    async def acknowledgements(rid, fraction):
        async with factory() as db:
            await db.execute(delete(ChannelRead).where(ChannelRead.room_id == rid))
            channels = (await db.scalars(select(RoomChannel.id).where(RoomChannel.room_id == rid))).all()
            streams = (await db.scalars(select(RoomDeliveryStream).where(RoomDeliveryStream.room_id == rid))).all()
            for stream in streams:
                for cid in channels:
                    db.add(ChannelRead(room_id=rid, user_id=stream.user_id, channel_id=cid, position=int(stream.position * fraction)))
            await db.commit()

    try:
        for ri, rid in enumerate(rooms):
            for ack_name, fraction in [('no-ACK', 0), ('partial-ACK', .5), ('all-ACK', 1)]:
                await acknowledgements(rid, fraction)
                for actor in actors[ri]:
                    value = await compare(f'{ri}:{ack_name}:{actor["label"]}', rid, actor['token'], explain=ri == 0)
                    if fraction == 1:
                        assert value['unread_channel_ids'] == []
            for status in ('open', 'closed', 'drafting', 'assigned', 'playing', 'finished'):
                async with factory() as db:
                    await db.execute(update(Room).where(Room.id == rid).values(status=status))
                    await db.commit()
                for actor in actors[ri][:2]:
                    value = await compare(f'{ri}:phase-{status}:{actor["label"]}', rid, actor['token'])
                    if status == 'finished':
                        assert not value['unread_channel_ids']
            target = actors[ri][1]
            for status in ('playing', 'finished'):
                for mutation in ('left', 'badconsent'):
                    async with factory() as db:
                        await db.execute(update(Room).where(Room.id == rid).values(status=status))
                        await db.execute(update(RoomMember).where(RoomMember.room_id == rid, RoomMember.user_id == target['user']).values(
                            left_at=auth.now_utc() if mutation == 'left' else None,
                            consent_version='revoked' if mutation == 'badconsent' else auth.POSTGAME_POLICY_VERSION))
                        await db.commit()
                    await compare(f'{ri}:{status}:{mutation}', rid, target['token'], explain=ri==0)
            async with factory() as db:
                await db.execute(update(RoomMember).where(RoomMember.room_id == rid, RoomMember.user_id == target['user']).values(
                    left_at=None, consent_version=auth.POSTGAME_POLICY_VERSION))
                await db.execute(update(Room).where(Room.id == rid).values(status='playing'))
                await db.commit()
            for label, token in [('missing-cookie', None), ('invalid-cookie', 'invalid'), ('outsider', actors[1-ri][1]['token'])]:
                await compare(f'{ri}:{label}', rid, token, explain=ri==0 and token is not None)
            await compare(f'{ri}:valid-cookie-missing-room', uuid4(), target['token'], explain=ri==0)
            for mutation in ('revoked-session', 'expired-session'):
                async with factory() as db:
                    values = {'revoked_at': auth.now_utc()} if mutation == 'revoked-session' else {'expires_at': auth.now_utc() - timedelta(days=1)}
                    await db.execute(update(Session).where(Session.id == target['session']).values(**values))
                    await db.commit()
                await compare(f'{ri}:{mutation}', rid, target['token'])
                await compare(f'{ri}:{mutation}:missing-room', uuid4(), target['token'])
                async with factory() as db:
                    await db.execute(update(Session).where(Session.id == target['session']).values(revoked_at=None, expires_at=target['expires']))
                    await db.commit()
            # A reviewed role request uses its latest event, not just creation.
            await acknowledgements(rid, 1)
            async with factory() as db:
                role = (await db.get(RoleSnapshot, rid)).definitions[0]
                source = await append_event(db, rid, target['user'], 'role.request_submitted', 'host', {'request': {'user_id': str(target['user'])}})
                request = RoleRequest(room_id=rid, user_id=target['user'], role_id=UUID(role['id']), role_name=role['name'],
                    event_id=source.id, sequence=source.sequence, updated_sequence=source.sequence,
                    phase_type='day', round_number=0, text='Fresh request')
                db.add(request)
                await db.commit()
                request_id = request.id
            await compare(f'{ri}:new-request-host', rid, actors[ri][0]['token'], explain=ri == 0)
            await compare(f'{ri}:new-request-self', rid, target['token'])
            async with factory() as db:
                revised = await append_event(db, rid, actors[ri][0]['user'], 'role.request_reviewed', 'host', {'request': {'user_id': str(target['user'])}})
                request = await db.get(RoleRequest, request_id)
                request.updated_sequence = revised.sequence
                request.reply_text = 'Host reply'
                await db.commit()
            await compare(f'{ri}:reviewed-request-player', rid, target['token'], explain=ri == 0)
            extra.append({'room': ri, 'fresh_session_membership_phase_and_request_changes_observed': True})
        await compare('owner-empty-room-without-role/member/stream', empty_id, actors[0][0]['token'])
        await compare('nonowner-empty-room', empty_id, actors[0][1]['token'])
        return {'result': 'pass', 'cases': results, 'EXPLAIN_work': plans, 'extra_semantics': extra,
            'fixture': {'rooms': 2, 'players_each': 8, 'history_sources_each': 20200, 'counts': state['counts'],
                'pool': PoolSettings.from_env().report()}, 'default_unread_SQL_unchanged': True,
            'candidate_source_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            'limits': ['Compare only the endpoint response/error, not unused full ORM columns; other chat access remains unchanged.',
                'Fresh clock/session and membership from SQL, actor only from validated session. Existing membership predicate reused by prototype.',
                'Six alternating samples every case, including slower results. Query CPU on pre-checked-out connection; not throughput/DOM/capacity.',
                'Longhistory fixture has common/team/DM/private/notice and edits/deletes/UUIDcollision; role-request source/review added separately.']}
    finally:
        record = False
        event.remove(engine.sync_engine, 'before_cursor_execute', capture_sql)
        event.remove(engine.sync_engine, 'checkout', capture_checkout)
        await engine.dispose()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report', type=Path, required=True)
    args = p.parse_args()
    if args.report.exists():
        p.error('Choose a new report')
    parsed = urlsplit(os.environ.get('DATABASE_URL', ''))
    if parsed.hostname not in ('127.0.0.1', 'localhost') or parsed.port != 55432 or parsed.path != '/ma_soi_ux2':
        p.error('Owned55432base only')
    name = 'ma_soi_read_badges_' + uuid4().hex[:12]
    env = {**os.environ, 'DATABASE_URL': urlunsplit(parsed._replace(path='/' + name)), 'APP_ENV': 'local',
        'DB_POOL_SIZE': '1', 'DB_POOL_MAX_OVERFLOW': '0', 'APP_ORIGINS': 'http://localhost:5173'}
    os.environ.update(env)
    from check_checkpoint_sql3_plans import source_hash
    original = source_hash()
    with psycopg.connect(urlunsplit(parsed._replace(scheme='postgresql', path='/postgres')), autocommit=True) as db:
        db.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(name)))
        try:
            subprocess.run([str(ROOT / '.venv/bin/alembic'), '-c', 'backend/alembic.ini', 'upgrade', 'head'], cwd=ROOT, env=env, check=True, capture_output=True)
            result = asyncio.run(measure(args.report.with_suffix('.cases.jsonl')))
            assert source_hash() == original
        except Exception as error:
            import traceback
            traceback.print_exc()
            result = {'result': 'fail', 'error_type': type(error).__name__, 'message': str(error)[:600]}
        finally:
            db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    result.update(backend_source_sha256=original, backend_source_unchanged=source_hash() == original,
        owned_database_dropped=True, test_source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    with args.report.open('x') as f:
        json.dump(result, f, indent=2, default=str); f.write('\n')
    print(json.dumps({'result': result['result'], 'cases': len(result.get('cases', [])), 'error': result.get('message')}), flush=True)
    if result['result'] != 'pass':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
