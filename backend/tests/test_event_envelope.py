"""Atomic journal/recipient writes must also keep the caller's ORM state coherent."""
import asyncio
from contextlib import asynccontextmanager, nullcontext
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, inspect, select
from sqlalchemy.exc import IntegrityError

from app.auth import POSTGAME_POLICY_VERSION, now_utc
from app.db.events import append_event
from app.db.models import (GameEvent, Outbox, Room, RoomChannel, RoomDelivery,
    RoomDeliveryStream, RoomMember, User, VoteRound)
from app.db.session import session_factory


@asynccontextmanager
async def fixture():
    factory = session_factory()
    owners, rooms, players = [], [], []
    async with factory() as db:
        for ri in range(2):
            owner = User(display_name='Envelope owner')
            people = [User(display_name=f'Envelope player {ri}-{i}') for i in range(4)]
            db.add_all([owner, *people])
            await db.flush()
            room = Room(owner_user_id=owner.id, code=uuid4().hex[:12], name='Atomic envelope',
                seat_limit=4, status='playing', phase_type='day')
            db.add(room)
            await db.flush()
            for i, person in enumerate(people):
                db.add(RoomMember(room_id=room.id, user_id=person.id, seat_number=i + 1,
                    consent_version='revoked' if i == 3 else POSTGAME_POLICY_VERSION,
                    consented_at=now_utc(), left_at=now_utc() if i == 2 else None))
            owners.append(owner.id)
            rooms.append(room.id)
            players.append([p.id for p in people])
        await db.commit()
    try:
        yield SimpleNamespace(factory=factory, rooms=rooms, owners=owners, players=players)
    finally:
        async with factory() as db:
            await db.execute(delete(Room).where(Room.id.in_(rooms)))
            await db.commit()
            await db.execute(delete(User).where(User.id.in_([*owners, *[u for row in players for u in row]])))
            await db.commit()
        await factory.kw['bind'].dispose()


async def counts(db, room):
    return ((await db.get(Room, room, populate_existing=True)).version,
        *[await db.scalar(select(func.count()).select_from(model).where(model.room_id == room))
          for model in (GameEvent, RoomDeliveryStream, RoomDelivery)],
        await db.scalar(select(func.count()).select_from(Outbox).join(GameEvent).where(GameEvent.room_id == room)))


def test_recipient_positions_epochs_and_new_channels_stay_scoped_to_source_room():
    async def run():
        async with fixture() as f, f.factory() as db:
            rid, host = f.rooms[0], f.owners[0]
            active, other, left, revoked = f.players[0]
            outsider = f.players[1][0]
            common = await append_event(db, rid, host, 'chat.sent', 'room', {'channel': 'common'})
            private = await append_event(db, rid, host, 'chat.sent', 'host', {
                'channel': 'team', 'team_label': 'New team',
                'recipient_ids': [str(active), str(active), str(left), str(revoked), str(outsider), 'invalid']})
            changed = await append_event(db, rid, host, 'player.change_role', 'host', {'request': {'user_id': str(active)}})
            unknown = await append_event(db, rid, host, 'unknown.private', 'host', {'user_id': str(other)})
            await db.commit()
            assert [e.sequence for e in (common, private, changed, unknown)] == [1, 2, 3, 4]
            assert all(inspect(e).persistent and e.created_at for e in (common, private, changed, unknown))
            assert (await db.get(Room, rid)).public_version == 1
            assert (await db.get(Room, f.rooms[1])).version == 0
            expected = {common.id: {host, active, other}, private.id: {host, active},
                changed.id: {host, active}, unknown.id: {host}}
            for source, audience in expected.items():
                rows = (await db.scalars(select(RoomDelivery).where(RoomDelivery.source_event_id == source))).all()
                assert {r.user_id for r in rows} == audience
                assert all(r.room_id == rid for r in rows)
            cid = await db.scalar(select(RoomChannel.id).where(RoomChannel.room_id == rid,
                RoomChannel.kind == 'team', RoomChannel.channel_key == 'New team'))
            assert cid is not None
            assert all(r.channel_ids == [str(cid)] for r in (await db.scalars(
                select(RoomDelivery).where(RoomDelivery.source_event_id == private.id))).all())
            for user, head, epoch in ((host, 4, 1), (active, 3, 2), (other, 1, 1)):
                stream = await db.get(RoomDeliveryStream, (rid, user))
                assert (stream.position, stream.policy_epoch) == (head, epoch)
                positions = (await db.scalars(select(RoomDelivery.position).where(RoomDelivery.room_id == rid,
                    RoomDelivery.user_id == user).order_by(RoomDelivery.position))).all()
                assert positions == list(range(1, head + 1))
    asyncio.run(run())


def test_stale_room_identity_is_refreshed_after_another_writer_commits():
    async def run():
        async with fixture() as f, f.factory() as stale:
            room = await stale.get(Room, f.rooms[0])
            async with f.factory() as writer:
                first = await append_event(writer, room.id, f.owners[0], 'public.first', 'room', {})
                await writer.commit()
            second = await append_event(stale, room.id, f.owners[0], 'public.second', 'room', {})
            assert first.sequence == 1 and second.sequence == room.version == 2
            assert room.public_version == 2
            await stale.commit()
    asyncio.run(run())


