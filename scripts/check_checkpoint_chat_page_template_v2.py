"""AG2 v2 retains callback identity during teardown and checks extra dynamic limits."""
import argparse
import asyncio
from datetime import timedelta
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import time
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import psycopg
from psycopg import sql
from fastapi import HTTPException
from sqlalchemy import event, select, text, update

ROOT = Path(__file__).resolve().parents[1]


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def normalize_sql(statement, parameters):
    names = re.findall(r'%\(([^)]+)\)s', statement)
    def value(v):
        return v.obj if hasattr(v, 'obj') else v
    return re.sub(r'%\([^)]+\)s', '?', statement), [value(parameters[n]) for n in names]


async def measure(journal):
    from app import chat
    from app.auth import now_utc, POSTGAME_POLICY_VERSION
    from app.chat_access import load_chat_access
    from app.db.events import append_event
    from app.db.models import (ChatMessage, ContentRevision, GameEvent, PrivateMessage,
        RoleRequest, Room, RoomMember, RoleSnapshot, User)
    from app.db.session import session_factory
    from load_checkpoint_g import seed
    path = ROOT / 'docs/checkpoint-g/sql-7-chat-page-template-candidate-20261129.py'
    spec = importlib.util.spec_from_file_location('chat_template_candidate', path)
    candidate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(candidate)
    reader = candidate.candidate_reader()
    factory = session_factory()
    engine = factory.kw['bind']
    rooms = await seed(2, 8)
    anchors = {}
    fixture_counts = []
    async with factory() as db:
        for ri, room in enumerate(rooms):
            definitions = (await db.get(RoleSnapshot, room.id)).definitions
            sources = []
            collision = uuid4()
            for index in range(60):
                slot = index % 5
                player = room.players[(index // 5) % 8]
                kind = 'role.request_submitted' if slot == 4 else 'player.private_message_sent' if slot == 3 else 'chat.sent'
                payload = {'phase_type': 'day', 'round_number': 0, 'channel': ('common', 'team', 'host')[slot] if slot < 3 else 'host',
                    'team_label': player.team if slot == 1 else None,
                    'recipient_ids': [str(p.id) for p in room.players if p.team == player.team],
                    'participant_user_id': str(player.id), 'recipient_user_id': str(player.id),
                    'request': {'user_id': str(player.id)}}
                source = await append_event(db, room.id, room.host.id, kind, 'room' if slot == 0 else 'host', payload)
                common = {'id': collision if index in (0, 3, 4) else uuid4(), 'room_id': room.id, 'event_id': source.id,
                    'sequence': source.sequence, 'updated_sequence': source.sequence,
                    'text': f'Fixture{ri}-{index} 🙂', 'created_at': source.created_at}
                if slot < 3:
                    row = ChatMessage(**common, channel=payload['channel'], team_label=payload['team_label'],
                        participant_user_id=player.id if slot == 2 else None,
                        recipient_ids=payload['recipient_ids'] if slot == 1 else [], sender_user_id=room.host.id)
                elif slot == 3:
                    row = PrivateMessage(**common, user_id=player.id, sender_user_id=room.host.id)
                else:
                    row = RoleRequest(**common, user_id=player.id, role_id=definitions[0]['id'],
                        role_name='Fixture role', phase_type='day', round_number=0)
                db.add(row)
                await db.flush()
                sources.append(row)
                anchors.setdefault((ri, 'common'), ('chat', sources[0].id))
                if slot == 1 and player.team == 'Đội A':
                    anchors.setdefault((ri, 'team'), ('chat', row.id))
                if slot == 3 and player.id == room.players[0].id:
                    anchors.setdefault((ri, 'host'), ('private_message', row.id))
            # Edit and delete each source type; events remain immutable history.
            for index, row in enumerate(sources[:10]):
                deleted = index % 2 == 0
                revision = await append_event(db, room.id, room.host.id, 'content.revision_decided', 'host',
                    {'request': {'source_event_id': str(row.event_id), 'action': 'delete' if deleted else 'edit'},
                     'new_text': None if deleted else 'Edited fixture'})
                row.updated_sequence = revision.sequence
                db.add(ContentRevision(room_id=room.id, source_event_id=row.event_id,
                    current_text=None if deleted else 'Edited fixture',
                    edited_at=None if deleted else now_utc(), deleted_at=now_utc() if deleted else None))
            await db.flush()
            fixture_counts.append({'room': ri, 'sources': len(sources), 'revisions': 10,
                'source_kind_UUID_collision': str(collision)})
        await db.commit()
        await db.execute(text('ANALYZE'))
        await db.commit()

    record = False
    counts = {'queries': 0, 'checkouts': 0}
    queries = []
    def before(_conn, _cursor, statement, parameters, _context, _many):
        if record:
            counts['queries'] += 1
            queries.append((statement, parameters))
    def checkout(*_args):
        if record:
            counts['checkouts'] += 1
    event.listen(engine.sync_engine, 'before_cursor_execute', before)
    event.listen(engine.sync_engine, 'checkout', checkout)
    rows, plans, extra = [], [], []

    async def execute(fn, ri, actor, channel, options, timed=False):
        nonlocal record
        room = rooms[ri]
        async with factory() as db:
            user = await db.get(User, actor.id)
            try:
                access = await load_chat_access(db, room.id, user.id)
            except HTTPException as e:
                return {'status': e.status_code, 'detail': e.detail}, 0, dict(queries=0, checkouts=0), []
            counts.update(queries=0, checkouts=0)
            queries.clear()
            record = True
            began = time.process_time()
            opts = {'before_sequence': None, 'after_sequence': None, 'after_updated_sequence': None, 'limit': 3,
                'team_label': 'Đội A' if channel == 'team' else None,
                'participant_user_id': room.players[0].id if channel == 'host' and actor is room.host else None,
                'include_private': True, 'include_requests': True, **options}
            try:
                result = await fn(db, user, room.id, channel, access=access, **opts)
                output = {'status': 200, 'page': result.model_dump(mode='json')}
            except HTTPException as e:
                output = {'status': e.status_code, 'detail': e.detail}
            finally:
                elapsed = (time.process_time() - began) * 1000
                record = False
            return output, elapsed, dict(counts), list(queries)

    async def compare(label, ri, actor, channel, options, *, explain=False):
        a, _, ac, aq = await execute(chat.read_chat_page, ri, actor, channel, options)
        b, _, bc, bq = await execute(reader, ri, actor, channel, options)
        assert a == b, label
        assert ac == bc, (label, ac, bc)
        assert [normalize_sql(*q) for q in aq] == [normalize_sql(*q) for q in bq], (label, 'SQL or bound-values differ')
        times = {'baseline': [], 'candidate': []}
        counter = {'baseline': [], 'candidate': []}
        for repeat in range(6):
            for mode in (('baseline', 'candidate') if repeat % 2 == 0 else ('candidate', 'baseline')):
                value, cpu, count, _q = await execute(chat.read_chat_page if mode == 'baseline' else reader, ri, actor, channel, options, True)
                assert value == a and count == ac, label
                times[mode].append(cpu)
                counter[mode].append(count)
        row = {'case': label, 'status': a['status'], 'full_page_parity': True,
            'SQL_shape_and_ordered_parameter_values_equal': True, 'output_digest': digest(a),
            'CPU_ms_samples': times, 'CPU_ms_median': {m: statistics.median(v) for m, v in times.items()},
            'actual_counters': counter}
        rows.append(row)
        with journal.open('a') as f:
            json.dump(row, f); f.write('\n')
        if explain and aq:
            work = {}
            async with factory() as db:
                conn = await db.connection()
                for mode, captured in (('baseline', aq), ('candidate', bq)):
                    work[mode] = []
                    for statement, params in captured:
                        result = (await conn.exec_driver_sql('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) ' + statement, params)).scalar_one()[0]
                        node = result['Plan']
                        work[mode].append({'actual_rows': node['Actual Rows'], 'execution_ms': result['Execution Time'],
                            'planning_ms': result['Planning Time'], 'shared_hit_blocks': node.get('Shared Hit Blocks', 0),
                            'shared_read_blocks': node.get('Shared Read Blocks', 0)})
            assert [r['actual_rows'] for r in work['baseline']] == [r['actual_rows'] for r in work['candidate']]
            plans.append({'case': label, 'work': work})
        print(json.dumps({'case': label, 'status': a['status'], 'CPU_ms': row['CPU_ms_median'], 'queries': ac['queries']}), flush=True)

    try:
        for ri, room in enumerate(rooms):
            for actor_label, actor in (('host', room.host), ('player', room.players[0]), ('other-team-player', room.players[-1])):
                for channel in ('common', 'team', 'host'):
                    modes = [('initial', {}), ('before', {'before_sequence': 35}), ('after', {'after_sequence': 25}),
                        ('updates', {'after_updated_sequence': 60}), ('empty-after', {'after_sequence': 999}),
                        ('anchor', {'anchor_item': anchors[ri, channel]}),
                        ('missing-anchor', {'anchor_item': ('chat', uuid4())}),
                        ('tombstones', {'after_sequence': 0, 'include_tombstones': True, 'limit': 50})]
                    for mode, options in modes:
                        await compare(f'{ri}:{actor_label}:{channel}:{mode}', ri, actor, channel, options,
                            explain=ri == 0 and actor_label == 'player' and mode == 'initial')
            for label, options in [('two-directions', {'before_sequence': 10, 'after_sequence': 20}),
                ('wrong-team-selector', {'team_label': 'Đội A'}),
                ('player-foreign-participant', {'participant_user_id': room.players[1].id})]:
                await compare(f'{ri}:invalid:{label}', ri, room.players[0], 'common', options)
            await compare(f'{ri}:host-missing-participant', ri, room.host, 'host', {'participant_user_id': None})
            await compare(f'{ri}:host-foreign-participant', ri, room.host, 'host', {'participant_user_id': rooms[1-ri].players[0].id})
            await compare(f'{ri}:host-legacy-chat-only', ri, room.host, 'host', {'include_private': False, 'include_requests': False})
            for count in (1, 30):
                await compare(f'{ri}:dynamic-limit:{count}', ri, room.players[0], 'common', {'limit': count})
            async with factory() as db:
                await db.execute(update(Room).where(Room.id == room.id).values(status='finished'))
                await db.execute(update(RoomMember).where(RoomMember.room_id == room.id,
                    RoomMember.user_id == room.players[0].id).values(left_at=now_utc()))
                await db.commit()
            for channel in ('common', 'team', 'host'):
                for who in (room.host, room.players[0]):
                    await compare(f'{ri}:finished:{who is room.host}:{channel}:history', ri, who, channel,
                        {'limit': 50, 'anchor_item': anchors[ri, channel]})
            async with factory() as db:
                await db.execute(update(RoomMember).where(RoomMember.room_id == room.id,
                    RoomMember.user_id == room.players[0].id).values(consent_version='revoked'))
                await db.commit()
            await compare(f'{ri}:finished-bad-consent', ri, room.players[0], 'common', {})

        # Cache interleaving has already crossed rooms, actors, team audiences,
        # limits and source-kind UUID collisions. Verify no runtime binds persist.
        for channel in ('common', 'team', 'host'):
            for mode in ('initial', 'before', 'after', 'updates'):
                for bits in range(16):
                    query = candidate.page_statement(channel, bool(bits & 1), True, True,
                        True, True, bool(bits & 2), mode, bool(bits & 4), bool(bits & 8))
                    params = query.compile().params
                    assert all(v is None for k, v in params.items() if k.startswith('page_'))
        assert candidate.page_statement.cache_info().maxsize == 64
        assert candidate.page_statement.cache_info().currsize <= 64
        extra.append('bounded64 shape-only cache; every page_* runtime bind remainsNone in every compiled template')
        room = rooms[1]
        async with factory() as db:
            await db.execute(update(Room).where(Room.id == room.id).values(status='playing'))
            await db.execute(update(RoomMember).where(RoomMember.room_id == room.id,
                RoomMember.user_id == room.players[0].id).values(left_at=None, consent_version=POSTGAME_POLICY_VERSION))
            await db.commit()
        previous_page, *_ = await execute(reader, 1, room.players[0], 'common', {'after_sequence': 70})
        async with factory() as db:
            source = await append_event(db, room.id, room.host.id, 'chat.sent', 'room', {'channel': 'common'})
            db.add(ChatMessage(room_id=room.id, event_id=source.id, sequence=source.sequence, updated_sequence=source.sequence,
                channel='common', sender_user_id=room.host.id, recipient_ids=[], text='Fresh after template cached', created_at=source.created_at))
            await db.commit()
        after, *_ = await execute(reader, 1, room.players[0], 'common', {'after_sequence': 70})
        assert not previous_page['page']['messages'] and len(after['page']['messages']) == 1
        extra.append('same cached shape freshly observes committed creation, restoredmembership and status')
        return {'result': 'pass', 'cases': rows, 'EXPLAIN_work': plans, 'extra_semantics': extra,
            'fixture': fixture_counts, 'cache_info': str(candidate.page_statement.cache_info()),
            'candidate_source_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            'limits': ['All same-SQL and ordered parameter comparisons normalize placeholder names only; actual parameters never saved.',
                'Fresh authority loaded outside the measured query-construction/page interval identically; already checked out connection, CPU/query samples include page rendering and history.',
                'Six alternating samples for each case, all slower medians retained. Microcomparison only, not SQLpool/DOM/capacity approval.',
                'No DB result, user/room/role/team value or ORM object in the global64-entry cache.']}
    finally:
        record = False
        event.remove(engine.sync_engine, 'before_cursor_execute', before)
        event.remove(engine.sync_engine, 'checkout', checkout)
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
    name = 'ma_soi_chat_template_' + uuid4().hex[:12]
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
