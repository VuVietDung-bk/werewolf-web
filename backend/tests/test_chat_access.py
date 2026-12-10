"""SQL.1: bounded actor reads, catalog parity, and fresh authority after waits."""
import asyncio
from contextlib import contextmanager
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import event, select

from app import auth, channels, chat
from app.chat_access import load_chat_access
from app.db.models import (ChatMessage, ChatMute, GameEvent, PlayerState, RoleSnapshot,
                           Room, RoomChannel, RoomMember, User)
from app.db.session import session_factory
from test_channels import addressed, catalog, find, v2
from test_chat_timeline import command, match, post


@contextmanager
def sql_calls():
    calls = []
    engine = session_factory().kw['bind'].sync_engine
    def before(conn, cursor, statement, parameters, context, many):
        calls.append(statement)
    event.listen(engine, 'before_cursor_execute', before)
    try:
        yield calls
    finally:
        event.remove(engine, 'before_cursor_execute', before)


async def assert_catalog_parity(room_id, actor_ids):
    for actor_id in actor_ids:
        async with session_factory()() as db:
            user = await db.get(User, UUID(actor_id))
            expected = {ref.id: ref for ref in await channels.visible_channels(
                db, room_id, user, include_activity=False)}
            all_ids = list((await db.scalars(select(RoomChannel.id).where(RoomChannel.room_id == room_id))).all())
        for channel_id in all_ids + [uuid4()]:
            async with session_factory()() as db:
                user = await db.get(User, UUID(actor_id))
                if channel_id in expected:
                    assert await channels.resolve_channel(db, room_id, channel_id, user) == expected[channel_id]
                else:
                    with pytest.raises(HTTPException) as error:
                        await channels.resolve_channel(db, room_id, channel_id, user)
                    assert error.value.status_code == 404
            async with session_factory()() as db:
                user = await db.get(User, UUID(actor_id))
                access = await load_chat_access(db, room_id, user.id, channel_id=channel_id)
                if channel_id in expected:
                    assert await channels.resolve_channel(db, room_id, channel_id, user, access=access) == expected[channel_id]
                else:
                    with pytest.raises(HTTPException) as error:
                        await channels.resolve_channel(db, room_id, channel_id, user, access=access)
                    assert error.value.status_code == 404


def test_query_templates_keep_room_actor_token_and_expiration_local(monkeypatch):
    async def run():
        async with match() as (one,one_ids,_base_one,room_one):
            async with match() as (two,two_ids,_base_two,room_two):
                async with session_factory()() as db:
                    # Interleave IDs and failures through the same statement and
                    # DB session. A cached actor/room value would leak access.
                    for room,ids in [(room_one,one_ids),(room_two,two_ids),(room_one,one_ids)]:
                        assert (await load_chat_access(db,room,UUID(ids[1]))).actor_id==UUID(ids[1])
                        other=two_ids[1] if room==room_one else one_ids[1]
                        with pytest.raises(HTTPException) as error:await load_chat_access(db,room,UUID(other),fresh=True)
                        assert error.value.status_code==403
                    for client,expected in [(one[1],one_ids[1]),(two[1],two_ids[1]),(one[1],one_ids[1])]:
                        identity=await auth.lookup_session(db,client.cookies[auth.COOKIE_NAME])
                        assert str(identity[0].id)==expected
                    stamp=auth.now_utc()
                    monkeypatch.setattr(auth,'now_utc',lambda:stamp+timedelta(days=31))
                    assert await auth.lookup_session(db,one[1].cookies[auth.COOKIE_NAME]) is None
                    monkeypatch.setattr(auth,'now_utc',lambda:stamp)
                    identity=await auth.lookup_session(db,two[1].cookies[auth.COOKIE_NAME])
                    assert str(identity[0].id)==two_ids[1]
                    # Revocation must be seen even with this session's earlier
                    # identity still referenced; the SQL predicate executes anew.
                    async with session_factory()() as revoker:
                        from app.db.models import Session
                        row=await revoker.get(Session,identity[1].id);row.revoked_at=stamp
                        await revoker.commit()
                    assert await auth.lookup_session(db,two[1].cookies[auth.COOKIE_NAME]) is None
                    assert await auth.lookup_session(db,one[1].cookies[auth.COOKIE_NAME]) is not None
    asyncio.run(run())


