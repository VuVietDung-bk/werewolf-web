"""Fresh read-state authorization and actor-private badges in one SQL snapshot."""
from datetime import datetime
from typing import NamedTuple
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from sqlalchemy import String, and_, bindparam, case, cast, func, literal, or_, select
from sqlalchemy.dialects.postgresql import ARRAY, UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth
from app.chat_access import require_chat_membership
from app.chat_reads import _unread_query
from app.db.models import Room, RoomMember, Session, User
from app.db.session import session_factory

_AUTH = (select(User.id.label('actor_id'), Room.id.label('room_id'), Room.owner_user_id,
        Room.status, RoomMember.user_id.label('member_id'), RoomMember.consent_version, RoomMember.left_at,
        func.jsonb_build_array(cast(User.id, String)).label('recipients'),
        or_(Room.owner_user_id == User.id, and_(RoomMember.user_id.is_not(None),
            RoomMember.consent_version == auth.POSTGAME_POLICY_VERSION,
            or_(RoomMember.left_at.is_(None), Room.status == 'finished'))).label('may_read'))
    .select_from(User).join(Session, Session.user_id == User.id)
    .outerjoin(Room, Room.id == bindparam('badge_room', type_=PG_UUID(as_uuid=True)))
    .outerjoin(RoomMember, and_(RoomMember.room_id == Room.id, RoomMember.user_id == User.id))
    .where(Session.token_hash == bindparam('badge_token', type_=Session.token_hash.type),
        Session.expires_at > bindparam('badge_checked_at', type_=Session.expires_at.type),
        Session.revoked_at.is_(None))).cte('badge_auth').prefix_with('MATERIALIZED')
_UNREAD = _unread_query(_AUTH.c.room_id, _AUTH.c.actor_id, _AUTH.c.recipients, (_AUTH,)).subquery('badge_channels')
_EMPTY = literal([], type_=ARRAY(PG_UUID(as_uuid=True)))
_IDS = select(func.coalesce(func.array_agg(_UNREAD.c.id), _EMPTY)).select_from(_UNREAD).correlate(_AUTH).scalar_subquery()
_QUERY = select(_AUTH.c.actor_id, _AUTH.c.room_id, _AUTH.c.owner_user_id, _AUTH.c.status,
    _AUTH.c.member_id, _AUTH.c.consent_version, _AUTH.c.left_at,
    case((and_(_AUTH.c.may_read, _AUTH.c.status != 'finished'), _IDS), else_=_EMPTY).label('unread_ids')).select_from(_AUTH)


# Optional ACK replies must still belong to the actor authenticated at entry.
_ACK_READ_STATE_QUERY = _QUERY.where(_AUTH.c.actor_id == bindparam('ack_badge_actor', type_=User.id.type))

class _BadgeRoom(NamedTuple):
    id: UUID
    owner_user_id: UUID
    status: str


class _BadgeMember(NamedTuple):
    user_id: UUID
    consent_version: str
    left_at: datetime | None


async def load_authenticated_read_state(db: AsyncSession, room_id: UUID, token: str | None, *,
                                        expected_actor: UUID | None = None) -> set[UUID]:
    if not token:
        raise HTTPException(status_code=401, detail='Phiên không hợp lệ hoặc đã hết hạn')
    parameters = {'badge_room': room_id, 'badge_token': auth.token_hash(token),
        'badge_checked_at': auth.now_utc()}
    if expected_actor is not None:
        parameters['ack_badge_actor'] = expected_actor
    query = _QUERY if expected_actor is None else _ACK_READ_STATE_QUERY
    row = (await db.execute(query, parameters)).one_or_none()
    if row is None:
        raise HTTPException(status_code=401, detail='Phiên không hợp lệ hoặc đã hết hạn')
    room = _BadgeRoom(row.room_id, row.owner_user_id, row.status) if row.room_id is not None else None
    member = _BadgeMember(row.member_id, row.consent_version, row.left_at) if row.member_id is not None else None
    # SQL may_read only suppresses unnecessary source work. The shared Python
    # policy still decides every404/403; no SQL-only permission verdict is trusted.
    require_chat_membership(room, member, row.actor_id)
    return set(row.unread_ids)


async def read_state_db():
    factory = session_factory()
    engine = factory.kw['bind']
    # Cache configuration only, never a session, actor or authorization result.
    cached = getattr(factory, '_read_state_autocommit_bind', None)
    if cached is None or cached[0] is not engine or cached[1].sync_engine.pool is not engine.sync_engine.pool:
        cached = (engine, engine.execution_options(isolation_level='AUTOCOMMIT'))
        factory._read_state_autocommit_bind = cached
    # Bind lazily: missing cookies still fail before acquiring a connection.
    async with factory(bind=cached[1]) as db:
        yield db


async def authenticated_read_state(request: Request,
                                   db: AsyncSession = Depends(read_state_db, scope='function')) -> set[UUID]:
    token = request.cookies.get(auth.COOKIE_NAME)
    try:
        room_id = UUID(str(request.path_params['room_id']))
    except ValueError:
        # Keep401 before FastAPI's malformed-path422, as on other chat reads.
        if await auth.lookup_session(db, token) is None:
            raise HTTPException(status_code=401, detail='Phiên không hợp lệ hoặc đã hết hạn')
        return set()
    return await load_authenticated_read_state(db, room_id, token)
