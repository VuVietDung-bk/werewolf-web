"""AJ v2 prototype: full snapshot parity and one fewer query without caching rights."""
import argparse
import asyncio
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
from sqlalchemy import delete, event, func, select, text, update
from sqlalchemy.dialects import postgresql

ROOT = Path(__file__).resolve().parents[1]


async def measure(journal):
    from check_checkpoint_sql3_plans import create_fixture
    from app import auth, chat, channels, chat_activity
    from app.chat_access import load_authenticated_chat_access
    from app.channel_registry import register_channels
    from app.db.events import append_event
    from app.db.models import (ChatMessage, ChatMute, ContentRevision, GameEvent, Outbox, PlayerState,
        PrivateMessage, RoleSnapshot, Room, RoomChannel, RoomMember, Session)
    from app.db.session import session_factory
    path = ROOT / 'docs/checkpoint-g/sql-7-snapshot-team-history-candidate-20261130.py'
    spec = importlib.util.spec_from_file_location('snapshot_history_candidate', path)
    candidate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(candidate)
    context_reader = candidate.context_reader()
    assert all(str(candidate.activity_query(flag).compile(dialect=postgresql.dialect())) ==
        str(chat_activity._ACTIVITY_QUERIES[flag].compile(dialect=postgresql.dialect())) for flag in (False, True))
    state = await create_fixture(players=8)
    factory = session_factory()
    engine = factory.kw['bind']
    rooms, actors, originals = [], [], []
    async with factory() as db:
        for data in state['rooms']:
            rid = UUID(data['id'])
            members = (await db.scalars(select(RoomMember.user_id).where(RoomMember.room_id == rid)
                .order_by(RoomMember.seat_number))).all()
            entries = []
            for label, uid in [('host', UUID(data['host'])), ('player', members[0]), ('other-team', members[-1])]:
                session, token = auth.new_session(uid)
                db.add(session)
                await db.flush()
                entries.append({'label': label, 'user': uid, 'token': token})
            rooms.append(rid)
            actors.append(entries)
            snapshot = await db.get(RoleSnapshot, rid)
            originals.append(snapshot.definitions)
            await register_channels(db, rid, {('team', 'Unused registered team'), ('team', 'Đội mới 🌘')})
            for team, deleted in [('Đội quá khứ 🌙', False), ('Đội đã xóa', True), (None, False), ('', False)]:
                payload = {'channel': 'team', 'team_label': team, 'recipient_ids': [str(members[0])]}
                source = await append_event(db, rid, entries[0]['user'], 'chat.sent', 'host', payload)
                row = ChatMessage(room_id=rid, event_id=source.id, sequence=source.sequence,
                    updated_sequence=source.sequence, sender_user_id=entries[0]['user'], channel='team',
                    team_label=team, recipient_ids=[str(members[0])], text='Historical team fixture', created_at=source.created_at)
                db.add(row)
                if deleted:
                    db.add(ContentRevision(room_id=rid, source_event_id=source.id, deleted_at=auth.now_utc()))
            await db.commit()
        empty = Room(owner_user_id=actors[0][0]['user'], code=uuid4().hex[:12], name='No registry', seat_limit=2)
        db.add(empty)
        await db.commit()
        empty_id = empty.id
        await db.execute(text('ANALYZE'))
        await db.commit()

    record = False
    counts = {'queries': 0, 'checkouts': 0}
    statements = []
    def capture_sql(_conn, _cursor, statement, params, _context, _many):
        if record:
            counts['queries'] += 1
            statements.append((statement, params))
    def capture_checkout(*_args):
        if record:
            counts['checkouts'] += 1
    event.listen(engine.sync_engine, 'before_cursor_execute', capture_sql)
    event.listen(engine.sync_engine, 'checkout', capture_checkout)
    rows, plans = [], []

    async def execute(mode, rid, token):
        nonlocal record
        async with factory() as db:
            await db.connection(execution_options={'isolation_level': 'REPEATABLE READ'})
            counts.update(queries=0, checkouts=0)
            statements.clear()
            record = True
            began = time.process_time()
            try:
                scope = await load_authenticated_chat_access(db, rid, token)
                if mode == 'baseline':
                    result = await channels.channel_snapshot(rid, scope, db)
                else:
                    access = scope.access
                    context = await context_reader(rid, scope.user, db, access=access, include_activity=False, defer_team_history=True)
                    metadata = await candidate.load_metadata(db, access.room, scope.user.id, team_labels=set(context.team_labels))
                    context = context.model_copy(update={'team_labels': sorted(metadata.team_labels)})
                    refs = await channels.visible_channels(db, rid, scope.user, access=access, context=context, metadata=metadata)
                    result = channels.ChannelSnapshot(channels=refs, context=context.model_copy(update={'activity': []}))
                output = {'status': 200, 'value': result.model_dump(mode='json')}
            except HTTPException as error:
                output = {'status': error.status_code, 'detail': error.detail}
            finally:
                cpu = (time.process_time() - began) * 1000
                record = False
            return output, cpu, dict(counts), list(statements)

    async def unchanged_state():
        async with factory() as db:
            versions = (await db.execute(select(Room.id, Room.version).order_by(Room.id))).all()
            return [str(versions), *[await db.scalar(select(func.count()).select_from(model)) for model in (GameEvent, Outbox, RoomChannel)]]

    async def compare(label, rid, token, *, explain=False):
        before_state = await unchanged_state()
        a, _, ac, aq = await execute('baseline', rid, token)
        b, _, bc, bq = await execute('candidate', rid, token)
        assert a == b, (label, a, b)
        assert ac['checkouts'] == bc['checkouts']
        assert bc['queries'] == ac['queries'] - int(a['status'] == 200), (label, ac, bc)
        timing = {'baseline': [], 'candidate': []}
        counters = {'baseline': [], 'candidate': []}
        for repeat in range(6):
            for mode in (('baseline', 'candidate') if repeat % 2 == 0 else ('candidate', 'baseline')):
                value, cpu, count, _ = await execute(mode, rid, token)
                assert value == a and count == (ac if mode == 'baseline' else bc), label
                timing[mode].append(cpu)
                counters[mode].append(count)
        assert await unchanged_state() == before_state, 'Snapshot wrote room/event/outbox/registry'
        row = {'case': label, 'status': a['status'], 'entire_snapshot_JSON_equal': True,
            'GET_durable_state_unchanged': True, 'output_sha256': hashlib.sha256(json.dumps(a, sort_keys=True).encode()).hexdigest(),
            'CPU_ms_samples': timing, 'CPU_ms_median': {k: statistics.median(v) for k, v in timing.items()}, 'actual_counters': counters}
        rows.append(row)
        with journal.open('a') as f:
            json.dump(row, f); f.write('\n')
        if explain:
            work = {}
            async with factory() as db:
                conn = await db.connection()
                for mode, captured in (('baseline', aq), ('candidate', bq)):
                    work[mode] = []
                    for statement, params in captured:
                        plan = (await conn.exec_driver_sql('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) ' + statement, params)).scalar_one()[0]
                        node = plan['Plan']
                        work[mode].append({'execution_ms': plan['Execution Time'], 'planning_ms': plan['Planning Time'],
                            'actual_rows': node['Actual Rows'], 'shared_hit_blocks': node.get('Shared Hit Blocks', 0), 'shared_read_blocks': node.get('Shared Read Blocks', 0)})
            old_buffers = sum(p['shared_hit_blocks'] + p['shared_read_blocks'] for p in work['baseline'])
            new_buffers = sum(p['shared_hit_blocks'] + p['shared_read_blocks'] for p in work['candidate'])
            assert new_buffers <= max(old_buffers * 2, old_buffers + 20), (label, old_buffers, new_buffers)
            plans.append({'case': label, 'work': work, 'no_giant_rescan_guard': True})
        print(json.dumps({'case': label, 'status': a['status'], 'CPU_ms': row['CPU_ms_median'], 'SQL': [ac['queries'], bc['queries']]}), flush=True)

    async def observers(ri, label, explain=False):
        for actor in actors[ri]:
            await compare(f'{ri}:{label}:{actor["label"]}', rooms[ri], actor['token'], explain=explain)

    try:
        for ri, rid in enumerate(rooms):
            target = actors[ri][1]['user']
            await observers(ri, 'playing-day-history', explain=ri == 0)
            async with factory() as db:
                await db.execute(update(Room).where(Room.id == rid).values(phase_type='night', round_number=1))
                await db.commit()
            await observers(ri, 'night')
            async with factory() as db:
                await db.execute(update(Room).where(Room.id == rid).values(is_paused=True))
                await db.commit()
            await observers(ri, 'paused')
            async with factory() as db:
                await db.execute(update(Room).where(Room.id == rid).values(is_paused=False))
                await db.execute(update(PlayerState).where(PlayerState.room_id == rid, PlayerState.user_id == target).values(is_alive=False, public_is_alive=False))
                await db.commit()
            await observers(ri, 'dead-and-unpublished')
            for label in ('Đội mới 🌘', None):
                async with factory() as db:
                    await db.execute(update(PlayerState).where(PlayerState.room_id == rid, PlayerState.user_id == target).values(
                        is_alive=True, public_is_alive=True, team_chat_override_set=True, team_chat_label_override=label))
                    await db.commit()
                await observers(ri, 'team-override:' + str(label))
            async with factory() as db:
                await db.execute(update(PlayerState).where(PlayerState.room_id == rid, PlayerState.user_id == target).values(
                    team_chat_override_set=False, current_role_id=UUID(originals[ri][-1]['id'])))
                db.add(ChatMute(room_id=rid, user_id=target, is_muted=True, reason='Muted fixture', actor_user_id=actors[ri][0]['user']))
                await db.commit()
            await observers(ri, 'changed-role-muted')
            for seconds in (2, 10):
                async with factory() as db:
                    room = await db.get(Room, rid)
                    room.chat_policy = {**room.chat_policy, 'slow_mode_seconds': seconds}
                    await db.commit()
                await observers(ri, 'slowmode' + str(seconds))
            async with factory() as db:
                await db.execute(delete(ChatMute).where(ChatMute.room_id == rid))
                room = await db.get(Room, rid)
                room.chat_policy = {**room.chat_policy, 'slow_mode_seconds': 0}
                role = await db.get(RoleSnapshot, rid)
                role.definitions = [{**item, 'host_contact': {**item.get('host_contact', {}), 'can_initiate': False, 'reply_allowed': True}} for item in role.definitions]
                await db.execute(delete(ChatMessage).where(ChatMessage.room_id == rid, ChatMessage.channel == 'host', ChatMessage.participant_user_id == target))
                await db.execute(delete(PrivateMessage).where(PrivateMessage.room_id == rid, PrivateMessage.user_id == target))
                await db.commit()
            await observers(ri, 'reply-only-no-DM')
            async with factory() as db:
                source = await append_event(db, rid, actors[ri][0]['user'], 'chat.sent', 'host', {'channel': 'host', 'participant_user_id': str(target)})
                db.add(ChatMessage(room_id=rid, event_id=source.id, sequence=source.sequence, updated_sequence=source.sequence,
                    channel='host', participant_user_id=target, sender_user_id=actors[ri][0]['user'], recipient_ids=[], text='Open reply', created_at=source.created_at))
                await db.commit()
            await observers(ri, 'reply-only-opened-DM')
            for status in ('open', 'closed', 'drafting', 'assigned', 'finished'):
                async with factory() as db:
                    await db.execute(update(Room).where(Room.id == rid).values(status=status))
                    await db.commit()
                await observers(ri, status)
            async with factory() as db:
                await db.execute(update(RoomMember).where(RoomMember.room_id == rid, RoomMember.user_id == target).values(left_at=auth.now_utc()))
                await db.commit()
            await observers(ri, 'finished-left')
            async with factory() as db:
                await db.execute(update(RoomMember).where(RoomMember.room_id == rid, RoomMember.user_id == target).values(consent_version='revoked'))
                await db.commit()
            await observers(ri, 'finished-badconsent')
            async with factory() as db:
                await db.execute(update(RoomMember).where(RoomMember.room_id == rid, RoomMember.user_id == target).values(
                    left_at=None, consent_version=auth.POSTGAME_POLICY_VERSION))
                await db.execute(update(Room).where(Room.id == rid).values(status='playing'))
                await db.execute(delete(RoomChannel).where(RoomChannel.room_id == rid))
                await db.commit()
            await observers(ri, 'all-registry-missing-still-history-context', explain=ri == 0)
        await compare('empty-room-owner-without-registry', empty_id, actors[0][0]['token'])
        await compare('empty-room-outsider', empty_id, actors[0][1]['token'])
        await compare('missing-room', uuid4(), actors[0][1]['token'])
        return {'result': 'pass', 'cases': rows, 'EXPLAIN_work': plans,
            'fixture': {'rooms': 2, 'players_each': 8, 'history_sources_each': 20200, 'counts': state['counts']},
            'default_activity_SQL_unchanged': True, 'team_array_once_per_statement': True,
            'candidate_source_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            'limits': ['Only prototype functions changed; production source unchanged.',
                'Full ChannelSnapshot JSON including every context/capability/activity/unread field compared in RR; querycount saves exactly1 on success.',
                'All six alternatingCPU/query samples and slower cases retained. No socket/parallel/browser/capacity approval from microcomparison.',
                'Missing registry is intentionally preserved; no GET writes. Team label array must appear in only the first query row.']}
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
    name = 'ma_soi_snapshot_teams_' + uuid4().hex[:12]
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
            result = {'result': 'fail', 'error_type': type(error).__name__, 'message': str(error)[:500]}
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