def test_optional_actor_rows_and_catalog_parity_across_lifecycle():
    async def run():
        async with match(start=False) as (clients, ids, base, room_id):
            host, *_ = clients
            # Neither the host nor lobby members have role/state rows.
            async with session_factory()() as db:
                for actor_id in ids[:4]:
                    with sql_calls() as calls:
                        access = await load_chat_access(db, room_id, UUID(actor_id))
                    assert len(calls) == 1 and access.role_state is None
                    assert (access.member is None) == access.is_host
                with pytest.raises(HTTPException) as error:
                    await load_chat_access(db, room_id, UUID(ids[-1]))
                assert error.value.status_code == 403
                with pytest.raises(HTTPException) as error:
                    await load_chat_access(db, uuid4(), UUID(ids[0]))
                assert error.value.status_code == 404
            await assert_catalog_parity(room_id, ids[:4])
        async with match() as (clients, ids, base, room_id):
            host, a, *_ = clients
            await assert_catalog_parity(room_id, ids[:4])
            assignments = (await host.get(base + '/roles/assignments')).json()
            wolf_id = next(row['user_id'] for row in assignments if row['role']['team_chat_label'])
            await post(host, base + '/game/advance', {'expected_phase_type':'day', 'expected_round_number':0})
            team = find(await catalog(host, base), 'team')
            await addressed(host, base, team, command(text='Evidence for old-team history'))
            await post(host, base + f'/game/players/{wolf_id}/actions', command(action='change_team', text='New team'))
            await assert_catalog_parity(room_id, ids[:4])
            await post(host, base + f'/players/{ids[1]}/kick', command(reason='Departed DM parity'))
            await assert_catalog_parity(room_id, [ids[0], ids[2], ids[3]])
            await post(host, base + '/game/finish', {'result_label':'Done', 'result_reason':'Postgame parity'})
            # Includes the departed consenting member and all expanded DMs.
            await assert_catalog_parity(room_id, ids[:4])
            async with session_factory()() as db:
                member = await db.get(RoomMember, (room_id, UUID(ids[1])))
                member.consent_version = 'invalid'
                await db.commit()
            assert (await a.get(v2(base))).status_code == 403
            assert (await a.get(v2(base) + '/' + team['id'] + '/timeline')).status_code == 403
    asyncio.run(run())


def test_common_read_query_budget_and_request_scoped_authority():
    async def run():
        async with match() as (clients, ids, base, room_id):
            host, a, *_ = clients
            common = find(await catalog(a, base), 'common')
            # Count actual HTTP work including session authentication. Item reads
            # must not reconstruct sidebar/unrelated DM and team presentation.
            with sql_calls() as calls:
                response = await a.get(v2(base) + '/' + common['id'] + '/timeline')
            assert response.status_code == 200, response.text
            assert len(calls) <= 3
            with sql_calls() as calls:
                changes = await a.get(v2(base) + '/' + common['id'] + '/changes',
                    params={'cursor':response.json()['next_changes']})
            assert changes.status_code == 200 and changes.json()['changes'] == []
            assert len(calls) <= 4
            # A subsequent request never reuses another request's authority.
            await post(host, base + f'/players/{ids[1]}/kick', command(reason='No permission cache'))
            assert (await a.get(v2(base) + '/' + common['id'] + '/timeline')).status_code == 403
    asyncio.run(run())


