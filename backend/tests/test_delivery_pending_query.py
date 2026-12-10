"""Pending delivery reuse must preserve audience, per-socket cursors and limits."""
import asyncio
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import event, select

from app import live_v2
from app.db.models import RoomDelivery, RoomDeliveryStream
from app.db.session import session_factory
from test_chat_timeline import command, match, post


def connection(user, cursor):
    return SimpleNamespace(user_id=UUID(user), cursor=cursor)


async def heads(room):
    async with session_factory()() as db:
        return dict((await db.execute(select(RoomDeliveryStream.user_id, RoomDeliveryStream.position)
            .where(RoomDeliveryStream.room_id == room))).all())


async def expected(room, boundaries, limit):
    # Independent per-user oracle: no batching, UNNEST or LATERAL expression.
    async with session_factory()() as db:
        return {user: [dict(row) for row in (await db.execute(select(RoomDelivery.__table__).where(
            RoomDelivery.room_id == room, RoomDelivery.user_id == user,
            RoomDelivery.position > cursor).order_by(RoomDelivery.position).limit(limit))).mappings()]
            for user, cursor in boundaries.items()}


def test_pending_batch_preserves_duplicate_socket_cursors_audience_and_limit(monkeypatch):
    async def run():
        async with match() as (clients, ids, base, room):
            host = clients[0]
            for i in range(54):
                await post(host, base + f'/game/players/{ids[1]}/private-messages', command(text=f'Only A {i}'))
            for i in range(4):
                await post(host, base + f'/game/players/{ids[2]}/private-messages', command(text=f'Only B {i}'))
            current = await heads(room)
            a, b, outside = map(UUID, [ids[1], ids[2], ids[4]])
            boundaries = {a: current[a] - 54, b: current[b] - 2, outside: 0}
            sockets = [connection(ids[1], current[a]), connection(ids[1], boundaries[a]),
                connection(ids[2], boundaries[b]), connection(ids[4], 0)]
            feed = live_v2.DeliveryFeed(room, UUID(ids[0]))
            for limit in (50, 2, 50):
                monkeypatch.setattr(live_v2, 'BATCH_SIZE', limit)
                actual = await feed.load_pending(sockets)
                assert actual == await expected(room, boundaries, limit)
                assert len(actual[a]) == limit and len(actual[b]) == 2 and actual[outside] == []
                assert not ({r['source_event_id'] for r in actual[a]} & {r['source_event_id'] for r in actual[b]})
    asyncio.run(run())


def test_pending_compilation_reused_across_rooms_actors_limits_and_int64_cursors(monkeypatch):
    async def run():
        async with match() as (first_clients, first_ids, first_base, first_room):
            async with match() as (second_clients, second_ids, second_base, second_room):
                await post(first_clients[0], first_base + f'/game/players/{first_ids[1]}/private-messages', command(text='First room'))
                await post(second_clients[0], second_base + f'/game/players/{second_ids[2]}/private-messages', command(text='Second room'))
                engine = session_factory().kw['bind'].sync_engine
                observations = []
                def before(conn, cursor, statement, parameters, context, many):
                    if 'FROM unnest(' in statement:
                        observations.append((context.cache_hit.name, context.compiled.cache_key.key))
                event.listen(engine, 'before_cursor_execute', before)
                try:
                    for room, ids, cursor, limit, count in [
                        (first_room, first_ids, 0, 50, 1),
                        (second_room, second_ids, 0, 2, 2),
                        (first_room, first_ids, 2**53 + 7, 50, 3),
                        (second_room, second_ids, 0, 50, 1),
                    ]:
                        monkeypatch.setattr(live_v2, 'BATCH_SIZE', limit)
                        sockets = [connection(user, cursor) for user in ids[1:count + 1]]
                        feed = live_v2.DeliveryFeed(room, UUID(ids[0]))
                        actual = await feed.load_pending(sockets)
                        assert actual == await expected(room, {s.user_id: cursor for s in sockets}, limit)
                    assert len(observations) == 4
                    assert all(key == observations[0][1] for _, key in observations)
                    assert all(hit == 'CACHE_HIT' for hit, _ in observations[1:])
                finally:
                    event.remove(engine, 'before_cursor_execute', before)
    asyncio.run(run())


def test_pending_empty_connections_does_not_open_a_database_session(monkeypatch):
    def forbidden():
        raise AssertionError('Empty feed must not acquire a DB connection')
    monkeypatch.setattr(live_v2, 'session_factory', forbidden)
    feed = live_v2.DeliveryFeed(UUID(int=1), UUID(int=2))
    assert asyncio.run(feed.load_pending([])) == {}
