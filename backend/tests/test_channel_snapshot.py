"""One coherent metadata RPC and actor-only read badges without changing legacy APIs."""
import asyncio
from uuid import UUID, uuid4

from sqlalchemy import func, select, text

from app import channels
from app.db.models import GameEvent, Outbox, Room
from app.db.session import session_factory
from test_chat_access import sql_calls
from test_chat_timeline import command, match, post
from test_chat_timeline_v2 import assert_no_ordinals
from test_channels import addressed, catalog, find, v2
from test_chat_reads import read


def test_snapshot_matches_existing_endpoints_and_is_read_only():
    async def run():
        async with match() as (clients, ids, base, room_id):
            host, a, b, *_ = clients
            dm = find(await catalog(host, base), 'moderator_dm', participant_user_id=ids[1])
            assert (await addressed(host, base, dm, command(text='Snapshot private source'))).status_code == 200
            async with session_factory()() as db:
                before = ((await db.get(Room, room_id)).version,
                    await db.scalar(select(func.count()).select_from(GameEvent)),
                    await db.scalar(select(func.count()).select_from(Outbox)))
            for actor in (host, a, b):
                old_catalog = await catalog(actor, base)
                old_context = (await actor.get(base + '/chat/context')).json()
                snapshot = await actor.get(v2(base) + '/snapshot')
                assert snapshot.status_code == 200, snapshot.text
                value = snapshot.json()
                assert_no_ordinals(value)
                assert value['channels'] == old_catalog
                assert value['context'] == {**old_context, 'activity': []}
                assert (await actor.get(v2(base) + '/snapshot')).json() == value
            async with session_factory()() as db:
                after = ((await db.get(Room, room_id)).version,
                    await db.scalar(select(func.count()).select_from(GameEvent)),
                    await db.scalar(select(func.count()).select_from(Outbox)))
                assert before == after
                # SQLAlchemy must restore the connection's usual isolation.
                assert await db.scalar(text('SHOW transaction_isolation')) == 'read committed'
    asyncio.run(run())


def test_read_state_uses_delivery_audience_and_keeps_arrivals_unread():
    async def run():
        async with match() as (clients, ids, base, room_id):
            host, a, b, *_ = clients
            common = find(await catalog(a, base), 'common')
            first = (await addressed(host, base, common, command(text='First visible'))).json()
            dm = find(await catalog(host, base), 'moderator_dm', participant_user_id=ids[1])
            await addressed(host, base, dm, command(text='Only A'))
            before_b = (await b.get(v2(base) + '/read-state')).json()
            with sql_calls() as calls:
                response = await a.get(v2(base) + '/read-state')
            assert response.status_code == 200 and len(calls) <= 3
            assert set(response.json()['unread_channel_ids']) == {common['id'], dm['id']}
            assert set(before_b['unread_channel_ids']) == {common['id']}
            # The ACK is for its exact visible source, never for a later arrival.
            await addressed(host, base, common, command(text='Arrived before ACK'))
            assert (await read(a, base, common, 'chat:' + first['id'])).status_code == 204
            assert common['id'] in (await a.get(v2(base) + '/read-state')).json()['unread_channel_ids']
            assert (await b.get(v2(base) + '/read-state')).json() == before_b
            await post(host, base + '/game/finish', {'result_label':'Done','result_reason':'No postgame badges'})
            assert (await a.get(v2(base) + '/read-state')).json() == {'unread_channel_ids':[]}
    asyncio.run(run())


def test_snapshot_and_read_state_are_authorized_on_every_request():
    async def run():
        async with match(start=False) as (clients, ids, base, room_id):
            host, a, *_, outsider = clients
            for path in ('snapshot', 'read-state'):
                assert (await outsider.get(v2(base) + '/' + path)).status_code == 403
                assert (await a.get(f'/api/v2/rooms/{uuid4()}/channels/' + path)).status_code == 404
                assert (await a.get(v2(base) + '/' + path)).status_code == 200
            await post(host, base + f'/players/{ids[1]}/kick', command(reason='Revoke snapshots'))
            for path in ('snapshot', 'read-state'):
                assert (await a.get(v2(base) + '/' + path)).status_code == 403
            outsider.cookies.clear()
            for path in ('snapshot', 'read-state'):
                assert (await outsider.get(v2(base) + '/' + path)).status_code == 401
    asyncio.run(run())


def test_snapshot_keeps_one_mvcc_view_during_concurrent_send_and_phase_change(monkeypatch):
    async def run():
        async with match() as (clients, ids, base, room_id):
            host, a, *_ = clients
            common = find(await catalog(a, base), 'common')
            original = channels.load_channel_metadata
            raced = False
            async def during_snapshot(db, room, actor_id, **kwargs):
                nonlocal raced
                if not raced:
                    raced = True
                    assert await db.scalar(text('SHOW transaction_isolation')) == 'repeatable read'
                    await addressed(host, base, common, command(text='Committed halfway through snapshot'))
                    await post(host, base + '/game/advance', {'expected_phase_type':'day','expected_round_number':0})
                return await original(db, room, actor_id, **kwargs)
            monkeypatch.setattr(channels, 'load_channel_metadata', during_snapshot)
            first = (await a.get(v2(base) + '/snapshot')).json()
            old = find(first['channels'], 'common')
            assert first['context']['can_send_common'] and old['capabilities']['send']
            assert not old['unread'] and old['last_activity_id'] is None
            second = (await a.get(v2(base) + '/snapshot')).json()
            new = find(second['channels'], 'common')
            assert not second['context']['can_send_common'] and not new['capabilities']['send']
            assert new['unread'] and new['last_activity_id'] is not None
    asyncio.run(run())


def test_snapshot_metadata_roundtrips_are_reduced_without_changing_catalog():
    async def run():
        async with match() as (clients,ids,base,room_id):
            host,player,*_=clients
            common=find(await catalog(host,base),'common')
            await addressed(host,base,common,command(text='Metadata budget source'))
            for actor in (player,host):
                with sql_calls() as legacy:
                    expected=await actor.get(v2(base))
                with sql_calls() as combined:
                    response=await actor.get(v2(base)+'/snapshot')
                assert expected.status_code==response.status_code==200
                assert response.json()['channels']==expected.json()['channels']
                assert len(combined)<=len(legacy)-2,(len(combined),len(legacy))
                if actor is player:assert len(combined)<=5
                assert_no_ordinals(response.json())
    asyncio.run(run())
