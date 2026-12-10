"""One read of registry, latest incoming source and delivery-proven unread.

Reuse the existing read expressions verbatim. Results belong to one authorized
request; no permission, actor value, read checkpoint or ORM object is cached.
"""
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import String, bindparam, case, func, literal, select, union
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat_activity import _ACTIVITY_QUERIES, _activity_query
from app.chat_reads import _UNREAD_QUERY
from app.db.models import ChatMessage, Room, RoomChannel


@dataclass(frozen=True)
class ChannelMetadata:
    room_id: UUID
    actor_id: UUID
    channels: tuple[RoomChannel, ...]
    unread: frozenset[UUID]
    activity: dict[UUID, str]
    team_labels: frozenset[str] | None = None


def _metadata_query(expanded: bool, include_unread: bool):
    # Each set is already room/actor scoped. Calculate it once per statement:
    # sparse statistics can otherwise multiply correlated seeks before the
    # channel-ID join filter. This stores no authority/results across requests.
    activity = _ACTIVITY_QUERIES[expanded].add_columns(
        RoomChannel.id.label('channel_id')).cte('metadata_activity').prefix_with(
            'MATERIALIZED', dialect='postgresql')
    unread = (_UNREAD_QUERY.cte('metadata_unread').prefix_with('MATERIALIZED', dialect='postgresql')
              if include_unread else None)
    query = select(RoomChannel, activity.c.source_key,
        (unread.c.id.is_not(None) if unread is not None else literal(False)).label('unread'))\
        .outerjoin(activity, activity.c.channel_id == RoomChannel.id)
    if unread is not None:
        query = query.outerjoin(unread, unread.c.id == RoomChannel.id)
    # Use the same typed room parameter as activity, including registry rows
    # that have no readable incoming activity to join.
    query = query.where(RoomChannel.room_id == bindparam('activity_room',type_=RoomChannel.room_id.type))
    return query.order_by(RoomChannel.kind, RoomChannel.channel_key)


_METADATA_QUERIES = {(expanded, unread): _metadata_query(expanded, unread)
    for expanded, unread in ((False, True), (True, True), (True, False))}


def _history_metadata_query(expanded, include_unread):
    rid = bindparam('activity_room', type_=PG_UUID(as_uuid=True))
    recipients = bindparam('activity_recipients', type_=JSONB)
    history = select(ChatMessage.team_label.label('team_label')).where(
        ChatMessage.room_id == rid, ChatMessage.channel == 'team',
        ChatMessage.team_label.is_not(None), ChatMessage.team_label != '')
    if not expanded:
        history = history.where(ChatMessage.recipient_ids.contains(recipients))
    history = history.distinct().cte('snapshot_team_history').prefix_with('MATERIALIZED', dialect='postgresql')
    teams = union(select(history.c.team_label), select(func.unnest(
        bindparam('snapshot_base_teams', type_=ARRAY(String))).label('team_label'))).cte('snapshot_team_scope').prefix_with('MATERIALIZED', dialect='postgresql')
    summary = select(func.coalesce(func.array_agg(teams.c.team_label),
        literal([], type_=ARRAY(String))).label('team_labels')).cte('snapshot_team_summary')
    activity = _activity_query(expanded, select(teams.c.team_label)).add_columns(
        RoomChannel.id.label('channel_id')).cte('metadata_activity').prefix_with('MATERIALIZED', dialect='postgresql')
    unread = _UNREAD_QUERY.cte('metadata_unread').prefix_with('MATERIALIZED', dialect='postgresql') if include_unread else None
    # Preserve context even with a missing/empty registry. Return the potentially
    # long history-label array exactly once, never once per registered channel.
    labels = case((func.row_number().over(order_by=(RoomChannel.kind, RoomChannel.channel_key)) == 1,
        summary.c.team_labels), else_=None).label('team_labels')
    query = select(RoomChannel, activity.c.source_key,
        (unread.c.id.is_not(None) if unread is not None else literal(False)).label('unread'), labels).select_from(
            summary.outerjoin(RoomChannel, RoomChannel.room_id == rid)).outerjoin(activity, activity.c.channel_id == RoomChannel.id)
    if unread is not None:
        query = query.outerjoin(unread, unread.c.id == RoomChannel.id)
    return query.order_by(RoomChannel.kind, RoomChannel.channel_key)


_HISTORY_METADATA_QUERIES = {(expanded, unread): _history_metadata_query(expanded, unread)
    for expanded, unread in ((False, True), (True, True), (True, False))}


async def load_channel_metadata(db: AsyncSession, room: Room, actor_id: UUID,
                                *, team_labels: set[str], include_team_history: bool = False) -> ChannelMetadata:
    expanded = room.owner_user_id == actor_id or room.status == 'finished'
    include_unread = room.status != 'finished'
    parameters = {
        'activity_room': room.id, 'activity_user': actor_id,
        'activity_recipients': [str(actor_id)], 'activity_teams': sorted(label for label in team_labels if label),
        'snapshot_base_teams': sorted(label for label in team_labels if label),
        'unread_room': room.id, 'unread_user': actor_id, 'unread_recipients': [str(actor_id)],
    }
    query = (_HISTORY_METADATA_QUERIES if include_team_history else _METADATA_QUERIES)[expanded, include_unread]
    rows = (await db.execute(query, parameters)).all()
    complete_teams = None
    if include_team_history:
        # The aggregate boundary survives even when the registry has no rows.
        # Its array is returned once by the SQL window, not repeated per channel.
        assert rows and rows[0][3] is not None
        complete_teams = frozenset(rows[0][3])
        rows = [(row[0], row[1], row[2]) for row in rows if row[0] is not None]
    return ChannelMetadata(room.id, actor_id, tuple(row[0] for row in rows),
        frozenset(channel.id for channel, _source, unread in rows if unread),
        {channel.id: source for channel, source, _unread in rows if source is not None}, complete_teams)
