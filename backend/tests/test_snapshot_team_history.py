"""Folding team history into metadata preserves full context and readonly history."""
import asyncio
from uuid import UUID

from sqlalchemy import delete, func, select

from app import auth, channels
from app.chat import read_chat_context
from app.chat_access import load_authenticated_chat_access
from app.channel_metadata import load_channel_metadata
from app.db.events import append_event
from app.db.models import ChatMessage, ContentRevision, GameEvent, Outbox, Room, RoomChannel
from app.db.session import session_factory
from test_chat_access import sql_calls
from test_chat_timeline import match
from test_channels import v2


async def history(rid, host_id, recipient):
    async with session_factory()() as db:
        for label, removed in (('Đội trước đây 🌙', False), ('Đội đã xóa', True)):
            event = await append_event(db, rid, UUID(host_id), 'chat.sent', 'host',
                {'channel': 'team', 'team_label': label, 'recipient_ids': [recipient]})
            db.add(ChatMessage(room_id=rid, event_id=event.id, sequence=event.sequence,
                updated_sequence=event.sequence, channel='team', team_label=label,
                recipient_ids=[recipient], sender_user_id=UUID(host_id), text='Historical source', created_at=event.created_at))
            if removed:
                db.add(ContentRevision(room_id=rid, source_event_id=event.id, deleted_at=auth.now_utc()))
        await db.commit()


async def explicit_legacy_snapshot(rid, token):
    async with session_factory()() as db:
        await db.connection(execution_options={'isolation_level': 'REPEATABLE READ'})
        with sql_calls() as calls:
            scope = await load_authenticated_chat_access(db, rid, token)
            access = scope.access
            context = await read_chat_context(rid, scope.user, db, access=access, include_activity=False)
            metadata = await load_channel_metadata(db, access.room, scope.user.id, team_labels=set(context.team_labels))
            refs = await channels.visible_channels(db, rid, scope.user, access=access, context=context, metadata=metadata)
            value = channels.ChannelSnapshot(channels=refs, context=context.model_copy(update={'activity': []})).model_dump(mode='json')
        return value, len(calls)


def test_snapshot_saves_one_query_and_preserves_old_deleted_team_audiences():
    async def run():
        async with match() as (clients, ids, base, rid):
            host, a, b, *_ = clients
            await history(rid, ids[0], ids[1])
            for actor in (host, a, b):
                expected, old_queries = await explicit_legacy_snapshot(rid, actor.cookies[auth.COOKIE_NAME])
                with sql_calls() as calls:
                    response = await actor.get(v2(base) + '/snapshot')
                assert response.status_code == 200
                assert response.json() == expected
                assert len(calls) == old_queries - 1
                labels = response.json()['context']['team_labels']
                if actor is b:
                    assert 'Đội trước đây 🌙' not in labels and 'Đội đã xóa' not in labels
                else:
                    assert 'Đội trước đây 🌙' in labels and 'Đội đã xóa' in labels
                    deleted = next(c for c in response.json()['channels'] if c['name'] == 'Đội đã xóa')
                    assert deleted['last_activity_id'] is None and not deleted['unread']
    asyncio.run(run())


def test_missing_registry_keeps_complete_team_context_without_get_writes():
    async def run():
        async with match() as (clients, ids, base, rid):
            host, a, *_ = clients
            await history(rid, ids[0], ids[1])
            async with session_factory()() as db:
                await db.execute(delete(RoomChannel).where(RoomChannel.room_id == rid))
                await db.commit()
                before = ((await db.get(Room, rid)).version,
                    await db.scalar(select(func.count()).select_from(GameEvent).where(GameEvent.room_id == rid)),
                    await db.scalar(select(func.count()).select_from(Outbox).join(GameEvent).where(GameEvent.room_id == rid)))
            for actor in (host, a):
                expected, _ = await explicit_legacy_snapshot(rid, actor.cookies[auth.COOKIE_NAME])
                response = await actor.get(v2(base) + '/snapshot')
                assert response.status_code == 200 and response.json() == expected
                assert response.json()['channels'] == []
                assert 'Đội trước đây 🌙' in response.json()['context']['team_labels']
                assert 'Đội đã xóa' in response.json()['context']['team_labels']
            async with session_factory()() as db:
                assert await db.scalar(select(func.count()).select_from(RoomChannel).where(RoomChannel.room_id == rid)) == 0
                after = ((await db.get(Room, rid)).version,
                    await db.scalar(select(func.count()).select_from(GameEvent).where(GameEvent.room_id == rid)),
                    await db.scalar(select(func.count()).select_from(Outbox).join(GameEvent).where(GameEvent.room_id == rid)))
                assert after == before
    asyncio.run(run())
