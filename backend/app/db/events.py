"""Append an atomic ordered event, outbox hint and recipient-scoped deliveries."""
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, bindparam, select, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_dirty, set_committed_value

from app.auth import POSTGAME_POLICY_VERSION
from app.channel_registry import register_for_event
from app.db.models import GameEvent, Room, RoomChannel, RoomMember
from app.delivery import POLICY_KINDS, invalidation, player_audience


_WRITE = text("""
WITH updated_room AS (
    UPDATE rooms SET version = version + 1,
        public_version = public_version + :public_delta
    WHERE id = :room_id RETURNING id, version
), queued AS (
    INSERT INTO outbox (id, event_id)
    SELECT :outbox_id, :event_id FROM updated_room
), recipients AS MATERIALIZED (
    SELECT * FROM unnest(:users, :delivery_ids, :epochs)
        AS target(user_id, delivery_id, policy_epoch)
), allocated AS (
    INSERT INTO room_delivery_streams (room_id, user_id, position, policy_epoch)
    SELECT :room_id, user_id, 1, policy_epoch FROM recipients ORDER BY user_id
    ON CONFLICT (room_id, user_id) DO UPDATE SET
        position = room_delivery_streams.position + 1,
        policy_epoch = room_delivery_streams.policy_epoch + EXCLUDED.policy_epoch - 1
    RETURNING user_id, position
), delivered AS (
    INSERT INTO room_deliveries
        (id, room_id, user_id, position, source_event_id, scopes, channel_ids)
    SELECT r.delivery_id, :room_id, a.user_id, a.position, :event_id, :scopes, :channel_ids
    FROM allocated a JOIN recipients r USING (user_id) CROSS JOIN updated_room parent
)
SELECT version FROM updated_room
"""
).bindparams(
    *[bindparam(name, type_=PG_UUID(as_uuid=True))
      for name in ('room_id', 'event_id', 'outbox_id')],
    bindparam('users', type_=ARRAY(PG_UUID(as_uuid=True))),
    bindparam('delivery_ids', type_=ARRAY(PG_UUID(as_uuid=True))),
    bindparam('epochs', type_=ARRAY(BigInteger)),
    *[bindparam(name, type_=JSONB) for name in ('scopes', 'channel_ids')],
)

async def append_event(
    db: AsyncSession,
    room_id: UUID,
    actor_user_id: UUID | None,
    kind: str,
    visibility: str,
    payload: dict,
    client_request_id: UUID | None = None,
) -> GameEvent:
    # Preserve pending caller changes even inside a no_autoflush block before
    # populate_existing refreshes the locked parent from PostgreSQL.
    await db.flush()
    # Also refresh an identity-map Room after a concurrent writer released this lock.
    room = (await db.scalars(select(Room).where(Room.id == room_id).with_for_update()
        .execution_options(populate_existing=True))).one()
    # An ORM INSERT keeps new-object bookkeeping, including savepoint/full
    # rollback expunging. Core-loaded INSERT RETURNING objects would remain
    # persistent after their newly inserted row was rolled back.
    event = GameEvent(room_id=room_id, sequence=room.version + 1,
        actor_user_id=actor_user_id, kind=kind, visibility=visibility,
        payload=payload, client_request_id=client_request_id)
    db.add(event)
    await db.flush()
    await register_for_event(db, room_id, kind, payload)
    members = (await db.scalars(select(RoomMember.user_id).where(
        RoomMember.room_id == room_id, RoomMember.left_at.is_(None),
        RoomMember.consent_version == POSTGAME_POLICY_VERSION))).all()
    active = {str(user_id) for user_id in members}
    audience = sorted(player_audience(kind, visibility, payload, active,
        str(actor_user_id) if actor_user_id else None) | {str(room.owner_user_id)})
    scopes, identity = invalidation(kind, visibility, payload)
    channel = await db.scalar(select(RoomChannel.id).where(
        RoomChannel.room_id == room_id, RoomChannel.kind == identity[0],
        RoomChannel.channel_key == identity[1])) if identity and identity[1] is not None else None
    target = payload.get('request', {}).get('user_id')
    public_delta = int(visibility == 'room')
    public_version = room.public_version + public_delta
    sequence = (await db.scalars(_WRITE, {
        'room_id': room_id, 'event_id': event.id, 'outbox_id': uuid4(),
        'public_delta': public_delta,
        'users': [UUID(user_id) for user_id in audience],
        'delivery_ids': [uuid4() for _ in audience],
        'epochs': [2 if kind in POLICY_KINDS and user_id == target else 1 for user_id in audience],
        'scopes': scopes, 'channel_ids': [str(channel)] if channel else [],
    })).one()
    assert sequence == event.sequence
    set_committed_value(room, 'version', sequence)
    set_committed_value(room, 'public_version', public_version)
    # Core writes must participate in Session savepoint rollback expiration.
    # A flag without attribute history does not emit another UPDATE on flush.
    flag_dirty(room)
    from app.notice_projection import project_notice
    await project_notice(db, event)
    from app.vote_projection import project_vote_activity
    await project_vote_activity(db, event)
    return event
