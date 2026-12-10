"""A narrow postwait ACK guard must still observe current membership."""
import asyncio
from uuid import UUID, uuid4

from fastapi import HTTPException
import pytest
from sqlalchemy import event, update

from app import auth, chat_reads
from app.ack_membership import require_ack_membership
from app.chat_access import load_authenticated_chat_access
from app.db.models import Room, RoomMember
from app.db.session import session_factory
from test_chat_timeline import command, match, ORIGIN
from test_channels import addressed, catalog, find, v2
from test_event_envelope import fixture


@pytest.mark.parametrize('autoflush', [True, False])
def test_guard_preserves_pending_membership_autoflush_and_no_autoflush(autoflush):
    async def run():
        async with fixture() as f, f.factory() as db:
            rid, uid = f.rooms[0], f.players[0][0]
            member = await db.get(RoomMember, (rid, uid))
            member.left_at = auth.now_utc()
            if autoflush:
                with pytest.raises(HTTPException) as error:
                    await require_ack_membership(db, rid, uid)
                assert error.value.status_code == 403
            else:
                with db.no_autoflush:
                    await require_ack_membership(db, rid, uid)
            await db.rollback()
            await require_ack_membership(db, rid, uid)
    asyncio.run(run())


def test_guard_ignores_cached_rows_and_tracks_postgame_left_member_consent():
    async def run():
        async with fixture() as f, f.factory() as reader:
            rid, uid = f.rooms[0], f.players[0][0]
            cached_room = await reader.get(Room, rid)
            cached_member = await reader.get(RoomMember, (rid, uid))
            await require_ack_membership(reader, rid, uid)
            async with f.factory() as writer:
                await writer.execute(update(RoomMember).where(RoomMember.room_id == rid,
                    RoomMember.user_id == uid).values(left_at=auth.now_utc()))
                await writer.commit()
            assert cached_member.left_at is None
            with pytest.raises(HTTPException) as error:
                await require_ack_membership(reader, rid, uid)
            assert error.value.status_code == 403
            async with f.factory() as writer:
                await writer.execute(update(Room).where(Room.id == rid).values(status='finished'))
                await writer.commit()
            assert cached_room.status == 'playing'
            await require_ack_membership(reader, rid, uid)
            async with f.factory() as writer:
                await writer.execute(update(RoomMember).where(RoomMember.room_id == rid,
                    RoomMember.user_id == uid).values(consent_version='revoked'))
                await writer.commit()
            with pytest.raises(HTTPException) as error:
                await require_ack_membership(reader, rid, uid)
            assert error.value.status_code == 403
    asyncio.run(run())


def test_guard_keeps_room_actor_owner_and_missing_room_boundaries():
    async def run():
        async with fixture() as f, f.factory() as db:
            for ri in (0, 1, 0):
                await require_ack_membership(db, f.rooms[ri], f.owners[ri])
                await require_ack_membership(db, f.rooms[ri], f.players[ri][0])
                with pytest.raises(HTTPException) as error:
                    await require_ack_membership(db, f.rooms[ri], f.players[1-ri][0])
                assert error.value.status_code == 403
            with pytest.raises(HTTPException) as error:
                await require_ack_membership(db, uuid4(), f.owners[0])
            assert error.value.status_code == 404
    asyncio.run(run())


def test_fast_http_ack_narrows_postwait_but_generic_service_keeps_full_refresh():
    async def run():
        async with match() as (clients, _ids, base, rid):
            host, a, *_ = clients
            ref = find(await catalog(a, base), 'common')
            sent = (await addressed(host, base, ref, command(text='Fresh ACK guard'))).json()
            body = chat_reads.ReadInput(visible_item_id='chat:' + sent['id'])
            queries = []

            def capture(_c, _cu, sql, _p, _ctx, _many):
                queries.append(sql)

            engine = session_factory().kw['bind'].sync_engine
            event.listen(engine, 'before_cursor_execute', capture)
            try:
                response = await a.post(v2(base) + '/' + ref['id'] + '/read',
                    json=body.model_dump(mode='json'), headers={'Origin': ORIGIN})
            finally:
                event.remove(engine, 'before_cursor_execute', capture)
            assert response.status_code == 204 and len(queries) == 3
            assert queries[1].startswith('INSERT INTO channel_reads')
            assert 'room_members' in queries[-1] and 'role_snapshots' not in queries[-1]
            async with session_factory()() as db:
                scope = await load_authenticated_chat_access(db, rid,
                    a.cookies.get(auth.COOKIE_NAME), channel_id=UUID(ref['id']))
                queries.clear()
                event.listen(engine, 'before_cursor_execute', capture)
                try:
                    response = await chat_reads.acknowledge_read(rid, UUID(ref['id']), body, scope=scope, db=db)
                finally:
                    event.remove(engine, 'before_cursor_execute', capture)
                assert response.status_code == 204 and len(queries) == 3
                assert 'role_snapshots' in queries[-1] and 'chat_mutes' in queries[-1]
    asyncio.run(run())
