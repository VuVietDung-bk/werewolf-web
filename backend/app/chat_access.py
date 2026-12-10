"""Strong references to one actor's chat state, passed only within a request.

This is deliberately not a session/global cache. A command must load a fresh
instance after acquiring the room lock; reads share their instance explicitly.
"""
from dataclasses import dataclass
from uuid import UUID

from fastapi import HTTPException, Request
from sqlalchemy import and_, bindparam, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth
from app.auth import POSTGAME_POLICY_VERSION
from app.db.models import ChatMute, PlayerState, RoleAssignment, RoleSnapshot, Room, RoomChannel, RoomMember, Session, User
from app.db.session import request_db
from app.roles import effective_role_data


# Reuse only the immutable SQL expression graph. Actor/room IDs are execution
# parameters; results and ORM state remain local to the caller's AsyncSession.
_ACTOR_ID = bindparam('chat_access_actor_id', type_=RoomMember.user_id.type)
_ROOM_ID = bindparam('chat_access_room_id', type_=Room.id.type)


def _actor_row(model):
    return and_(model.room_id == Room.id, model.user_id == _ACTOR_ID)


_ACCESS_QUERY = (select(Room, RoomMember, RoleSnapshot, RoleAssignment, PlayerState, ChatMute)
    .outerjoin(RoomMember, _actor_row(RoomMember))
    .outerjoin(RoleSnapshot, RoleSnapshot.room_id == Room.id)
    .outerjoin(RoleAssignment, _actor_row(RoleAssignment))
    .outerjoin(PlayerState, _actor_row(PlayerState))
    .outerjoin(ChatMute, _actor_row(ChatMute))
    .where(Room.id == _ROOM_ID))
_FRESH_ACCESS_QUERY = _ACCESS_QUERY.execution_options(populate_existing=True)
_CHANNEL_ID = bindparam('chat_access_channel_id', type_=RoomChannel.id.type)
_CHANNEL_ACCESS_QUERY = _ACCESS_QUERY.add_columns(RoomChannel).outerjoin(RoomChannel,
    and_(RoomChannel.room_id == Room.id, RoomChannel.id == _CHANNEL_ID))
_FRESH_CHANNEL_ACCESS_QUERY = _CHANNEL_ACCESS_QUERY.execution_options(populate_existing=True)

# Read endpoints authenticate and materialize their actor's chat state together.
# The session's user is the only actor source; each optional join uses its full
# key. Keep these expressions immutable, never their bound values or results.
_AUTH_ROOM = bindparam('joined_access_room', type_=Room.id.type)
_AUTH_ACCESS_QUERY = (select(User, Room, RoomMember, RoleSnapshot, RoleAssignment, PlayerState, ChatMute)
    .select_from(User).join(Session, Session.user_id == User.id)
    .outerjoin(Room, Room.id == _AUTH_ROOM)
    .outerjoin(RoomMember, and_(RoomMember.room_id == Room.id, RoomMember.user_id == User.id))
    .outerjoin(RoleSnapshot, RoleSnapshot.room_id == Room.id)
    .outerjoin(RoleAssignment, and_(RoleAssignment.room_id == Room.id, RoleAssignment.user_id == User.id))
    .outerjoin(PlayerState, and_(PlayerState.room_id == Room.id, PlayerState.user_id == User.id))
    .outerjoin(ChatMute, and_(ChatMute.room_id == Room.id, ChatMute.user_id == User.id))
    .where(Session.token_hash == bindparam('auth_token_hash', type_=Session.token_hash.type),
        Session.expires_at > bindparam('auth_checked_at', type_=Session.expires_at.type),
        Session.revoked_at.is_(None)))
_AUTH_CHANNEL = bindparam('joined_access_channel', type_=RoomChannel.id.type)
_AUTH_CHANNEL_ACCESS_QUERY = _AUTH_ACCESS_QUERY.add_columns(RoomChannel).outerjoin(RoomChannel,
    and_(RoomChannel.room_id == Room.id, RoomChannel.id == _AUTH_CHANNEL))


@dataclass(frozen=True)
class ChatAccess:
    actor_id: UUID
    room: Room
    member: RoomMember | None
    snapshot: RoleSnapshot | None
    assignment: RoleAssignment | None
    state: PlayerState | None
    mute: ChatMute | None
    # The exact channel read alongside authority, only for this request. The
    # requested ID also records an absent row so resolution does not requery it.
    resolved_channel_id: UUID | None = None
    resolved_channel: RoomChannel | None = None

    @property
    def is_host(self) -> bool:
        return self.room.owner_user_id == self.actor_id

    @property
    def role_state(self) -> tuple[dict, PlayerState] | None:
        if self.is_host or self.snapshot is None or self.assignment is None or self.state is None:
            return None
        definitions = {item['id']: item for item in self.snapshot.definitions}
        return effective_role_data(definitions, self.assignment.role_id, self.state), self.state

    @property
    def is_muted(self) -> bool:
        return not self.is_host and bool(self.mute and self.mute.is_muted)


