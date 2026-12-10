"""Fresh ACK membership guard after the checkpoint upsert may have waited."""
from datetime import datetime
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import and_, bindparam, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.chat_access import require_chat_membership
from app.db.models import Room, RoomMember

_ROOM = bindparam('ack_guard_room', type_=Room.id.type)
_ACTOR = bindparam('ack_guard_actor', type_=RoomMember.user_id.type)
_QUERY = (select(Room.id, Room.owner_user_id, Room.status, RoomMember.user_id,
    RoomMember.consent_version, RoomMember.left_at).select_from(Room)
    .outerjoin(RoomMember, and_(RoomMember.room_id == Room.id, RoomMember.user_id == _ACTOR))
    .where(Room.id == _ROOM))


class _AckRoom(NamedTuple):
    id: UUID
    owner_user_id: UUID
    status: str


class _AckMember(NamedTuple):
    user_id: UUID
    consent_version: str
    left_at: datetime | None


async def require_ack_membership(db: AsyncSession, room_id: UUID, actor_id: UUID) -> None:
    # Every call executes a new statement after the upsert, never a cached or
    # pre-wait authorization decision. Generic ChatAccess callers keep their
    # existing full loader and ORM refresh semantics in acknowledge_read.
    row = (await db.execute(_QUERY, {'ack_guard_room': room_id,
        'ack_guard_actor': actor_id})).one_or_none()
    room = _AckRoom(*row[:3]) if row else None
    member = _AckMember(*row[3:]) if row and row[3] is not None else None
    require_chat_membership(room, member, actor_id)

