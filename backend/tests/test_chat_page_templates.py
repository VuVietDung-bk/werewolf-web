"""Hot SQL templates cannot retain room, actor, pagination or permission values."""
import asyncio

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.auth import POSTGAME_POLICY_VERSION, now_utc
from app.chat import read_chat_page
from app.db.events import append_event
from app.db.models import ChatMessage, Room, RoomMember, User
from test_event_envelope import fixture


async def sources(f):
    ids = {}
    async with f.factory() as db:
        for ri, rid in enumerate(f.rooms):
            for channel in ('common', 'team'):
                for index in range(5):
                    recipients = [str(f.players[ri][index % 2])] if channel == 'team' else []
                    event = await append_event(db, rid, f.owners[ri], 'chat.sent',
                        'room' if channel == 'common' else 'host',
                        {'channel': channel, 'team_label': 'Shared team' if channel == 'team' else None,
                         'recipient_ids': recipients})
                    row = ChatMessage(room_id=rid, event_id=event.id, sequence=event.sequence,
                        updated_sequence=event.sequence, channel=channel,
                        team_label='Shared team' if channel == 'team' else None,
                        recipient_ids=recipients, sender_user_id=f.owners[ri],
                        text=f'{ri}:{channel}:{index}', created_at=event.created_at)
                    db.add(row)
                    await db.flush()
                    ids[ri, channel, index] = row.id
        await db.commit()
    return ids


async def read(f, ri, actor, channel, **options):
    async with f.factory() as db:
        user = await db.get(User, f.players[ri][actor])
        args = {'before_sequence': None, 'after_sequence': None,
            'after_updated_sequence': None, 'limit': 30,
            'team_label': 'Shared team' if channel == 'team' else None,
            'participant_user_id': None, 'include_private': True, 'include_requests': True,
            **options}
        return await read_chat_page(db, user, f.rooms[ri], channel, **args)


def test_same_template_interleaves_rooms_actors_and_recipient_filters_without_leaks():
    async def run():
        async with fixture() as f:
            await sources(f)
            for _ in range(3):
                for ri, actor in ((0, 0), (1, 1), (0, 1), (1, 0)):
                    common = await read(f, ri, actor, 'common', limit=2)
                    assert [m.text for m in common.messages] == [f'{ri}:common:3', f'{ri}:common:4']
                    team = await read(f, ri, actor, 'team')
                    assert [m.text for m in team.messages] == [f'{ri}:team:{i}' for i in range(5) if i % 2 == actor]
    asyncio.run(run())


def test_cached_template_uses_current_limits_boundaries_and_anchor_ids():
    async def run():
        async with fixture() as f:
            ids = await sources(f)
            for ri in (0, 1, 0):
                initial = await read(f, ri, 0, 'common', limit=1)
                assert [m.text for m in initial.messages] == [f'{ri}:common:4']
                after = await read(f, ri, 0, 'common', after_sequence=2, limit=2)
                assert [m.text for m in after.messages] == [f'{ri}:common:2', f'{ri}:common:3']
                assert after.next_after_sequence == 4
                before = await read(f, ri, 0, 'common', before_sequence=4, limit=2)
                assert [m.text for m in before.messages] == [f'{ri}:common:1', f'{ri}:common:2']
                anchor = await read(f, ri, 0, 'common', anchor_item=('chat', ids[ri, 'common', 1]), limit=2)
                assert [m.text for m in anchor.messages] == [f'{ri}:common:1', f'{ri}:common:2']
                assert anchor.next_before_sequence == 2 and anchor.next_after_sequence == 3
                with pytest.raises(HTTPException) as error:
                    await read(f, ri, 0, 'common', anchor_item=('chat', ids[1-ri, 'common', 1]))
                assert error.value.status_code == 404
    asyncio.run(run())


def test_hot_page_template_observes_fresh_membership_and_committed_source_changes():
    async def run():
        async with fixture() as f:
            await sources(f)
            assert len((await read(f, 0, 0, 'common')).messages) == 5
            async with f.factory() as db:
                member = await db.get(RoomMember, (f.rooms[0], f.players[0][0]))
                member.left_at = now_utc()
                await db.commit()
            with pytest.raises(HTTPException) as error:
                await read(f, 0, 0, 'common')
            assert error.value.status_code == 403
            async with f.factory() as db:
                member = await db.get(RoomMember, (f.rooms[0], f.players[0][0]))
                member.left_at = None
                member.consent_version = 'revoked'
                await db.commit()
            with pytest.raises(HTTPException) as error:
                await read(f, 0, 0, 'common')
            assert error.value.status_code == 403
            async with f.factory() as db:
                member = await db.get(RoomMember, (f.rooms[0], f.players[0][0]))
                member.consent_version = POSTGAME_POLICY_VERSION
                source = await db.scalar(select(ChatMessage).where(ChatMessage.room_id == f.rooms[0], ChatMessage.channel == 'common')
                    .order_by(ChatMessage.sequence.desc()).limit(1))
                source.text = 'Fresh committed content'
                await db.commit()
            assert (await read(f, 0, 0, 'common', limit=1)).messages[0].text == 'Fresh committed content'
    asyncio.run(run())