def test_joined_channel_scope_is_bound_to_actor_room_and_channel():
    async def run():
        async with match() as (one, ids1, base1, room1):
            async with match() as (two, ids2, base2, room2):
                common1 = find(await catalog(one[1], base1), 'common')
                common2 = find(await catalog(two[1], base2), 'common')
                async with session_factory()() as db:
                    user1 = await db.get(User, UUID(ids1[1]))
                    user2 = await db.get(User, UUID(ids2[1]))
                    for room, actor, channel in ((room1, user1, common1), (room2, user2, common2),
                                                 (room1, user1, common1)):
                        with sql_calls() as calls:
                            access = await load_chat_access(db, room, actor.id, channel_id=UUID(channel['id']))
                            resolved = await channels.resolve_channel(db, room, UUID(channel['id']), actor, access=access)
                        assert len(calls) == 1 and str(resolved.id) == channel['id']
                    # A supplied scope cannot grant authority to another actor
                    # or room, even if the target UUID is otherwise valid.
                    for room, actor in ((room1, user2), (room2, user1)):
                        with pytest.raises(ValueError):
                            await channels.resolve_channel(db, room, UUID(common1['id']), actor, access=access)
                    # Another channel in the same scope must be read on its own;
                    # never reuse a preloaded common channel for a DM/team UUID.
                    dm = find(await catalog(one[1], base1), 'moderator_dm')
                    with sql_calls() as calls:
                        resolved = await channels.resolve_channel(db, room1, UUID(dm['id']), user1, access=access)
                    assert str(resolved.id) == dm['id'] and calls
                    for missing in (uuid4(), UUID(common2['id'])):
                        with sql_calls() as calls:
                            absent = await load_chat_access(db, room1, user1.id, channel_id=missing)
                            with pytest.raises(HTTPException) as error:
                                await channels.resolve_channel(db, room1, missing, user1, access=absent)
                        assert error.value.status_code == 404 and len(calls) == 1
                    # Membership is checked before exposing even an absent row.
                    with pytest.raises(HTTPException) as error:
                        await load_chat_access(db, room1, user2.id, channel_id=uuid4())
                    assert error.value.status_code == 403
                    with pytest.raises(HTTPException) as error:
                        await load_chat_access(db, uuid4(), user1.id, channel_id=uuid4())
                    assert error.value.status_code == 404
                    # Fresh loads still invalidate identity-map membership
                    # after another request kicks this previously loaded actor.
                    await post(one[0], base1 + f'/players/{ids1[1]}/kick', command(reason='Joined scope fresh check'))
                    with pytest.raises(HTTPException) as error:
                        await load_chat_access(db, room1, user1.id, channel_id=UUID(common1['id']), fresh=True)
                    assert error.value.status_code == 403
    asyncio.run(run())


def test_host_team_capabilities_do_not_load_roster_and_match_overrides(monkeypatch):
    async def run():
        async with match() as (clients, ids, base, room_id):
            host = clients[0]
            ref = find(await catalog(host, base), 'team')
            async with session_factory()() as db:
                actor = await db.get(User, UUID(ids[0]))
                access = await load_chat_access(db, room_id, actor.id)
                async def no_roster(*args, **kwargs):
                    raise AssertionError('Single-channel resolution rebuilt the roster')
                monkeypatch.setattr(chat, 'team_roster', no_roster)
                with sql_calls() as calls:
                    await channels.resolve_channel(db, room_id, UUID(ref['id']), actor, access=access)
                assert len(calls) == 2  # target channel + target team EXISTS
            # Compare targeted membership to roster semantics when an override
            # clears a team, changes effective role, or a death is still private.
            async with session_factory()() as db:
                states = list((await db.scalars(select(PlayerState).where(PlayerState.room_id == room_id))).all())
                for state in states:
                    state.team_chat_override_set = True
                    state.team_chat_label_override = None
                await db.commit()
            async with session_factory()() as db:
                actor = await db.get(User, UUID(ids[0]))
                with pytest.raises(HTTPException) as error:
                    await channels.resolve_channel(db, room_id, UUID(ref['id']), actor)
                assert error.value.status_code == 404  # no history and no members
                state = states[0]
                stored = await db.get(PlayerState, (room_id, state.user_id))
                stored.team_chat_label_override = ref['team_label']
                stored.is_alive = False
                await db.commit()
            async with session_factory()() as db:
                access = await load_chat_access(db, room_id, UUID(ids[0]))
                assert not await chat.team_has_members(db, access, ref['team_label'])
                access.room.chat_policy = {'dead_team_send': True}
                assert await chat.team_has_members(db, access, ref['team_label'])
                stored = await db.get(PlayerState, (room_id, states[0].user_id))
                stored.team_chat_override_set = False
                stored.current_role_id = UUID(next(role['id'] for role in access.snapshot.definitions
                    if role.get('team_chat_label') == ref['team_label']))
                assert await chat.team_has_members(db, access, ref['team_label'])
                stored.current_role_id = UUID(next(role['id'] for role in access.snapshot.definitions
                    if not role.get('team_chat_label')))
                assert not await chat.team_has_members(db, access, ref['team_label'])
    asyncio.run(run())


