"""AF1 v4 verifies explicit caller flush, ORM insertion lifecycle and fused writes. Production source must remain byte-identical."""
import argparse
import asyncio
import copy
from datetime import datetime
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
from sqlalchemy import event, func, inspect, select, text, update
from sqlalchemy.exc import IntegrityError

ROOT = Path(__file__).resolve().parents[1]


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


async def measure(journal):
    from load_checkpoint_g import seed
    from app.auth import now_utc
    from app.db.events import append_event as baseline
    from app.db.models import (GameEvent, NoticeMessage, Outbox, Room, RoomChannel,
        RoomDelivery, RoomDeliveryStream, RoomMember, VoteActivity, VoteRound)
    from app.db.session import session_factory
    candidate_path = ROOT / 'docs/checkpoint-g/sql-7-event-envelope-candidate-v3-20261129.py'
    spec = importlib.util.spec_from_file_location('event_envelope_candidate', candidate_path)
    candidate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(candidate)
    factory = session_factory()
    engine = factory.kw['bind']
    rooms = await seed(2, 8)
    vote_ids = {'public': uuid4(), 'secret': uuid4(), 'foreign': uuid4()}
    async with factory() as db:
        await db.execute(update(RoomMember).where(RoomMember.room_id == rooms[0].id,
            RoomMember.user_id == rooms[0].players[-1].id).values(left_at=now_utc()))
        await db.execute(update(RoomMember).where(RoomMember.room_id == rooms[0].id,
            RoomMember.user_id == rooms[0].players[-2].id).values(consent_version='revoked'))
        for mode in ('public', 'secret', 'foreign'):
            db.add(VoteRound(id=vote_ids[mode], room_id=rooms[1 if mode == 'foreign' else 0].id,
                day_number=0, visibility='secret' if mode == 'secret' else 'public', status='closed'))
        await db.commit()
    record = False
    counts = {'queries': 0, 'checkouts': 0, 'room_updates': 0}
    statements = []
    def before(_conn, _cursor, statement, *_args):
        if record:
            counts['queries'] += 1
            statements.append(statement)
            counts['room_updates'] += int(statement.startswith('UPDATE rooms SET'))
    def checkout(*_args):
        if record:
            counts['checkouts'] += 1
    event.listen(engine.sync_engine, 'before_cursor_execute', before)
    event.listen(engine.sync_engine, 'checkout', checkout)
    results, extras = [], []

    async def ledger(db):
        events = (await db.scalars(select(GameEvent).order_by(GameEvent.room_id, GameEvent.sequence))).all()
        channels = (await db.scalars(select(RoomChannel))).all()
        event_keys = {str(e.id): f'event:{e.room_id}:{e.sequence}' for e in events}
        channel_keys = {str(c.id): f'channel:{c.room_id}:{c.kind}:{c.channel_key}' for c in channels}
        def normalize(value):
            if isinstance(value, dict):
                return {k: normalize(v) for k, v in value.items()}
            if isinstance(value, (list, tuple)):
                return [normalize(v) for v in value]
            if isinstance(value, datetime):
                return '<transaction-timestamp>'
            if isinstance(value, UUID):
                value = str(value)
            if isinstance(value, str):
                return event_keys.get(value, channel_keys.get(value, value))
            return value
        output = {}
        for model in (GameEvent, Outbox, RoomDeliveryStream, RoomDelivery, NoticeMessage, VoteActivity):
            rows = [dict(r) for r in (await db.execute(select(model.__table__))).mappings()]
            ids = [r['id'] for r in rows if 'id' in r]
            assert len(ids) == len(set(ids)), model.__tablename__
            if model in (GameEvent, Outbox, RoomDelivery):
                assert all(i.version == 4 for i in ids)
            if model in (Outbox, RoomDelivery):
                for row in rows:
                    row.pop('id')
            output[model.__tablename__] = sorted([normalize(r) for r in rows], key=lambda v: json.dumps(v, sort_keys=True))
        output['channels'] = sorted((str(c.room_id), c.kind, c.channel_key) for c in channels)
        output['rooms'] = [normalize(dict(r)) for r in (await db.execute(select(
            Room.id, Room.version, Room.public_version, Room.status, Room.phase_type,
            Room.round_number, Room.chat_policy).order_by(Room.id))).mappings()]
        assert len(output['game_events']) == len(output['outbox'])
        # created_at defaults and projection timestamps must be the same DB transaction time.
        for e in events:
            assert e.created_at is not None and inspect(e).persistent
            pending = await db.scalar(select(Outbox).where(Outbox.event_id == e.id))
            assert pending.created_at == e.created_at and pending.attempts == 0 and pending.published_at is None
            for model in (NoticeMessage, VoteActivity):
                row = await db.get(model, e.id)
                if row:
                    assert row.created_at == e.created_at
        return output

    def step(kind, visibility='host', payload=None, *, room=0, actor='host', request_id=None):
        r = rooms[room]
        return {'room_id': r.id, 'actor_user_id': r.host.id if actor == 'host' else
            r.players[0].id if actor == 'player' else None,
            'kind': kind, 'visibility': visibility, 'payload': payload or {},
            'client_request_id': request_id}

    r = rooms[0]
    uid = str(r.players[0].id)
    inactive = [str(r.players[-1].id), str(r.players[-2].id)]
    outsider = str(rooms[1].players[0].id)
    cases = [
        ('unknown-host', [step('custom.secret')]),
        ('unknown-public', [step('custom.public', 'room')]),
        ('unknown-null-actor', [step('custom.public', 'room', actor=None)]),
        ('second-room-isolation', [step('custom.public', 'room', room=1)]),
        ('common-private-label', [step('chat.sent', payload={'channel': 'common'})]),
        ('new-team-registration', [step('chat.sent', payload={'channel': 'team', 'team_label': 'New team', 'recipient_ids': [uid]})]),
        ('team-exact-UUID-only', [step('chat.sent', payload={'channel': 'team', 'team_label': 'Đội A',
            'recipient_ids': [uid.upper(), 'not-a-uuid', outsider, *inactive, uid, uid]})]),
        ('missing-channel-key', [step('chat.sent', payload={'channel': 'team', 'recipient_ids': [uid]})]),
        ('host-departed-recipient', [step('chat.sent', payload={'channel': 'host', 'participant_user_id': inactive[0]})]),
        ('host-wrong-consent', [step('chat.sent', payload={'channel': 'host', 'participant_user_id': inactive[1]})]),
        ('host-foreign-recipient', [step('chat.sent', payload={'channel': 'host', 'participant_user_id': outsider})]),
        ('host-missing-recipient', [step('chat.sent', payload={'channel': 'host'})]),
        ('private-message', [step('player.private_message_sent', payload={'recipient_user_id': uid, 'text': 'Private'})]),
        ('private-message-invalid-UUID', [step('player.private_message_sent', payload={'recipient_user_id': 'invalid'})]),
        ('draft-started', [step('roles.draft_started')]),
        ('draft-offered', [step('roles.draft_offered', payload={'user_id': uid})]),
        ('draft-chosen', [step('roles.draft_chosen', payload={'user_id': uid})]),
        ('roles-distributed', [step('roles.distributed', payload={'assignments': [{'user_id': uid}, {'user_id': outsider}, {'user_id': inactive[0]}]})]),
        ('role-created-team', [step('role.created', payload={'team_chat_label': 'New role team'})]),
        ('member-channel', [step('member.joined', payload={'user_id': outsider})]),
        ('register-game-channels', [step('game.started', 'room')]),
        ('notice-null-actor', [step('event.custom_announcement', 'room', {'text': 'Thông báo 🙂'}, actor=None)]),
        ('notice-edit', [step('event.custom_announcement', 'room', {'text': 'Original'}),
            step('content.notice_edited', 'room', {'source_event_id': '@previous', 'text': 'Edited', 'full_notice': True})]),
        ('notice-delete', [step('event.custom_announcement', 'room', {'text': 'Original'}),
            step('content.notice_deleted', 'room', {'source_event_id': '@previous'})]),
        ('notice-death', [step('player.death_announced', 'room', {'display_name': 'Player', 'revealed_role_name': 'Sói', 'public_cause': 'Public'})]),
        ('notice-revive', [step('player.revival_announced', 'room', {'display_name': 'Player'})]),
        ('vote-secret-private', [step('vote.ballot_submitted', payload={'vote_round_id': str(vote_ids['secret']), 'choice': 'skip'}, actor='player')]),
        ('vote-opened-secret', [step('vote.opened', 'room', {'vote_round_id': str(vote_ids['secret']), 'day_number': 0})]),
        ('vote-closed-public', [step('vote.closed', 'room', {'vote_round_id': str(vote_ids['public']), 'automatic': True})]),
        ('vote-result-notice', [step('vote.result_announced', 'room', {'text': 'Result', 'vote_round_id': str(vote_ids['public'])})]),
        ('public-vote-pair', [step('vote.ballot_submitted', payload={'vote_round_id': str(vote_ids['public']), 'choice': 'skip'}, actor='player'),
            step('vote.ballot_published', 'room', {'vote_round_id': str(vote_ids['public']),
                'source_ballot_event_id': '@previous', 'text': 'Player bỏ qua.'}, actor='player')]),
    ]
    for kind in ('chat.sent', 'chat.revised', 'chat.reaction_changed'):
        for channel in ('common', 'team', 'host', 'announcement', 'unknown'):
            cases.append((kind + ':' + channel, [step(kind, 'room' if channel in ('common', 'announcement') else 'host',
                {'channel': channel, 'team_label': 'Đội A', 'recipient_ids': [uid, outsider, *inactive], 'participant_user_id': uid})]))
    for kind in ('player.kill', 'player.revive', 'player.add_effect', 'player.remove_effect', 'player.change_role',
        'player.change_faction', 'player.change_team', 'role.request_submitted', 'role.request_reviewed',
        'role.request_withdrawn', 'chat.mute_changed'):
        cases.append((kind, [step(kind, payload={'request': {'user_id': uid}, 'current': {'team_chat_label': 'New action team'}})]))
    cases.append(('policy-epochs-twice', [step('player.change_role', payload={'request': {'user_id': uid}}),
        step('player.change_team', payload={'request': {'user_id': uid}})]))

    async def execute(fn, steps, timed=False):
        nonlocal record
        async with factory() as db:
            # Exclude fixture transaction setup from both CPU/counters alike.
            await db.connection()
            counts.update(queries=0, checkouts=0, room_updates=0)
            statements.clear()
            record = timed
            started = time.process_time()
            previous = None
            for original in steps:
                args = copy.deepcopy(original)
                if args['payload'].get('source_event_id') == '@previous':
                    args['payload']['source_event_id'] = str(previous.id)
                if args['payload'].get('source_ballot_event_id') == '@previous':
                    args['payload']['source_ballot_event_id'] = str(previous.id)
                previous = await fn(db, **args)
                assert inspect(previous).persistent and previous.created_at is not None
                room = await db.get(Room, args['room_id'])
                assert room.version == previous.sequence
            await db.flush()
            elapsed = (time.process_time() - started) * 1000
            record = False
            observed = dict(counts)
            output = await ledger(db)
            await db.rollback()
            return output, elapsed, observed

    try:
        for label, steps in cases:
            expected, _, _ = await execute(baseline, steps)
            actual, _, _ = await execute(candidate.append_event, steps)
            assert expected == actual, (label, digest(expected), digest(actual))
            times = {'baseline': [], 'candidate': []}
            counters = {'baseline': [], 'candidate': []}
            for repeat in range(6):
                for mode in (('baseline', 'candidate') if repeat % 2 == 0 else ('candidate', 'baseline')):
                    value, cpu, count = await execute(baseline if mode == 'baseline' else candidate.append_event, steps, True)
                    assert value == expected, label
                    times[mode].append(cpu)
                    counters[mode].append(count)
            assert all(c == counters['baseline'][0] for c in counters['baseline'])
            assert all(c == counters['candidate'][0] for c in counters['candidate'])
            assert counters['candidate'][0]['queries'] < counters['baseline'][0]['queries'], label
            assert counters['candidate'][0]['room_updates'] == 0, 'ORM repeated a Core room UPDATE'
            row = {'case': label, 'event_count': len(steps), 'semantic_ledger_equal': True,
                'semantic_digest': digest(expected), 'CPU_ms_samples': times,
                'CPU_ms_median': {k: statistics.median(v) for k, v in times.items()}, 'actual_counters': counters}
            results.append(row)
            with journal.open('a') as f:
                json.dump(row, f); f.write('\n')
            print(json.dumps({'case': label, 'CPU_ms': row['CPU_ms_median'],
                'queries': {m: v[0]['queries'] for m, v in counters.items()}}), flush=True)

        # All temporal/caller behavior must survive the Core/ORM boundary.
        for mode, fn in (('baseline', baseline), ('candidate', candidate.append_event)):
            async with factory() as db:
                room = await db.get(Room, r.id)
                room.phase_type = 'night'
                first = await fn(db, **step('custom.host'))
                assert (await db.scalar(select(Room.phase_type).where(Room.id == r.id))) == 'night'
                first.payload = {'linked': 'caller change after return'}
                await db.flush()
                assert (await db.execute(select(GameEvent.payload).where(GameEvent.id == first.id))).scalar_one() == first.payload
                version = room.version
                async with db.begin_nested() as nested:
                    rolled_back = await fn(db, **step('custom.public', 'room'))
                    assert room.version == version + 1
                    await nested.rollback()
                assert not inspect(rolled_back).persistent, 'New event survived rollback as a persistent ghost'
                assert inspect(room).expired, 'Nested rollback did not expire Core-touched Room'
                await db.refresh(room)
                assert room.version == version and room.public_version == 0
                assert (await db.scalar(select(func.count()).select_from(GameEvent).where(GameEvent.room_id == r.id))) == 1
                await fn(db, **step('custom.public', 'room'))
                assert room.version == version + 1
                await db.rollback()
            async with factory() as db:
                assert (await db.get(Room, r.id)).version == 0
                assert (await db.scalar(select(func.count()).select_from(GameEvent))) == 0
            extras.append({'case': mode + ':autoflush-returned-persistent-payload-savepoint-and-full-rollback', 'pass': True})
            async with factory() as db:
                room = await db.get(Room, r.id)
                room.phase_type = 'night'
                with db.no_autoflush:
                    returned = await fn(db, **step('custom.noautoflush'))
                assert room.phase_type == 'night'
                assert await db.scalar(select(Room.phase_type).where(Room.id == r.id)) == 'night'
                await db.rollback()
                assert not inspect(returned).persistent
            extras.append({'case': mode + ':explicit-flush-preserves-pending-noautoflush-room-and-full-rollback-expunges-event', 'pass': True})
            for label, bad in (
                ('actor-FK', {**step('custom.secret'), 'actor_user_id': uuid4()}),
                ('secret-public-projection', step('vote.ballot_published', 'room', {
                    'vote_round_id': str(vote_ids['secret']), 'source_ballot_event_id': str(uuid4()), 'text': 'Must reject'})),
                ('foreign-vote-projection', step('vote.opened', 'room', {'vote_round_id': str(vote_ids['foreign']), 'day_number': 0})),
            ):
                async with factory() as db:
                    before_state = await ledger(db)
                    try:
                        await fn(db, **bad)
                        await db.commit()
                    except (IntegrityError, ValueError):
                        await db.rollback()
                    else:
                        raise AssertionError(label + ' accepted')
                    assert await ledger(db) == before_state, label
                extras.append({'case': mode + ':' + label, 'whole_envelope_rolled_back': True})
            async with factory() as db:
                request_id = uuid4()
                args = step('custom.public', 'room', request_id=request_id)
                before_state = await ledger(db)
                await fn(db, **args)
                try:
                    await fn(db, **args)
                except IntegrityError:
                    await db.rollback()
                else:
                    raise AssertionError('Duplicate request accepted')
                assert await ledger(db) == before_state
            extras.append({'case': mode + ':duplicate-client-request', 'whole_envelope_rolled_back': True})

        # Reproduce the old stale identity-map sequence failure after another commit.
        async with factory() as stale, factory() as writer:
            held = await stale.get(Room, r.id)
            await baseline(writer, **step('custom.public', 'room'))
            await writer.commit()
            try:
                await baseline(stale, **step('custom.public', 'room'))
            except IntegrityError as error:
                assert getattr(error.orig, 'sqlstate', None) == '23505'
                await stale.rollback()
            else:
                raise AssertionError('Expected old stale-room sequence collision was not reproduced')
        extras.append({'case': 'baseline:stale-identity-after-other-writer-reproduces23505', 'reproduced': True})
        # Fresh lock after a stale identity-map read: assert the candidate fixes it.
        async with factory() as stale, factory() as writer:
            held = await stale.get(Room, r.id)
            starting_version = held.version
            starting_public = held.public_version
            await candidate.append_event(writer, **step('custom.public', 'room'))
            await writer.commit()
            fresh = await candidate.append_event(stale, **step('custom.public', 'room'))
            assert held.version == fresh.sequence == starting_version + 2
            assert held.public_version == starting_public + 2
            await stale.rollback()
        extras.append({'case': 'candidate:fresh-room-version-after-concurrent-commit', 'pass': True})

        async def write(fn, ri, index):
            async with factory() as db:
                e = await fn(db, **step('custom.concurrent', 'room', {'index': index}, room=ri))
                await db.commit()
                assert inspect(e).persistent and e.created_at is not None
                return ri, e.sequence
        for mode, fn in (('baseline', baseline), ('candidate', candidate.append_event)):
            starts = {}
            async with factory() as db:
                for room in rooms:
                    starts[room.id] = (await db.get(Room, room.id)).version
            values = await asyncio.gather(*(write(fn, i % 2, i) for i in range(24)))
            for ri, room in enumerate(rooms):
                assert sorted(seq for room_index, seq in values if room_index == ri) == list(range(starts[room.id] + 1, starts[room.id] + 13))
            async with factory() as db:
                for room in rooms:
                    for stream in (await db.scalars(select(RoomDeliveryStream).where(RoomDeliveryStream.room_id == room.id))).all():
                        positions = (await db.scalars(select(RoomDelivery.position).where(RoomDelivery.room_id == room.id,
                            RoomDelivery.user_id == stream.user_id).order_by(RoomDelivery.position))).all()
                        assert positions == list(range(1, stream.position + 1))
                await ledger(db)
            extras.append({'case': mode + ':24-concurrent-two-room-appends', 'sequence-and-private-positions-contiguous': True})
        # Cancel a blocked lock holder without swallowing cancellation or leaving writes.
        for mode, fn in (('baseline', baseline), ('candidate', candidate.append_event)):
            async with factory() as blocker:
                await blocker.scalar(select(Room.id).where(Room.id == r.id).with_for_update())
                async with factory() as reader:
                    before_state = await ledger(reader)
                entered = asyncio.Event()
                async def blocked():
                    async with factory() as db:
                        entered.set()
                        await fn(db, **step('custom.cancel', 'room'))
                        await db.commit()
                task = asyncio.create_task(blocked())
                await entered.wait()
                await asyncio.sleep(.05)
                assert not task.done()
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
                else:
                    raise AssertionError('Cancellation swallowed')
                await blocker.rollback()
            async with factory() as db:
                assert await ledger(db) == before_state
            extras.append({'case': mode + ':cancel-during-room-lock', 'no_partial_envelope': True})
        return {'result': 'pass', 'cases': results, 'extra_semantics': extras,
            'fixture': {'rooms': 2, 'players_each': 8, 'first_room_left': 1, 'first_room_bad_consent': 1,
                'pool_size_fixture_only': 4, 'concurrent_appends': 24},
            'candidate_source_sha256': hashlib.sha256(candidate_path.read_bytes()).hexdigest(),
            'limits': ['Production source restored to3e8 before v3; reuse original helpers. New event uses ORM INSERT and is expunged on savepoint/full rollback.',
                'Random event/delivery/outbox/new-channel UUIDs normalized by graph references; timestamps checked for same transaction then normalized for independent samples.',
                'CPU/counters cover append plus caller flush only, already checked-out connection; snapshot/rollback excluded equally.',
                'Six alternating samples per case, including all slower results. Microbenchmark is not parallel/browser/capacity qualification.']}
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
    name = 'ma_soi_event_envelope_' + uuid4().hex[:12]
    env = {**os.environ, 'DATABASE_URL': urlunsplit(parsed._replace(path='/' + name)), 'APP_ENV': 'local',
        'DB_POOL_SIZE': '4', 'DB_MAX_OVERFLOW': '0', 'APP_ORIGINS': 'http://localhost:5173'}
    os.environ.update(env)
    from check_checkpoint_sql3_plans import source_hash
    original = source_hash()
    with psycopg.connect(urlunsplit(parsed._replace(scheme='postgresql', path='/postgres')), autocommit=True) as db:
        db.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(name)))
        try:
            subprocess.run([str(ROOT / '.venv/bin/alembic'), '-c', 'backend/alembic.ini', 'upgrade', 'head'],
                cwd=ROOT, env=env, check=True, capture_output=True)
            result = asyncio.run(measure(args.report.with_suffix('.cases.jsonl')))
            assert source_hash() == original
        except Exception as error:
            import traceback
            traceback.print_exc()
            result = {'result': 'fail', 'error_type': type(error).__name__, 'message': str(error)[:500]}
        finally:
            db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    result.update(owned_database_dropped=True, backend_source_sha256=original,
        backend_source_unchanged=source_hash() == original,
        test_source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    with args.report.open('x') as f:
        json.dump(result, f, indent=2, default=str); f.write('\n')
    print(json.dumps({'result': result['result'], 'cases': len(result.get('cases', [])),
        'extra_semantics': len(result.get('extra_semantics', [])), 'error': result.get('message')}), flush=True)
    if result['result'] != 'pass':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
