"""Room delivery replay: bounded batches, opaque cursors and authorization at send."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
import os
from typing import NamedTuple
from uuid import UUID

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy import BigInteger, Integer, bindparam, column, func, select, true
from sqlalchemy.dialects.postgresql import ARRAY, UUID as PG_UUID

from app.auth import COOKIE_NAME, POSTGAME_POLICY_VERSION, lookup_session, now_utc, origin_allowed
from app.chat_cursors import cursor_codec
from app.db.models import Room, RoomDelivery, RoomDeliveryStream, RoomMember, Session
from app.db.session import session_factory
from app.live import EVENT_BATCH_SIZE, LiveHub, RoomFeed
from app.room_sync import LIVE_SCOPE, delivery_epoch

router = APIRouter(tags=['room live v2'])
BATCH_SIZE = 50
SEND_TIMEOUT_SECONDS = 2


@dataclass(eq=False)
class DeliveryConnection:
    websocket: WebSocket
    user_id: UUID
    session_id: UUID
    cursor: int
    token: str
    epoch: bytes


def access_code(room, member, session, user_id):
    if session is None or session.user_id != user_id or session.revoked_at is not None or session.expires_at <= now_utc():
        return 4401
    if room is None:
        return 4404
    if user_id != room.owner_user_id and (member is None or member.consent_version != POSTGAME_POLICY_VERSION
            or (member.left_at is not None and room.status != 'finished')):
        return 4403
    return None


# Fresh scope reads select only immutable scalar values. They still execute the
# same SQL on every call, including ORM autoflush for callers with pending writes.
# No ORM identity-map or permission result is reused across reads or awaits.
class _ScopeRoom(NamedTuple):
    id: UUID
    owner_user_id: UUID
    status: str


class _ScopeMember(NamedTuple):
    room_id: UUID
    user_id: UUID
    consent_version: str
    joined_at: datetime
    left_at: datetime | None


class _ScopeStream(NamedTuple):
    room_id: UUID
    user_id: UUID
    position: int
    policy_epoch: int


class _ScopeSession(NamedTuple):
    id: UUID
    user_id: UUID
    expires_at: datetime
    revoked_at: datetime | None


# Keep this field order aligned with the four tuple slices in _scope_values.
_SCOPE_FIELDS = (
    Room.id, Room.owner_user_id, Room.status,
    RoomMember.room_id, RoomMember.user_id, RoomMember.consent_version, RoomMember.joined_at, RoomMember.left_at,
    RoomDeliveryStream.room_id, RoomDeliveryStream.user_id, RoomDeliveryStream.position, RoomDeliveryStream.policy_epoch,
    Session.id, Session.user_id, Session.expires_at, Session.revoked_at,
)
_SCOPE_ROOM = bindparam('scope_room', type_=PG_UUID(as_uuid=True))
_SCOPE_USER = bindparam('scope_user', type_=PG_UUID(as_uuid=True))
_CURRENT_SCOPE_QUERY = (select(*_SCOPE_FIELDS).select_from(Room)
    .outerjoin(RoomMember, (RoomMember.room_id == Room.id) & (RoomMember.user_id == _SCOPE_USER))
    .outerjoin(RoomDeliveryStream, (RoomDeliveryStream.room_id == Room.id) & (RoomDeliveryStream.user_id == _SCOPE_USER))
    .outerjoin(Session, Session.id == bindparam('scope_session', type_=PG_UUID(as_uuid=True)))
    .where(Room.id == _SCOPE_ROOM))
_ACCESS_QUERY = (select(*_SCOPE_FIELDS).select_from(Room)
    .join(Session, Session.id.in_(bindparam('scope_sessions', expanding=True, type_=PG_UUID(as_uuid=True))))
    .outerjoin(RoomMember, (RoomMember.room_id == Room.id) & (RoomMember.user_id == Session.user_id))
    .outerjoin(RoomDeliveryStream, (RoomDeliveryStream.room_id == Room.id) & (RoomDeliveryStream.user_id == Session.user_id))
    .where(Room.id == _SCOPE_ROOM))


# Reuse a compiled SQL shape, never delivery/authorization results. Parallel
# typed arrays bind each actor to its own minimum cursor on every poll; the
# indexed LATERAL scan still limits each actor separately, not the whole room.
_PENDING_REQUESTED = func.unnest(
    bindparam('pending_users', type_=ARRAY(PG_UUID(as_uuid=True))),
    bindparam('pending_afters', type_=ARRAY(BigInteger)),
).table_valued(column('user_id', PG_UUID(as_uuid=True)), column('after', BigInteger)).render_derived(name='requested')
_PENDING_ROWS = select(RoomDelivery).where(
    RoomDelivery.room_id == bindparam('pending_room', type_=PG_UUID(as_uuid=True)),
    RoomDelivery.user_id == _PENDING_REQUESTED.c.user_id,
    RoomDelivery.position > _PENDING_REQUESTED.c.after,
).order_by(RoomDelivery.position).limit(bindparam('pending_limit', type_=Integer)).lateral('pending')
_PENDING_QUERY = select(_PENDING_ROWS).select_from(_PENDING_REQUESTED.join(_PENDING_ROWS, true())).order_by(
    _PENDING_ROWS.c.user_id, _PENDING_ROWS.c.position)


def _scope_values(row, user_id):
    if row is None:
        return 4404, 0, None
    room = _ScopeRoom(*row[:3])
    member = _ScopeMember(*row[3:8]) if row[3] is not None else None
    stream = _ScopeStream(*row[8:12]) if row[8] is not None else None
    session = _ScopeSession(*row[12:16]) if row[12] is not None else None
    code = access_code(room, member, session, user_id)
    epoch = delivery_epoch(room, None if room.owner_user_id == user_id else member, stream)
    return code, stream.position if stream else 0, epoch


async def current_scope(db, room_id, connection):
    # Still one fresh statement immediately before enqueue, even with two sockets
    # for the same actor. No authority is retained across awaits or poll rounds.
    row = (await db.execute(_CURRENT_SCOPE_QUERY, {'scope_room': room_id,
        'scope_user': connection.user_id, 'scope_session': connection.session_id})).first()
    return _scope_values(row, connection.user_id)


@asynccontextmanager
async def _delivery_read_session():
    # Polling contexts each execute one SELECT. Use the existing pool without a
    # BEGIN/ROLLBACK round trip; SQLAlchemy restores isolation on pool return.
    # Never use this helper for writes, handshake or RR snapshot transactions.
    factory = session_factory()
    engine = factory.kw['bind']
    # Reuse configuration only; each poll/frame still gets a fresh session and
    # executes its authorization query. The view shares the bounded base pool.
    cached = getattr(factory, '_delivery_autocommit_bind', None)
    if cached is None or cached[0] is not engine or cached[1].sync_engine.pool is not engine.sync_engine.pool:
        cached = (engine, engine.execution_options(isolation_level='AUTOCOMMIT'))
        factory._delivery_autocommit_bind = cached
    async with factory(bind=cached[1]) as db:
        yield db


class DeliveryFeed(RoomFeed):
    async def load_access(self, connections):
        expected_users = {connection.session_id: connection.user_id for connection in connections}
        async with _delivery_read_session() as db:
            rows = (await db.execute(_ACCESS_QUERY, {'scope_room': self.room_id,
                'scope_sessions': [c.session_id for c in connections]})).all()
        return {row[12]: _scope_values(row, expected_users[row[12]]) for row in rows}

    async def close_connection(self, connection, code, resync=False):
        self.connections.discard(connection)
        try:
            if resync:
                await asyncio.wait_for(connection.websocket.send_json({'type': 'resync_required'}), SEND_TIMEOUT_SECONDS)
            await asyncio.wait_for(connection.websocket.close(code=code), SEND_TIMEOUT_SECONDS)
        except (RuntimeError, OSError, WebSocketDisconnect, asyncio.TimeoutError):
            pass

    async def load_pending(self, connections):
        boundaries = {}
        for connection in connections:
            boundaries[connection.user_id] = min(boundaries.get(connection.user_id, connection.cursor), connection.cursor)
        if not boundaries:
            return {}
        pairs = list(boundaries.items())
        async with _delivery_read_session() as db:
            rows = (await db.execute(_PENDING_QUERY, {
                'pending_room': self.room_id,
                'pending_users': [user_id for user_id, _ in pairs],
                'pending_afters': [cursor for _, cursor in pairs],
                'pending_limit': BATCH_SIZE,
            })).mappings().all()
        result = {user_id: [] for user_id in boundaries}
        for row in rows:
            result[row['user_id']].append(row)
        return result

    async def send_pending(self, connection, rows, access):
        if connection not in self.connections:
            return
        # Run even when there are no events: revocation/kick on an idle room must
        # close the socket. Recheck after loading pending rows, before enqueueing.
        code, head, epoch = access or (4401, 0, None)
        if rows and (access is None or not code):
            async with _delivery_read_session() as db:
                code, head, epoch = await current_scope(db, self.room_id, connection)
        if code:
            await self.close_connection(connection, code)
            return
        try:
            cursor_codec().decode(connection.token, self.room_id, connection.user_id, LIVE_SCOPE, 'room_live', epoch)
            if connection.cursor > head:
                raise HTTPException(status_code=409)
        except HTTPException:
            await self.close_connection(connection, 4409, resync=True)
            return
        page = [row for row in rows if connection.cursor < row['position'] <= head]
        if not page:
            return
        position = page[-1]['position']
        token = cursor_codec().encode(self.room_id, connection.user_id, LIVE_SCOPE, 'room_live', epoch,
            created=position, updated=0)
        try:
            await asyncio.wait_for(connection.websocket.send_json({'type': 'invalidation',
                'deliveries': [{'id': str(row['id']), 'scopes': row['scopes'], 'channel_ids': row['channel_ids']} for row in page],
                'cursor': token}), SEND_TIMEOUT_SECONDS)
            connection.cursor, connection.token = position, token
        except (RuntimeError, OSError, WebSocketDisconnect, asyncio.TimeoutError):
            await self.close_connection(connection, 1013)

    async def poll_once(self):
        connections = list(self.connections)
        if not connections:
            return 0
        rows = await self.load_pending(connections)
        # Pending sockets get a fresh per-session statement in send_pending.
        # Only idle sockets need the batch read; they still detect revocation
        # on every poll, even when no delivery was created for them.
        idle = [connection for connection in connections if not rows[connection.user_id]]
        access = await self.load_access(idle) if idle else {}
        await asyncio.gather(*(self.send_pending(connection, rows[connection.user_id],
            None if rows[connection.user_id] else access.get(connection.session_id, (4401, 0, None)))
            for connection in connections))
        return EVENT_BATCH_SIZE if any(len(page) == BATCH_SIZE for page in rows.values()) else 0


class DeliveryHub(LiveHub):
    async def add(self, room_id, host_id, connection):
        async with self.lock:
            feed = self.feeds.get(room_id)
            if feed is None:
                feed = DeliveryFeed(room_id, host_id)
                self.feeds[room_id] = feed
            feed.connections.add(connection)
            if feed.task is None or feed.task.done():
                feed.task = asyncio.create_task(feed.run())
            url = os.getenv('REDIS_URL')
            if url and (self.listener is None or self.listener.done()):
                self.listener = asyncio.create_task(self.listen(url))


hub = DeliveryHub()


async def prepare_connection(websocket: WebSocket, room_id: UUID):
    """Materialize handshake state, releasing DB before any transport await."""
    async with session_factory()() as db:
        identity = await lookup_session(db, websocket.cookies.get(COOKIE_NAME))
        if identity is None:
            return None, None, 4401
        user, session = identity
        connection = DeliveryConnection(websocket, user.id, session.id, 0, '', b'')
        code, head, epoch = await current_scope(db, room_id, connection)
        if code:
            return None, None, code
        token = websocket.query_params.get('cursor')
        try:
            position = cursor_codec().decode(token, room_id, user.id, LIVE_SCOPE, 'room_live', epoch).created if token is not None else head
            if position > head:
                raise HTTPException(status_code=409)
        except HTTPException:
            return None, None, 4409
        connection.cursor, connection.epoch = position, epoch
        connection.token = token if token is not None else cursor_codec().encode(room_id, user.id, LIVE_SCOPE,
            'room_live', epoch, created=position, updated=0)
        host_id = await db.scalar(select(Room.owner_user_id).where(Room.id == room_id))
        return connection, host_id, None


@router.websocket('/api/v2/rooms/{room_id}/live')
async def room_live(websocket: WebSocket, room_id: UUID):
    if not origin_allowed(websocket.headers.get('origin')):
        await websocket.close(code=4403)
        return
    if set(websocket.query_params) - {'cursor'}:
        await websocket.close(code=4400)
        return
    connection, host_id, code = await prepare_connection(websocket, room_id)
    if code:
        if code == 4409:
            await websocket.accept()
            await websocket.send_json({'type': 'resync_required'})
        await websocket.close(code=code)
        return
    await websocket.accept()
    await websocket.send_json({'type': 'ready', 'cursor': connection.token})
    await hub.add(room_id, host_id, connection)
    cancelled = False
    try:
        while True:
            data = await websocket.receive()
            if data['type'] == 'websocket.disconnect':
                break
            await websocket.close(code=1003)
            break
    except asyncio.CancelledError:
        cancelled = True
        raise
    finally:
        await hub.remove(room_id, connection, drain=not cancelled)