@pytest.mark.parametrize('autoflush', [True, False])
def test_nested_rollback_expires_room_and_restores_sequence_without_losing_caller_changes(autoflush):
    async def run():
        async with fixture() as f, f.factory() as db:
            room = await db.get(Room, f.rooms[0])
            room.phase_type = 'night'
            with nullcontext() if autoflush else db.no_autoflush:
                first = await append_event(db, room.id, f.owners[0], 'private.first', 'host', {})
            first.payload = {'caller': 'linked after append'}
            await db.flush()
            assert await db.scalar(select(Room.phase_type).where(Room.id == room.id)) == 'night'
            async with db.begin_nested() as nested:
                removed = await append_event(db, room.id, f.owners[0], 'public.rolled_back', 'room', {})
                assert room.version == 2 and room.public_version == 1
                await nested.rollback()
            assert inspect(room).expired
            await db.refresh(room)
            assert room.version == 1 and room.public_version == 0 and room.phase_type == 'night'
            assert not inspect(removed).persistent
            again = await append_event(db, room.id, f.owners[0], 'public.after_rollback', 'room', {})
            assert again.sequence == 2
            await db.commit()
            assert (await db.get(GameEvent, first.id)).payload == {'caller': 'linked after append'}
            assert (await counts(db, room.id))[0] == 2
    asyncio.run(run())


@pytest.mark.parametrize('failure', ['actor_fk', 'secret_projection', 'foreign_projection'])
def test_failure_rolls_back_room_event_outbox_and_all_recipient_rows(failure):
    async def run():
        async with fixture() as f:
            async with f.factory() as db:
                vote = VoteRound(room_id=f.rooms[1 if failure == 'foreign_projection' else 0],
                    visibility='secret' if failure == 'secret_projection' else 'public', day_number=0)
                db.add(vote)
                await db.commit()
                before = await counts(db, f.rooms[0])
                kind = 'unknown.private' if failure == 'actor_fk' else 'vote.ballot_published'
                payload = {'vote_round_id': str(vote.id), 'source_ballot_event_id': str(uuid4()), 'text': 'Must fail'}
                with pytest.raises(IntegrityError if failure == 'actor_fk' else ValueError):
                    await append_event(db, f.rooms[0], uuid4() if failure == 'actor_fk' else f.owners[0], kind, 'room', payload)
                await db.rollback()
                assert await counts(db, f.rooms[0]) == before
    asyncio.run(run())


def test_duplicate_request_rollback_cannot_leave_a_sequence_or_delivery_gap():
    async def run():
        async with fixture() as f, f.factory() as db:
            request = uuid4()
            first = await append_event(db, f.rooms[0], f.owners[0], 'private.first', 'host', {}, request)
            await db.commit()
            first_sequence = first.sequence
            before = await counts(db, f.rooms[0])
            with pytest.raises(IntegrityError):
                await append_event(db, f.rooms[0], f.owners[0], 'private.duplicate', 'host', {}, request)
            await db.rollback()
            assert await counts(db, f.rooms[0]) == before
            second = await append_event(db, f.rooms[0], f.owners[0], 'private.next', 'host', {})
            assert second.sequence == first_sequence + 1
            await db.commit()
    asyncio.run(run())


def test_concurrent_writers_allocate_contiguous_sequences_and_recipient_streams():
    async def run():
        async with fixture() as f:
            async def write(ri):
                async with f.factory() as db:
                    result = await append_event(db, f.rooms[ri], f.owners[ri], 'public.concurrent', 'room', {})
                    await db.commit()
                    return ri, result.sequence
            values = await asyncio.gather(*(write(i % 2) for i in range(16)))
            async with f.factory() as db:
                for ri, room in enumerate(f.rooms):
                    assert sorted(seq for index, seq in values if index == ri) == list(range(1, 9))
                    assert await counts(db, room) == (8, 8, 3, 24, 8)
                    for user in [f.owners[ri], *f.players[ri][:2]]:
                        stream = await db.get(RoomDeliveryStream, (room, user))
                        assert (stream.position, stream.policy_epoch) == (8, 1)
    asyncio.run(run())


def test_cancellation_during_parent_lock_does_not_commit_an_envelope():
    async def run():
        async with fixture() as f:
            async with f.factory() as blocker:
                await blocker.scalar(select(Room.id).where(Room.id == f.rooms[0]).with_for_update())
                entered = asyncio.Event()
                async def blocked():
                    async with f.factory() as db:
                        entered.set()
                        await append_event(db, f.rooms[0], f.owners[0], 'public.cancel', 'room', {})
                        await db.commit()
                task = asyncio.create_task(blocked())
                try:
                    await entered.wait()
                    await asyncio.sleep(.05)
                    assert not task.done()
                    task.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await task
                finally:
                    if not task.done():
                        task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    await blocker.rollback()
            async with f.factory() as db:
                assert await counts(db, f.rooms[0]) == (0, 0, 0, 0, 0)
    asyncio.run(run())