@pytest.mark.parametrize('change', ['mute', 'team', 'role', 'dead', 'pause', 'phase', 'finish', 'consent'])
def test_send_discards_prelock_context_when_authority_changes(monkeypatch, change):
    async def run():
        async with match() as (clients, ids, base, room_id):
            host = clients[0]
            assignments = (await host.get(base + '/roles/assignments')).json()
            actor_id = next(row['user_id'] for row in assignments if row['role']['team_chat_label'])
            actor = clients[ids.index(actor_id)]
            team_case = change in {'team', 'role'}
            if team_case:
                await post(host, base + '/game/advance', {'expected_phase_type':'day', 'expected_round_number':0})
            ref = find(await catalog(actor, base), 'team' if team_case else 'common')
            if team_case:
                assert (await addressed(host, base, ref, command(text='Old audience proof'))).status_code == 200
            entered = asyncio.Event()
            original = channels.require_room_access
            stale = []
            async def before_lock(db, rid, uid):
                result = await original(db, rid, uid)
                # Hold a deliberately stale ORM graph in the same session.
                # populate_existing after the lock must replace these values.
                stale.append(await load_chat_access(db, rid, uid))
                entered.set()
                return result
            monkeypatch.setattr(channels, 'require_room_access', before_lock)
            body = command(text='Must not commit after authority changed')
            pending = None
            try:
                async with session_factory()() as db:
                    room = await db.scalar(select(Room).where(Room.id == room_id).with_for_update())
                    pending = asyncio.create_task(addressed(actor, base, ref, body))
                    await asyncio.wait_for(entered.wait(), 3)
                    assert stale
                    state = await db.get(PlayerState, (room_id, UUID(actor_id)))
                    if change == 'mute':
                        db.add(ChatMute(room_id=room_id, user_id=UUID(actor_id), is_muted=True,
                                        reason='Concurrent mute', actor_user_id=UUID(ids[0])))
                    elif change == 'team':
                        state.team_chat_override_set = True
                        state.team_chat_label_override = 'Different audience'
                    elif change == 'role':
                        snapshot = await db.get(RoleSnapshot, room_id)
                        state.current_role_id = UUID(next(role['id'] for role in snapshot.definitions
                                                          if not role.get('team_chat_label')))
                    elif change == 'dead':
                        state.is_alive = False  # Death remains unpublished.
                    elif change == 'pause':
                        room.is_paused = True
                    elif change == 'phase':
                        room.phase_type = 'night'
                    elif change == 'finish':
                        room.status = 'finished'
                    else:
                        member = await db.get(RoomMember, (room_id, UUID(actor_id)))
                        member.consent_version = 'invalid'
                    await db.commit()
                response = await asyncio.wait_for(pending, 4)
                assert response.status_code == 403, response.text
                async with session_factory()() as db:
                    assert await db.scalar(select(GameEvent.id).where(GameEvent.room_id == room_id,
                        GameEvent.client_request_id == UUID(body['client_request_id']))) is None
                    assert await db.scalar(select(ChatMessage.id).where(ChatMessage.room_id == room_id,
                        ChatMessage.text == body['text'])) is None
            finally:
                if pending is not None and not pending.done():
                    pending.cancel()
                    await asyncio.gather(pending, return_exceptions=True)
    asyncio.run(run())
