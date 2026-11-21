"""A text projection of public announcements; immutable source events remain the audit record."""
from uuid import UUID

from app.db.models import NoticeMessage, Room

NOTICE_KINDS = frozenset({'player.death_announced', 'player.revival_announced',
    'event.public_correction', 'event.custom_announcement', 'vote.result_announced'})


def notice_text(kind, payload, edited_text=None, *, edited=False):
    """Render legacy structured posts without exposing private event fields."""
    if kind in {'player.death_announced', 'player.revival_announced'}:
        result = f"{payload['display_name']} {'đã chết' if kind == 'player.death_announced' else 'đã hồi sinh'}."
        if payload.get('revealed_role_name'):
            result += f" Role: {payload['revealed_role_name']}."
        cause = edited_text if edited else payload.get('public_cause')
        return result + (f"\n{cause}" if cause else '')
    text = edited_text if edited else payload.get('text', '')
    # Preserve already-public metadata on structured legacy messages.
    for key, label in (('related_player', 'Liên quan'), ('source_player', 'Người thực hiện')):
        if payload.get(key):
            text += f"\n{label}: {payload[key]['display_name']}"
    return text


async def project_notice(db, event):
    if event.visibility != 'room':
        return
    if event.kind in NOTICE_KINDS:
        text = notice_text(event.kind, event.payload)
        actor_id = event.actor_user_id or (await db.get(Room,event.room_id)).owner_user_id
        db.add(NoticeMessage(id=event.id, event_id=event.id, room_id=event.room_id,
            sequence=event.sequence, updated_sequence=event.sequence,
            sender_user_id=actor_id, text=text, current_text=text, created_at=event.created_at))
    elif event.kind in {'content.notice_edited', 'content.notice_deleted'}:
        source = await db.get(NoticeMessage, UUID(event.payload['source_event_id']))
        if source is not None:
            source.updated_sequence = event.sequence
            if event.kind == 'content.notice_edited':
                if event.payload.get('full_notice'):
                    source.current_text = event.payload['text']
                else:
                    from app.db.models import GameEvent
                    original = await db.get(GameEvent, source.event_id)
                    source.current_text = notice_text(original.kind, original.payload, event.payload.get('text'), edited=True)
    await db.flush()