def require_chat_membership(room, member, actor_id: UUID) -> None:
    """Same rule for ORM access and a fresh, scalar badge scope; no cached verdict."""
    if room is None:
        raise HTTPException(status_code=404, detail='Không tìm thấy phòng')
    if room.owner_user_id != actor_id and (member is None
            or member.consent_version != POSTGAME_POLICY_VERSION
            or (member.left_at is not None and room.status != 'finished')):
        raise HTTPException(status_code=403, detail='Không có quyền vào phòng')


def _require_access(access: ChatAccess | None) -> ChatAccess:
    if access is None:
        raise HTTPException(status_code=404, detail='Không tìm thấy phòng')
    require_chat_membership(access.room, access.member, access.actor_id)
    return access

@dataclass(frozen=True)
class AuthenticatedChatAccess:
    user: User
    _access: ChatAccess | None

    @property
    def access(self) -> ChatAccess:
        # Authentication still fails in the dependency. Room checks stay at the
        # handler's original access-load point, after body/pagination validation.
        return _require_access(self._access)


async def load_authenticated_chat_access(db: AsyncSession, room_id: UUID, token: str | None, *,
                                         channel_id: UUID | None = None) -> AuthenticatedChatAccess:
    if not token:
        raise HTTPException(status_code=401, detail='Phiên không hợp lệ hoặc đã hết hạn')
    parameters = {'joined_access_room': room_id, 'auth_token_hash': auth.token_hash(token),
                  'auth_checked_at': auth.now_utc()}
    if channel_id is not None:
        parameters['joined_access_channel'] = channel_id
    query = _AUTH_CHANNEL_ACCESS_QUERY if channel_id is not None else _AUTH_ACCESS_QUERY
    row = (await db.execute(query, parameters)).one_or_none()
    if row is None:
        raise HTTPException(status_code=401, detail='Phiên không hợp lệ hoặc đã hết hạn')
    user = row[0]
    access = None if row[1] is None else ChatAccess(user.id, *row[1:7], resolved_channel_id=channel_id,
        resolved_channel=row[7] if channel_id is not None else None)
    return AuthenticatedChatAccess(user, access)


async def _request_access(request: Request, db: AsyncSession, *, channel: bool) -> AuthenticatedChatAccess:
    token = request.cookies.get(auth.COOKIE_NAME)
    try:
        room_id = UUID(str(request.path_params['room_id']))
        channel_id = UUID(str(request.path_params['channel_id'])) if channel else None
    except ValueError:
        # Preserve authentication before FastAPI's typed-path validation. Valid
        # paths use the combined query; malformed paths only authenticate and
        # let the handler's normal UUID validation produce the original 422.
        identity = await auth.lookup_session(db, token)
        if identity is None:
            raise HTTPException(status_code=401, detail='Phiên không hợp lệ hoặc đã hết hạn')
        return AuthenticatedChatAccess(identity[0], None)
    return await load_authenticated_chat_access(db, room_id, token, channel_id=channel_id)


async def authenticated_room_access(request: Request,
                                    db: AsyncSession = request_db) -> AuthenticatedChatAccess:
    return await _request_access(request, db, channel=False)


async def authenticated_channel_access(request: Request,
                                       db: AsyncSession = request_db) -> AuthenticatedChatAccess:
    return await _request_access(request, db, channel=True)


async def load_chat_access(db: AsyncSession, room_id: UUID, actor_id: UUID, *, fresh: bool = False,
                           channel_id: UUID | None = None) -> ChatAccess:
    # Every optional relation has a full primary-key predicate: no roster joins
    # that could multiply rows or exclude a host/lobby member without a role.
    query = (_FRESH_CHANNEL_ACCESS_QUERY if fresh else _CHANNEL_ACCESS_QUERY) if channel_id is not None else (
        _FRESH_ACCESS_QUERY if fresh else _ACCESS_QUERY)
    parameters = {'chat_access_actor_id':actor_id, 'chat_access_room_id':room_id}
    if channel_id is not None:
        parameters['chat_access_channel_id'] = channel_id
    row = (await db.execute(query, parameters)).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail='Không tìm thấy phòng')
    access = ChatAccess(actor_id, *row[:6], resolved_channel_id=channel_id,
        resolved_channel=row[6] if channel_id is not None else None)
    return _require_access(access)
