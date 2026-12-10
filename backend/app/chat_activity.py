"""Latest readable incoming chat/private source per registered channel.

Each branch seeks a single creation using the existing room/channel sequence
indexes. No delivery position or current team is used to infer old audiences.
"""
from uuid import UUID

from sqlalchemy import String, bindparam, case, cast, literal, select, true, union_all
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ChatMessage, ContentRevision, PrivateMessage, Room, RoomChannel


def _activity_query(expanded: bool, team_labels=None):
    ch = RoomChannel
    room_id = bindparam('activity_room', type_=PG_UUID(as_uuid=True))
    user_id = bindparam('activity_user', type_=PG_UUID(as_uuid=True))
    recipients = bindparam('activity_recipients', type_=JSONB)
    team_labels = bindparam('activity_teams', expanding=True, type_=String) if team_labels is None else team_labels
    participant = cast(case((ch.kind == 'moderator_dm', ch.channel_key), else_=None), PG_UUID(as_uuid=True))

    def chat_branch(kind, channel, selector):
        query = select(ChatMessage.id.label('id'), ChatMessage.sequence.label('sequence'),
            literal('chat').label('source_kind')).outerjoin(ContentRevision,
                ContentRevision.source_event_id == ChatMessage.event_id).where(
                    ch.kind == kind, ChatMessage.room_id == room_id, ChatMessage.channel == channel,
                    ChatMessage.sender_user_id != user_id, ContentRevision.deleted_at.is_(None), selector)
        if kind == 'team' and not expanded:
            query = query.where(ChatMessage.recipient_ids.contains(recipients))
        return query.order_by(ChatMessage.sequence.desc()).limit(1).correlate(ch)

    branches = [chat_branch('common', 'common', true()),
        chat_branch('team', 'team', ChatMessage.team_label == ch.channel_key),
        chat_branch('moderator_dm', 'host', ChatMessage.participant_user_id == participant),
        select(PrivateMessage.id.label('id'), PrivateMessage.sequence.label('sequence'),
            literal('private_message').label('source_kind')).outerjoin(ContentRevision,
                ContentRevision.source_event_id == PrivateMessage.event_id).where(
                    ch.kind == 'moderator_dm', PrivateMessage.room_id == room_id,
                    PrivateMessage.user_id == participant, PrivateMessage.sender_user_id != user_id,
                    ContentRevision.deleted_at.is_(None))
            .order_by(PrivateMessage.sequence.desc()).limit(1).correlate(ch)]
    candidates = union_all(*branches).subquery('activity_candidates')
    latest = select(candidates).order_by(candidates.c.sequence.desc()).limit(1).lateral('channel_activity')
    query = select(case((ch.kind == 'moderator_dm', 'host'), else_=ch.kind).label('channel'),
        case((ch.kind == 'team', ch.channel_key), else_=None).label('team_label'),
        participant.label('participant'), latest.c.sequence,
        (latest.c.source_kind + literal(':') + cast(latest.c.id, String)).label('source_key')
    ).select_from(ch).join(latest, true()).where(ch.room_id == room_id,
        ch.kind.in_(['common', 'team', 'moderator_dm']),
        (ch.kind != 'team') | ch.channel_key.in_(team_labels))
    if not expanded:
        query = query.where((ch.kind != 'moderator_dm') | (ch.channel_key == cast(user_id, String)))
    return query

# Two SQL shapes, no cached permission decisions or bound identity values.
_ACTIVITY_QUERIES = {expanded: _activity_query(expanded) for expanded in (False, True)}


async def channel_activity(db: AsyncSession, room: Room, user_id: UUID, *, team_labels: set[str]):
    expanded = room.owner_user_id == user_id or room.status == 'finished'
    return (await db.execute(_ACTIVITY_QUERIES[expanded], {'activity_room': room.id,
        'activity_user': user_id, 'activity_recipients': [str(user_id)],
        'activity_teams': sorted(label for label in team_labels if label)})).all()
