"""Fresh scalar scope reads preserve authorization and caller flush semantics."""
import asyncio
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, update

from app import live_v2
from app.auth import COOKIE_NAME, now_utc, token_hash
from app.db.models import Room, RoomMember, Session
from app.db.session import session_factory
from test_chat_timeline import match


async def actor_connection(client, user_id):
    async with session_factory()() as db:
        session_id = await db.scalar(select(Session.id).where(
            Session.token_hash == token_hash(client.cookies.get(COOKIE_NAME))))
    return SimpleNamespace(user_id=UUID(user_id), session_id=session_id)


@pytest.mark.parametrize('autoflush', [True, False])
@pytest.mark.parametrize('relation', ['session', 'membership'])
def test_scope_preserves_autoflush_and_no_autoflush_for_uncommitted_revocation(autoflush, relation):
    async def run():
        async with match() as (clients, ids, _base, room):
            connection = await actor_connection(clients[1], ids[1])
            async with session_factory()() as db:
                if relation == 'session':
                    obj = await db.get(Session, connection.session_id)
                    obj.revoked_at = now_utc()
                    denied = 4401
                else:
                    obj = await db.get(RoomMember, (room, connection.user_id))
                    obj.left_at = now_utc()
                    denied = 4403
                if autoflush:
                    code, _, _ = await live_v2.current_scope(db, room, connection)
                else:
                    with db.no_autoflush:
                        code, _, _ = await live_v2.current_scope(db, room, connection)
                assert code == (denied if autoflush else None)
                await db.rollback()
                assert (await live_v2.current_scope(db, room, connection))[0] is None
    asyncio.run(run())


def test_scope_ignores_stale_identity_map_after_another_transaction_revokes_session():
    async def run():
        async with match() as (clients, ids, _base, room):
            connection = await actor_connection(clients[1], ids[1])
            async with session_factory()() as reader:
                cached_session = await reader.get(Session, connection.session_id)
                assert cached_session.revoked_at is None
                assert (await live_v2.current_scope(reader, room, connection))[0] is None
                async with session_factory()() as writer:
                    await writer.execute(update(Session).where(Session.id == connection.session_id).values(revoked_at=now_utc()))
                    await writer.commit()
                assert (await live_v2.current_scope(reader, room, connection))[0] == 4401
    asyncio.run(run())


def test_absent_member_and_stream_preserve_owner_access_and_deny_nonmember_or_wrong_session():
    async def run():
        async with match() as (clients, ids, _base, _room):
            host = await actor_connection(clients[0], ids[0])
            outsider = await actor_connection(clients[1], ids[1])
            async with session_factory()() as db:
                empty = Room(owner_user_id=host.user_id, code=uuid4().hex[:12], name='No stream', seat_limit=2)
                db.add(empty)
                await db.commit()
                empty_id = empty.id
            try:
                async with session_factory()() as db:
                    assert (await live_v2.current_scope(db, empty_id, host))[:2] == (None, 0)
                    assert (await live_v2.current_scope(db, empty_id, outsider))[0] == 4403
                    wrong = SimpleNamespace(user_id=host.user_id, session_id=outsider.session_id)
                    assert (await live_v2.current_scope(db, empty_id, wrong))[0] == 4401
                    assert await live_v2.current_scope(db, uuid4(), host) == (4404, 0, None)
                feed = live_v2.DeliveryFeed(empty_id, host.user_id)
                scopes = await feed.load_access([host, outsider])
                assert scopes[host.session_id][:2] == (None, 0)
                assert scopes[outsider.session_id][0] == 4403
            finally:
                async with session_factory()() as db:
                    await db.delete(await db.get(Room, empty_id))
                    await db.commit()
    asyncio.run(run())
