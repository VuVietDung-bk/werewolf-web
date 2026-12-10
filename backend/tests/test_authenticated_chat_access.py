"""One-query chat authentication preserves HTTP errors, snapshots and ACK freshness."""
import asyncio
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import event, select, update

from app import auth, chat_access, chat_badges
from app.db.models import Session
from app.db.session import session_factory
from test_channels import addressed, catalog, find, v2
from test_chat_access import sql_calls
from test_chat_reads import read
from test_chat_timeline import command, match


@pytest.mark.parametrize('endpoint', ['snapshot', 'read-state', 'timeline', 'changes', 'read'])
def test_chat_reads_use_one_auth_access_statement_and_ACK_keeps_fresh_check(endpoint):
    async def run():
        async with match() as (clients, _ids, base, _room):
            host, player, *_ = clients
            common = find(await catalog(player, base), 'common')
            sent = (await addressed(host, base, common, command(text='Combined scope receipt'))).json()
            channel = v2(base) + '/' + common['id']
            initial = await player.get(channel + '/timeline')
            with sql_calls() as calls:
                if endpoint == 'read':
                    response = await read(player, base, common, 'chat:' + sent['id'])
                elif endpoint == 'changes':
                    response = await player.get(channel + '/changes', params={'cursor': initial.json()['next_changes']})
                else:
                    path = v2(base) + '/' + endpoint if endpoint in ('snapshot', 'read-state') else channel + '/' + endpoint
                    response = await player.get(path)
            assert response.status_code == (204 if endpoint == 'read' else 200), response.text
            joined = [q for q in calls if 'JOIN sessions' in q and 'LEFT OUTER JOIN rooms' in q]
            separate_auth = [q for q in calls if 'JOIN sessions' in q and 'LEFT OUTER JOIN rooms' not in q]
            assert len(joined) == 1 and not separate_auth
            # The later ACK recheck is deliberately separate and remains fresh.
            actor_reads = [q for q in calls if 'FROM rooms LEFT OUTER JOIN room_members' in q]
            assert len(actor_reads) == int(endpoint == 'read')
    asyncio.run(run())


def test_authentication_and_handler_error_precedence_remain_unchanged():
    async def run():
        async with match() as (clients, _ids, base, _room):
            host, player, *_, outsider = clients
            common = find(await catalog(player, base), 'common')
            channel = v2(base) + '/' + common['id']
            # Authenticated outsiders still receive handler validation errors
            # before room authorization, as with the original two-query path.
            assert (await outsider.get(channel + '/timeline', params={'unsupported': '1'})).status_code == 422
            assert (await outsider.get(channel + '/timeline', params={'before': 'a', 'after': 'b'})).status_code == 422
            assert (await outsider.get(channel + '/changes', params={'unsupported': '1'})).status_code == 422
            assert (await outsider.get(channel + '/timeline')).status_code == 403
            missing = f'/api/v2/rooms/{uuid4()}/channels/{uuid4()}'
            assert (await player.get(missing + '/timeline', params={'around_item': 'invalid'})).status_code == 422
            assert (await player.get(missing + '/timeline')).status_code == 404
            outsider.cookies.clear()
            for path in (channel, missing, '/api/v2/rooms/not-a-uuid/channels/not-a-uuid'):
                assert (await outsider.get(path + '/timeline', params={'unsupported': '1'})).status_code == 401
            assert (await player.get('/api/v2/rooms/not-a-uuid/channels/not-a-uuid/timeline')).status_code == 422
            for endpoint in ('snapshot', 'read-state'):
                malformed = '/api/v2/rooms/not-a-uuid/channels/' + endpoint
                assert (await outsider.get(malformed)).status_code == 401
                assert (await player.get(malformed)).status_code == 422
    asyncio.run(run())


def test_snapshot_sets_repeatable_read_before_combined_authentication(monkeypatch):
    async def run():
        async with match() as (clients, _ids, base, _room):
            original = chat_access.load_authenticated_chat_access
            observed = []
            async def capture(db, *args, **kwargs):
                observed.append(await (await db.connection()).get_isolation_level())
                return await original(db, *args, **kwargs)
            monkeypatch.setattr(chat_access, 'load_authenticated_chat_access', capture)
            original_badges = chat_badges.load_authenticated_read_state
            async def capture_badges(db, *args, **kwargs):
                observed.append(await (await db.connection()).get_isolation_level())
                return await original_badges(db, *args, **kwargs)
            monkeypatch.setattr(chat_badges, 'load_authenticated_read_state', capture_badges)
            assert (await clients[1].get(v2(base) + '/snapshot')).status_code == 200
            assert (await clients[1].get(v2(base) + '/read-state')).status_code == 200
            assert observed == ['REPEATABLE READ', 'READ COMMITTED']
    asyncio.run(run())


def test_combined_query_keeps_token_room_channel_clock_and_revocation_bound(monkeypatch):
    async def run():
        async with match() as (one, ids1, base1, room1):
            async with match() as (two, ids2, base2, room2):
                common1 = find(await catalog(one[1], base1), 'common')
                common2 = find(await catalog(two[1], base2), 'common')
                async with session_factory()() as db:
                    held = []
                    for client, expected, room, channel in ((one[1], ids1[1], room1, common1),
                            (two[1], ids2[1], room2, common2), (one[1], ids1[1], room1, common1)):
                        scope = await chat_access.load_authenticated_chat_access(db, room, client.cookies[auth.COOKIE_NAME], channel_id=UUID(channel['id']))
                        held.append(scope)
                        assert str(scope.user.id) == expected and str(scope.access.resolved_channel.id) == channel['id']
                    wrong = await chat_access.load_authenticated_chat_access(db, room2, one[1].cookies[auth.COOKIE_NAME], channel_id=UUID(common1['id']))
                    with pytest.raises(HTTPException) as error:
                        _ = wrong.access
                    assert error.value.status_code == 403
                    stamp = auth.now_utc()
                    monkeypatch.setattr(auth, 'now_utc', lambda: stamp + timedelta(days=31))
                    with pytest.raises(HTTPException) as error:
                        await chat_access.load_authenticated_chat_access(db, room1, one[1].cookies[auth.COOKIE_NAME])
                    assert error.value.status_code == 401
                    monkeypatch.setattr(auth, 'now_utc', lambda: stamp)
                    async with session_factory()() as revoker:
                        await revoker.execute(update(Session).where(Session.token_hash == auth.token_hash(two[1].cookies[auth.COOKIE_NAME])).values(revoked_at=stamp))
                        await revoker.commit()
                    with pytest.raises(HTTPException) as error:
                        await chat_access.load_authenticated_chat_access(db, room2, two[1].cookies[auth.COOKIE_NAME])
                    assert error.value.status_code == 401
                    assert (await chat_access.load_authenticated_chat_access(db, room1, one[1].cookies[auth.COOKIE_NAME])).access.actor_id == UUID(ids1[1])
    asyncio.run(run())
