"""Channel discovery and addressed sends. UUID knowledge never grants access."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import current_user, require_room_access
from app.chat import (ChatContext, ChatParticipant, ChatSendInput, common_writable, host_writable,
                      player_common_writable, policy_for, read_chat_context, send_chat_locked,
                      team_has_members, team_writable)
from app.chat_access import (AuthenticatedChatAccess, ChatAccess, authenticated_room_access,
                             load_chat_access)
from app.db.models import ChatMessage, GameEvent, PlayerState, Room, RoomChannel, RoomMember, User
from app.db.session import request_db
from app.role_requests import block_reason
from app.chat_reads import unread_channels
from app.chat_badges import authenticated_read_state
from app.chat_reads import ChannelReadState
from app.channel_metadata import ChannelMetadata, load_channel_metadata

router = APIRouter(prefix="/api/v2/rooms/{room_id}/channels", tags=["channels"])
Kind = Literal["common", "team", "moderator_dm", "announcement", "vote"]


class Capabilities(BaseModel):
    read: bool = True
    send: bool
    react: bool = False
    submit_request: bool = False


class ChannelRef(BaseModel):
    id: UUID
    kind: Kind
    name: str
    capabilities: Capabilities
    readonly_reason: str | None
    team_label: str | None = None
    participant_user_id: UUID | None = None
    departed: bool = False
    last_activity_id: str | None = None
    unread: bool = False


class ChannelCatalog(BaseModel):
    channels: list[ChannelRef]


class ChannelSnapshot(ChannelCatalog):
    context: ChatContext


class AddressedMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_request_id: UUID
    text: str = Field(min_length=1, max_length=2000)
    publish_timing: Literal["immediate", "next_phase"] = "immediate"

    @model_validator(mode="after")
    def normalize(self):
        self.text = self.text.strip()
        if not self.text:
            raise ValueError("Cần nội dung tin nhắn")
        return self


class MessageAck(BaseModel):
    source_kind: Literal["chat", "announcement", "scheduled_announcement"] = "chat"
    id: UUID
    repeated: bool


async def visible_channels(db: AsyncSession, room_id: UUID, user: User, *, include_activity: bool = True,
                           access: ChatAccess | None = None, context: ChatContext | None = None,
                           metadata: ChannelMetadata | None = None) -> list[ChannelRef]:
    # Reuse the same policy helpers as the legacy send service. A catalog read has no writes/events.
    access = access or await load_chat_access(db, room_id, user.id)
    context = context or await read_chat_context(room_id, user, db, include_activity=include_activity, access=access)
    room, host = access.room, access.is_host
    finished = room.status == "finished"
    if metadata is not None and (metadata.room_id != room_id or metadata.actor_id != user.id):
        raise ValueError('Channel metadata belongs to another request scope')
    unread = (metadata.unread if metadata is not None else
        set() if finished or not include_activity else await unread_channels(db, room_id, user.id))
    role_state = access.role_state
    people = {str(person.user_id): person for person in context.dm_participants}
    activity = {(item.channel, item.team_label, item.participant_user_id): item.source_key
                for item in context.activity}
    channels = metadata.channels if metadata is not None else (
        await db.scalars(select(RoomChannel).where(RoomChannel.room_id == room_id)
                        .order_by(RoomChannel.kind, RoomChannel.channel_key))).all()
    result = []
    for channel in channels:
        ref = channel_ref(channel, room, user, context, host, role_state, people)
        if ref is not None:
            ref.unread = channel.id in unread
            ref.last_activity_id = (metadata.activity.get(channel.id) if metadata is not None else
                activity.get(('host' if ref.kind == 'moderator_dm' else ref.kind,
                              ref.team_label, ref.participant_user_id)))
            result.append(ref)
    return result


def channel_ref(channel, room, user, context, host, role_state, people) -> ChannelRef | None:
    kind, key = channel.kind, channel.channel_key
    finished = room.status == "finished"
    participant = None
    departed = False
    can_send = False
    submit_request = False
    if kind == "common":
        name, can_send = "general", context.can_send_common
    elif kind == "team":
        if key not in context.team_labels:
            return None
        name = key
        can_send = context.can_send_team and key in context.writable_team_labels
    elif kind == "moderator_dm":
        if room.status not in {"playing", "finished"}:
            return None
        participant = UUID(key)
        if host or finished:
            person = people.get(key)
            if person is None:
                return None
            departed = person.departed
            name = person.display_name + (" · đã rời" if departed else "")
        elif participant == user.id:
            name = "Quản trò"
            submit_request = block_reason(room, role_state) is None
        else:
            return None
        can_send = context.can_send_host and not departed
    else:
        name = "Thông báo" if kind == "announcement" else "Vote"
        can_send = kind == "announcement" and host and not finished
    reason = readonly_reason(kind, key, room, context, host, departed) if not can_send else None
    return ChannelRef(id=channel.id, kind=kind, name=name,
        capabilities=Capabilities(send=can_send,
            react=context.can_send_common if kind == 'announcement' else can_send and kind in {'common','team','moderator_dm'},
            submit_request=submit_request), readonly_reason=reason,
        team_label=key if kind == 'team' else None, participant_user_id=participant, departed=departed)


def readonly_reason(kind: str, key: str, room: Room, context: ChatContext, host: bool, departed: bool) -> str:
    if room.status == "finished":
        return "Ván đã kết thúc · Lịch sử chỉ đọc."
    if kind == "announcement":
        return "Chỉ quản trò được gửi thông báo. Bạn có thể đọc và dùng reaction khi được phép chat chung."
    if kind == "vote":
        return "Dùng biểu mẫu vote khi quản trò mở vòng."
    if departed:
        return "Người chơi đã rời phòng · Hội thoại chỉ đọc."
    if room.is_paused:
        return "Ván đang tạm dừng. Bạn vẫn đọc được lịch sử."
    if context.is_muted:
        return "Bạn đang bị chặn gửi chat. Lịch sử vẫn đọc được."
    if kind == "common":
        return "Chat chung chỉ gửi ban ngày." if room.phase_type == "night" and not context.policy["common_send_at_night"] else "Trạng thái hiện tại của bạn chỉ cho phép đọc chat chung."
    if kind == "team":
        if not host and key != context.current_team_label:
            return "Đây là đội cũ · Bạn chỉ đọc được những tin đã nhận."
        if room.status != "playing":
            return "Chat đội mở khi ván đang diễn ra."
        if room.phase_type == "day" and not context.policy["team_send_in_day"]:
            return "Chat đội chỉ gửi ban đêm."
        return "Trạng thái hiện tại chưa cho phép gửi vào đội này."
    if room.status != "playing":
        return "Chat quản trò mở khi ván đang diễn ra."
    return "Role hoặc pha hiện tại chưa cho phép bạn nhắn quản trò. Bạn vẫn đọc được phản hồi."


async def resolve_channel(db: AsyncSession, room_id: UUID, channel_id: UUID, user: User,
                          *, access: ChatAccess | None = None) -> ChannelRef:
    access = access or await load_chat_access(db, room_id, user.id)
    if access.actor_id != user.id or access.room.id != room_id:
        raise ValueError('Channel authority belongs to another request scope')
    room, host = access.room, access.is_host
    channel = access.resolved_channel if access.resolved_channel_id == channel_id else await db.scalar(
        select(RoomChannel).where(RoomChannel.room_id == room_id, RoomChannel.id == channel_id))
    if channel is not None and (channel.room_id != room_id or channel.id != channel_id):
        raise ValueError('Resolved channel belongs to another request scope')
    if channel is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy kênh được phép xem")
    kind, key = channel.kind, channel.channel_key
    finished = room.status == 'finished'
    role_state = access.role_state
    current_team = role_state[0].get('team_chat_label') if role_state else None
    teams, writable, people = [], [], {}
    can_host = False
    if kind == 'team':
        has_members = await team_has_members(db, access, key) if host else False
        # A current player's team exists before its first message. Other teams
        # need actual history/audience evidence, including deleted source rows.
        visible = has_members if host else not finished and key == current_team
        if not visible:
            history = select(ChatMessage.id).where(ChatMessage.room_id == room_id,
                ChatMessage.channel == 'team', ChatMessage.team_label == key)
            if not host and not finished:
                history = history.where(ChatMessage.recipient_ids.contains([str(user.id)]))
            visible = await db.scalar(history.limit(1)) is not None
        teams = [key] if visible else []
        if (host and has_members and room.status == 'playing' and not room.is_paused
                and (room.phase_type == 'night' or policy_for(room)['team_send_in_day'])) or (
                not host and key == current_team and team_writable(room, role_state)):
            writable = [key]
    elif kind == 'moderator_dm' and room.status in {'playing', 'finished'}:
        if host or finished:
            row = (await db.execute(select(User, RoomMember.left_at)
                .join(RoomMember, RoomMember.user_id == User.id)
                .join(PlayerState, and_(PlayerState.room_id == RoomMember.room_id,
                                       PlayerState.user_id == RoomMember.user_id))
                .where(RoomMember.room_id == room_id, User.id == UUID(key)))).one_or_none()
            if row is not None:
                person, left_at = row
                people[key] = ChatParticipant(user_id=person.id, display_name=person.display_name,
                                              departed=left_at is not None)
        if host:
            can_host = room.status == 'playing' and not room.is_paused
        elif UUID(key) == user.id or finished:
            can_host = await host_writable(db, room, user.id, role_state) and not access.is_muted
    # Only capabilities and their explanations; no unread/activity, slow-mode
    # presentation, unrelated DM roster, or full channel catalog on item routes.
    context = ChatContext(team_labels=teams, writable_team_labels=writable,
        current_team_label=current_team, policy=policy_for(room), next_chat_at=None,
        can_send_common=(common_writable(room) if host else player_common_writable(room, role_state)) and not access.is_muted,
        can_send_team=bool(writable) and not access.is_muted, can_send_host=can_host,
        is_muted=access.is_muted, mute_reason=access.mute.reason if access.is_muted else None,
        muted_players=[], activity=[], dm_participants=[])
    ref = channel_ref(channel, room, user, context, host, role_state, people)
    if ref is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy kênh được phép xem")
    return ref


@router.get("", response_model=ChannelCatalog)
async def list_channels(room_id: UUID, user: User = Depends(current_user),
                        db: AsyncSession = request_db) -> ChannelCatalog:
    return ChannelCatalog(channels=await visible_channels(db, room_id, user))


async def snapshot_access(request: Request,
                           db: AsyncSession = request_db) -> AuthenticatedChatAccess:
    # Set isolation before authentication starts this request's transaction.
    # Catalog, capability graph and read badges must share one MVCC snapshot.
    # Connection close rolls back and SQLAlchemy resets isolation on checkin.
    await db.connection(execution_options={'isolation_level': 'REPEATABLE READ'})
    return await authenticated_room_access(request, db)


@router.get('/snapshot', response_model=ChannelSnapshot)
async def channel_snapshot(room_id: UUID, scope: AuthenticatedChatAccess = Depends(snapshot_access),
                            db: AsyncSession = request_db) -> ChannelSnapshot:
    user, access = scope.user, scope.access
    context = await read_chat_context(room_id, user, db, access=access, include_activity=False, defer_team_history=True)
    metadata = await load_channel_metadata(db, access.room, user.id, team_labels=set(context.team_labels), include_team_history=True)
    assert metadata.team_labels is not None
    context = context.model_copy(update={'team_labels': sorted(metadata.team_labels)})
    channels = await visible_channels(db, room_id, user, access=access, context=context, metadata=metadata)
    # Activity source IDs are already in the catalog. Never export legacy
    # numeric positions through this v2 snapshot, including to the host.
    return ChannelSnapshot(channels=channels, context=context.model_copy(update={'activity': []}))


@router.get('/read-state', response_model=ChannelReadState)
async def channel_read_state(room_id: UUID, unread: set[UUID] = Depends(authenticated_read_state)) -> ChannelReadState:
    # A fresh validated session/member scope and delivered-source proof are read
    # together. Clients still only patch already-known channel refs.
    return ChannelReadState(unread_channel_ids=sorted(unread, key=str))

@router.post("/{channel_id}/messages", response_model=MessageAck)
async def send_addressed_message(room_id: UUID, channel_id: UUID, body: AddressedMessage,
                                  user: User = Depends(current_user), db: AsyncSession = request_db) -> MessageAck:
    await require_room_access(db, room_id, user.id)
    # Policy check and actual send share the room lock: a stale team UUID cannot send into a new team.
    room = await db.scalar(select(Room).where(Room.id == room_id).with_for_update()
                           .execution_options(populate_existing=True))
    access = await load_chat_access(db, room_id, user.id, fresh=True)
    host = access.is_host
    channel = await resolve_channel(db, room_id, channel_id, user, access=access)
    if channel.kind == "announcement":
        from app.announcement_commands import send_announcement
        return MessageAck(**await send_announcement(db,room,channel,user,body))
    if body.publish_timing != "immediate":
        raise HTTPException(status_code=422, detail="Kênh này không hỗ trợ hẹn chuyển pha")
    if channel.kind not in {"common", "team", "moderator_dm"}:
        raise HTTPException(status_code=409, detail="Kênh này không nhận tin nhắn thường")
    kind = "host" if channel.kind == "moderator_dm" else channel.kind
    prior = await db.scalar(select(GameEvent).where(GameEvent.room_id == room_id,
        GameEvent.client_request_id == body.client_request_id))
    if prior is not None:
        message = await db.scalar(select(ChatMessage).where(ChatMessage.room_id == room_id,
            ChatMessage.event_id == prior.id, ChatMessage.sender_user_id == user.id))
        if (prior.kind != "chat.sent" or prior.actor_user_id != user.id or message is None
            or message.text != body.text or message.channel != kind
            or message.team_label != channel.team_label or message.participant_user_id != channel.participant_user_id):
            raise HTTPException(status_code=409, detail="Mã yêu cầu đã dùng cho thao tác khác")
        return MessageAck(id=message.id, repeated=True)
    if not channel.capabilities.send:
        raise HTTPException(status_code=403, detail=channel.readonly_reason)
    result = await send_chat_locked(room_id, ChatSendInput(client_request_id=body.client_request_id,
        text=body.text, channel=kind, team_label=channel.team_label if host else None,
        participant_user_id=channel.participant_user_id if host else None), user, db, access)
    message = await db.scalar(select(ChatMessage).where(ChatMessage.event_id == result.event_id))
    return MessageAck(id=message.id, repeated=result.repeated)
