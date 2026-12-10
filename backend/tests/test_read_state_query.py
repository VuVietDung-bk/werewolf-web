"""Badge reads need fresh membership, never another actor's unread or role data."""
import asyncio
from datetime import timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select, update

from app import auth, chat_badges
from app.channel_registry import register_channels
from app.db.events import append_event
from app.db.models import ChatMessage, Room, RoomChannel, RoomMember, Session
from app.main import app
from test_chat_access import sql_calls
from test_chat_reads import read
from test_chat_timeline import match, command, post
from test_channels import addressed, catalog, find, v2
from test_event_envelope import fixture


async def tokens(f):
    result = []
    async with f.factory() as db:
        for uid in (f.owners[0], f.players[0][0], f.players[0][1]):
            session, cookie = auth.new_session(uid)
            db.add(session)
            await db.flush()
            result.append((cookie, session.id))
        await register_channels(db, f.rooms[0], {('common', ''), ('announcement', ''), ('vote', '')})
        await db.commit()
    return result


def test_one_badge_statement_works_without_role_rows_and_never_selects_role_data():
    async def run():
        async with fixture() as f:
            cookies = await tokens(f)
            async with f.factory() as db:
                source = await append_event(db, f.rooms[0], f.players[0][0], 'chat.sent', 'room', {'channel': 'common'})
                db.add(ChatMessage(room_id=f.rooms[0], event_id=source.id, sequence=source.sequence,
                    updated_sequence=source.sequence, channel='common', sender_user_id=f.players[0][0],
                    recipient_ids=[], text='Membership-only badge', created_at=source.created_at))
                await db.commit()
                common = await db.scalar(select(RoomChannel.id).where(RoomChannel.room_id == f.rooms[0], RoomChannel.kind == 'common'))
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                for index, expected in ((0, [str(common)]), (1, []), (2, [str(common)]), (0, [str(common)])):
                    with sql_calls() as calls:
                        response = await client.get(f'/api/v2/rooms/{f.rooms[0]}/channels/read-state',
                            headers={'Cookie': f'{auth.COOKIE_NAME}={cookies[index][0]}'})
                    assert response.status_code == 200, response.text
                    assert response.json() == {'unread_channel_ids': expected}
                    assert len(calls) == 1
                    assert not any(name in calls[0] for name in ('role_snapshots', 'role_assignments', 'player_states', 'chat_mutes'))
    asyncio.run(run())


def test_badge_query_keeps_room_actor_private_channels_and_ACKs_separate():
    async def run():
        async with match() as (one, ids1, base1, room1):
            async with match() as (two, _ids2, base2, _room2):
                common1 = find(await catalog(one[1], base1), 'common')
                common2 = find(await catalog(two[1], base2), 'common')
                message1 = (await addressed(one[0], base1, common1, command(text='Room one unread'))).json()
                await addressed(two[0], base2, common2, command(text='Room two unread'))
                await post(one[0], base1 + f'/game/players/{ids1[2]}/private-messages', command(text='Only B sees this'))
                other_dm = find(await catalog(one[2], base1), 'moderator_dm')['id']
                for client, base, common in ((one[1], base1, common1), (two[1], base2, common2), (one[1], base1, common1)):
                    response = await client.get(v2(base) + '/read-state', params={'user_id': ids1[2]})
                    assert response.status_code == 200
                    unread = response.json()['unread_channel_ids']
                    assert common['id'] in unread and other_dm not in unread
                assert (await one[1].get(v2(base2) + '/read-state')).status_code == 403
                assert (await read(one[1], base1, common1, 'chat:' + message1['id'])).status_code == 204
                assert common1['id'] not in (await one[1].get(v2(base1) + '/read-state')).json()['unread_channel_ids']
                other = (await one[2].get(v2(base1) + '/read-state')).json()['unread_channel_ids']
                assert common1['id'] in other and other_dm in other
    asyncio.run(run())


def test_badges_recheck_session_clock_revocation_membership_and_finished_consent(monkeypatch):
    async def run():
        async with fixture() as f:
            cookies = await tokens(f)
            token, sid = cookies[1]
            stamp = auth.now_utc()
            async with f.factory() as held:
                cached = await held.get(Session, sid)
                assert await chat_badges.load_authenticated_read_state(held, f.rooms[0], token) == set()
                monkeypatch.setattr(auth, 'now_utc', lambda: stamp + timedelta(days=31))
                with pytest.raises(HTTPException) as error:
                    await chat_badges.load_authenticated_read_state(held, f.rooms[0], token)
                assert error.value.status_code == 401
                monkeypatch.setattr(auth, 'now_utc', lambda: stamp)
                async with f.factory() as writer:
                    await writer.execute(update(Session).where(Session.id == sid).values(revoked_at=stamp))
                    await writer.commit()
                assert cached.revoked_at is None
                with pytest.raises(HTTPException) as error:
                    await chat_badges.load_authenticated_read_state(held, f.rooms[0], token)
                assert error.value.status_code == 401
                async with f.factory() as writer:
                    await writer.execute(update(Session).where(Session.id == sid).values(revoked_at=None))
                    await writer.execute(update(RoomMember).where(RoomMember.room_id == f.rooms[0],
                        RoomMember.user_id == f.players[0][0]).values(left_at=stamp))
                    await writer.commit()
                with pytest.raises(HTTPException) as error:
                    await chat_badges.load_authenticated_read_state(held, f.rooms[0], token)
                assert error.value.status_code == 403
                async with f.factory() as writer:
                    await writer.execute(update(Room).where(Room.id == f.rooms[0]).values(status='finished'))
                    await writer.commit()
                assert await chat_badges.load_authenticated_read_state(held, f.rooms[0], token) == set()
                async with f.factory() as writer:
                    await writer.execute(update(RoomMember).where(RoomMember.room_id == f.rooms[0],
                        RoomMember.user_id == f.players[0][0]).values(consent_version='revoked'))
                    await writer.commit()
                with pytest.raises(HTTPException) as error:
                    await chat_badges.load_authenticated_read_state(held, f.rooms[0], token)
                assert error.value.status_code == 403
    asyncio.run(run())


def test_badge_authentication_precedes_invalid_path_and_room_errors():
    async def run():
        async with fixture() as f:
            cookies = await tokens(f)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                missing = f'/api/v2/rooms/{uuid4()}/channels/read-state'
                malformed = '/api/v2/rooms/not-a-uuid/channels/read-state'
                for path in (missing, malformed):
                    assert (await client.get(path)).status_code == 401
                    assert (await client.get(path, headers={'Cookie': f'{auth.COOKIE_NAME}=invalid'})).status_code == 401
                headers = {'Cookie': f'{auth.COOKIE_NAME}={cookies[1][0]}'}
                assert (await client.get(malformed, headers=headers)).status_code == 422
                assert (await client.get(missing, headers=headers)).status_code == 404
    asyncio.run(run())
