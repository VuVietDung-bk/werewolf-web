"""Private, monotonic read checkpoints for delivered chat creations only."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import String, and_, bindparam, case, cast, func, literal, or_, select
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID, insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.ack_membership import require_ack_membership
from app.chat_access import AuthenticatedChatAccess, authenticated_channel_access, load_chat_access
from app.db.models import (ChannelRead, ChatMessage, ContentRevision, GameEvent, NoticeMessage, PrivateMessage, RoleRequest, Room,
                           RoomChannel, RoomDelivery, VoteActivity)
from app.db.session import request_db
from app.read_ack_scope import ReadAckScope, authenticated_ack_scope_for

router = APIRouter(prefix='/api/v2/rooms/{room_id}/channels', tags=['chat reads'])


def _unread_query(room_id=None, user_id=None, recipients=None, outer=()):
    room_id = bindparam('unread_room', type_=PG_UUID(as_uuid=True)) if room_id is None else room_id
    user_id = bindparam('unread_user', type_=PG_UUID(as_uuid=True)) if user_id is None else user_id
    recipients = bindparam('unread_recipients', type_=JSONB) if recipients is None else recipients
    # Registry keys of other kinds can be arbitrary labels. Guard the UUID cast
    # on the key, leaving source UUID columns usable by their participant index.
    participant = cast(case((RoomChannel.kind == 'moderator_dm', RoomChannel.channel_key),
                            else_=None), PG_UUID(as_uuid=True))
    # Compute the exact acknowledged source boundary once per actor/channel.
    # Materialization is statement-local; source delivery proof below is kept.
    checkpoints = (select(ChannelRead.channel_id.label('channel_id'),
            ChannelRead.position.label('position'), GameEvent.sequence.label('sequence'))
        .select_from(ChannelRead).outerjoin(RoomDelivery,
            and_(RoomDelivery.room_id == ChannelRead.room_id,
                 RoomDelivery.user_id == ChannelRead.user_id,
                 RoomDelivery.position == ChannelRead.position))
        .outerjoin(GameEvent, and_(GameEvent.id == RoomDelivery.source_event_id,
                                  GameEvent.room_id == ChannelRead.room_id))
        .where(ChannelRead.room_id == room_id, ChannelRead.user_id == user_id)
        .cte('unread_checkpoints').prefix_with('MATERIALIZED', dialect='postgresql'))
    boundary = func.coalesce(checkpoints.c.sequence, 0)
    def unread_source(model, channel_filter):
        # A scalar lookup by the full unique source/actor key prevents a bad
        # nested-loop plan from rescanning an entire room once per delivery.
        delivered_position = select(RoomDelivery.position).where(
            RoomDelivery.room_id == room_id, RoomDelivery.user_id == user_id,
            RoomDelivery.source_event_id == model.event_id).correlate(model, *outer).scalar_subquery()
        return select(literal(1)).select_from(model).outerjoin(ContentRevision,
                ContentRevision.source_event_id == model.event_id).where(
                    model.room_id == room_id, model.sequence > boundary,
                    or_(model.sender_user_id != user_id, model.sender_user_id.is_(None)),
                    ContentRevision.deleted_at.is_(None), channel_filter,
                    delivered_position > func.coalesce(checkpoints.c.position, 0))\
            .correlate(RoomChannel, checkpoints, Room, *outer).exists()
    # Guard each seek by the outer kind. A single OR inside EXISTS lets
    # PostgreSQL bitmap-scan common/team/DM ranges before rejecting wrong kinds.
    chat_unread = or_(
        and_(RoomChannel.kind == 'common',
            unread_source(ChatMessage, ChatMessage.channel == 'common')),
        # A host bypass inside the source predicate prevents recipient index
        # pruning for players. Keep the two cases outside their source seeks.
        and_(RoomChannel.kind == 'team', or_(
            and_(Room.owner_user_id == user_id, unread_source(ChatMessage,
                and_(ChatMessage.channel == 'team', ChatMessage.team_label == RoomChannel.channel_key))),
            and_(Room.owner_user_id != user_id, unread_source(ChatMessage,
                and_(ChatMessage.channel == 'team', ChatMessage.team_label == RoomChannel.channel_key,
                    ChatMessage.recipient_ids.contains(recipients)))))),
        and_(RoomChannel.kind == 'moderator_dm', unread_source(ChatMessage,
            and_(ChatMessage.channel == 'host',
                ChatMessage.participant_user_id == participant))))
    private_match = and_(RoomChannel.kind == 'moderator_dm', PrivateMessage.user_id == participant)
    request_position = select(RoomDelivery.position).where(RoomDelivery.room_id == room_id,
        RoomDelivery.user_id == user_id,RoomDelivery.source_event_id == GameEvent.id).correlate(GameEvent, *outer).scalar_subquery()
    request_unread = select(literal(1)).select_from(RoleRequest).join(GameEvent,
        (GameEvent.room_id == RoleRequest.room_id) & (GameEvent.sequence == RoleRequest.updated_sequence)).where(
            RoleRequest.room_id == room_id,RoleRequest.updated_sequence > boundary,RoomChannel.kind == 'moderator_dm',
            cast(RoleRequest.user_id,String) == RoomChannel.channel_key,GameEvent.actor_user_id != user_id,
            request_position > func.coalesce(checkpoints.c.position,0)).correlate(RoomChannel, checkpoints, *outer).exists()
    query = select(RoomChannel.id).join(Room, Room.id == RoomChannel.room_id).outerjoin(checkpoints,
        checkpoints.c.channel_id == RoomChannel.id).where(RoomChannel.room_id == room_id,
        or_(RoomChannel.kind != 'moderator_dm', RoomChannel.channel_key == cast(user_id, String), Room.owner_user_id == user_id),
        or_(chat_unread, unread_source(PrivateMessage, private_match),unread_source(NoticeMessage, RoomChannel.kind == 'announcement'),unread_source(VoteActivity, RoomChannel.kind == 'vote'),request_unread))
    return query.correlate(*outer) if outer else query

# Cache only the immutable SQL expression, never actor/room values or results.
# Keeping one expression also memoizes its SQLAlchemy structural cache key.
_UNREAD_QUERY = _unread_query()


async def unread_channels(db: AsyncSession, room_id: UUID, user_id: UUID) -> set[UUID]:
    return set((await db.scalars(_UNREAD_QUERY, {'unread_room': room_id,
        'unread_user': user_id, 'unread_recipients': [str(user_id)]})).all())


class ChannelReadState(BaseModel):
    unread_channel_ids: list[UUID]


class ReadInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    visible_item_id: str = Field(max_length=64, pattern=r'^(chat|private_message|role_request|announcement|vote_activity):[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
    read_receipt: UUID | None = None


async def advance_read(db, room_id, user_id, channel_id, position):
    statement = insert(ChannelRead).values(room_id=room_id, user_id=user_id, channel_id=channel_id, position=position)
    await db.execute(statement.on_conflict_do_update(
        index_elements=[ChannelRead.room_id, ChannelRead.user_id, ChannelRead.channel_id],
        set_={'position': func.greatest(ChannelRead.position, statement.excluded.position), 'updated_at': func.now()},
        where=ChannelRead.position < statement.excluded.position))


_ACK_ROOM = bindparam('ack_room', type_=PG_UUID(as_uuid=True))
_ACK_ACTOR = bindparam('ack_actor', type_=PG_UUID(as_uuid=True))
_ACK_SOURCE = bindparam('ack_source', type_=PG_UUID(as_uuid=True))
_ACK_SOURCE_QUERIES = {
    kind: select(model, ContentRevision.deleted_at, RoomDelivery.position).select_from(model)
        .outerjoin(ContentRevision, ContentRevision.source_event_id == model.event_id)
        .outerjoin(RoomDelivery, and_(RoomDelivery.room_id == _ACK_ROOM,
            RoomDelivery.user_id == _ACK_ACTOR, RoomDelivery.source_event_id == model.event_id))
        .where(model.room_id == _ACK_ROOM, model.id == _ACK_SOURCE)
    for kind, model in {'chat': ChatMessage, 'private_message': PrivateMessage,
        'role_request': RoleRequest, 'announcement': NoticeMessage, 'vote_activity': VoteActivity}.items()
}


authenticated_ack_scope = authenticated_ack_scope_for(ReadInput)

@router.post('/{channel_id}/read', status_code=204, responses={200: {'model': ChannelReadState,
    'description': 'Optional atomic read-state reply after a delivered checkpoint is acknowledged.'}})
async def acknowledge_read(room_id: UUID, channel_id: UUID, body: ReadInput,
                           scope: AuthenticatedChatAccess = Depends(authenticated_ack_scope), db: AsyncSession = request_db,
                           request: Request = None, include_read_state: bool = False):
    from app.channels import resolve_channel
    user, access = scope.user, scope.access
    ref = await resolve_channel(db, room_id, channel_id, user, access=access)
    if ref.kind not in {'common', 'team', 'moderator_dm', 'announcement', 'vote'}:
        raise HTTPException(status_code=409, detail='Kênh này dùng công cụ riêng')
    kind, source_id = body.visible_item_id.split(':')
    # Both joins have a unique key: one revision per source event and one
    # delivery per room/actor/source. Values and results are request-local;
    # missing delivery must remain NULL, never a room/actor stream head.
    if (isinstance(scope, ReadAckScope) and scope.source_kind == kind and scope.source_id == UUID(source_id)):
        row = scope.source_row
    else:
        # Preserve direct service callers and conservative auth-only fallback.
        row = (await db.execute(_ACK_SOURCE_QUERIES[kind], {'ack_room': room_id,
            'ack_actor': user.id, 'ack_source': UUID(source_id)})).one_or_none()
    source, deleted_at, position = row if row is not None else (None, None, None)
    room = access.room
    host, finished = access.is_host, room.status == 'finished'
    valid = source is not None and source.room_id == room_id
    if valid and kind == 'chat':
        valid = (source.channel == ('host' if ref.kind == 'moderator_dm' else ref.kind)
                 and source.team_label == ref.team_label and source.participant_user_id == ref.participant_user_id)
        if valid and ref.kind == 'team' and not (host or finished):
            valid = str(user.id) in source.recipient_ids
    elif valid and kind == 'vote_activity':
        valid = ref.kind == 'vote'
    elif valid and kind == 'announcement':
        valid = ref.kind == 'announcement'
    elif valid:
        valid = ref.kind == 'moderator_dm' and source.user_id == ref.participant_user_id
    if not valid:
        raise HTTPException(status_code=404, detail='Không tìm thấy tin được phép xem trong kênh')
    # Expanded postgame snapshots are history, not new delivery notifications.
    if finished:
        return Response(status_code=204)
    if deleted_at is not None:
        raise HTTPException(status_code=409, detail='Tin này đã bị xóa; hãy đồng bộ lại kênh')
    if kind == 'role_request':
        if body.read_receipt is None:
            raise HTTPException(status_code=409,detail='Hãy đồng bộ lại trạng thái yêu cầu trước khi xác nhận đã đọc')
        position=await db.scalar(select(RoomDelivery.position).join(GameEvent,GameEvent.id == RoomDelivery.source_event_id).where(
            RoomDelivery.id == body.read_receipt,RoomDelivery.room_id == room_id,RoomDelivery.user_id == user.id,
            GameEvent.room_id == room_id,or_(GameEvent.id == source.event_id,and_(
                GameEvent.kind.in_(['role.request_reviewed','role.request_withdrawn']),
                GameEvent.payload['request']['request_id'].astext == str(source.id)))))
        if position is None:raise HTTPException(status_code=404,detail='Không tìm thấy xác nhận của yêu cầu này')
    else:
        if body.read_receipt is not None:raise HTTPException(status_code=422,detail='Tin chat không dùng xác nhận phiên bản yêu cầu')
    if position is None:
        # Public history from before joining may be readable without being delivered.
        return Response(status_code=204)
    await advance_read(db, room_id, user.id, channel_id, position)
    # Recheck after a possible wait on another tab's upsert; no room-wide write lock.
    unread = None
    if include_read_state:
        # Import at call time: the badge query also imports _unread_query above.
        # This separate statement runs AFTER the upsert wait and rechecks the
        # session clock/revocation, same actor and current membership together.
        from app.auth import COOKIE_NAME
        from app.chat_badges import load_authenticated_read_state
        unread = await load_authenticated_read_state(db, room_id,
            request.cookies.get(COOKIE_NAME) if request else None, expected_actor=user.id)
    elif isinstance(scope, ReadAckScope):
        await require_ack_membership(db, room_id, user.id)
    else:
        await load_chat_access(db, room_id, user.id, fresh=True)
    await db.commit()
    if unread is not None:
        return JSONResponse(ChannelReadState(unread_channel_ids=sorted(unread, key=str)).model_dump(mode='json'))
    return Response(status_code=204)
