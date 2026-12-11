"""Bounded maintenance for personal libraries, independent of room retention.

Unreferenced uploads receive a seven-day grace period for local editor drafts.
Receipts/tombstones remain small durable identities: a deleted write is never
recreated by replay. This command never removes room-owned images.
"""

import argparse
import asyncio
from datetime import timedelta
from uuid import UUID
from sqlalchemy import select, delete, text
from app.auth import now_utc
from app.db.models import UserRoleImport, UserRoleSet, UserRoleSetRevision, UserRoleIcon
from app.db.session import session_factory
from app.role_library_store import lock_owner


async def maintain(db, *, apply=False, owner_limit=100, after_owner=None):
    expired = (
        await db.scalars(
            select(UserRoleImport.id)
            .where(UserRoleImport.expires_at <= now_utc())
            .order_by(UserRoleImport.expires_at)
            .limit(100)
        )
    ).all()
    if apply and expired:
        await db.execute(
            delete(UserRoleImport).where(
                UserRoleImport.id.in_(expired), UserRoleImport.expires_at <= now_utc()
            )
        )
        # Never carry stage-row locks into the account-lock phase.
        await db.commit()
    # Work one owner at a time, matching the writer lock order. Persisted revision
    # refs are authoritative; a seven-day-old unreferenced upload is temporary.
    cutoff = now_utc() - timedelta(days=7)
    owners = set(
        await db.scalars(
            select(UserRoleIcon.owner_user_id)
            .where(
                UserRoleIcon.created_at < cutoff,
                UserRoleIcon.owner_user_id > after_owner if after_owner else True,
            )
            .distinct()
            .order_by(UserRoleIcon.owner_user_id)
            .limit(owner_limit)
        )
    )
    owners.update(
        await db.scalars(
            select(UserRoleSet.owner_user_id)
            .where(
                UserRoleSet.deleted_at.is_not(None),
                UserRoleSet.owner_user_id > after_owner if after_owner else True,
            )
            .distinct()
            .order_by(UserRoleSet.owner_user_id)
            .limit(owner_limit)
        )
    )
    removed = []
    selected = sorted(owners, key=str)[:owner_limit]
    for owner in selected:
        await lock_owner(db, owner)
        tombstones = (
            await db.scalars(
                select(UserRoleSet.id).where(
                    UserRoleSet.owner_user_id == owner, UserRoleSet.deleted_at.is_not(None)
                )
            )
        ).all()
        if apply and tombstones:
            await db.execute(
                delete(UserRoleSetRevision).where(UserRoleSetRevision.set_id.in_(tombstones))
            )
        # Return only referenced UUIDs. Never move50sets×10revisions of long
        # descriptions into the maintenance process just to collect images.
        referenced = {
            UUID(value)
            for value in await db.scalars(
                text(
                    """
            SELECT DISTINCT role.value->>'icon_id'
            FROM user_role_set_revisions revision
            JOIN user_role_sets pack ON pack.id=revision.set_id
            CROSS JOIN LATERAL jsonb_array_elements(revision.document->'roles') role(value)
            WHERE pack.owner_user_id=:owner AND pack.deleted_at IS NULL
              AND role.value->>'icon_id' IS NOT NULL
        """
                ),
                {'owner': owner},
            )
        }
        candidates = (
            await db.scalars(
                select(UserRoleIcon.id).where(
                    UserRoleIcon.owner_user_id == owner, UserRoleIcon.created_at < cutoff
                )
            )
        ).all()
        unused = set(candidates) - referenced
        if apply and unused:
            await db.execute(
                delete(UserRoleIcon).where(
                    UserRoleIcon.owner_user_id == owner, UserRoleIcon.id.in_(unused)
                )
            )
        removed.extend(map(str, unused))
    if apply:
        await db.commit()
    else:
        await db.rollback()
    return {
        'expired_stages': len(expired),
        'owners': min(len(owners), owner_limit),
        'unreferenced_icons': len(removed),
        'applied': apply,
        'next_owner': str(selected[-1]) if len(selected) == owner_limit else None,
    }


async def run(apply, all_owners):
    after = None
    async with session_factory()() as db:
        for _ in range(10000):
            result = await maintain(db, apply=apply, after_owner=after)
            print(result, flush=True)
            if not all_owners or (
                not result['next_owner'] and (not apply or result['expired_stages'] < 100)
            ):
                break
            after = UUID(result['next_owner']) if result['next_owner'] else UUID(int=(1 << 128) - 1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--all', action='store_true')
    args = parser.parse_args()
    asyncio.run(run(args.apply, args.all))
