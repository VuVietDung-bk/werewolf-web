"""Owner-scoped, immutable revisions and idempotent role-set writes.

All writers lock the account first. Room copies own their data and images;
there is intentionally no foreign key from a room to a personal library.
"""

import hashlib
import json
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select, func, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import now_utc
from app.db.models import User, UserRoleSet, UserRoleSetRevision, UserRoleIcon, UserRoleReceipt
from app.role_catalog import catalog_document, CATALOG_VERSION
from app.role_library_schema import LibraryDocument, RoleSource, MAX_REVISION

MAX_SETS = 50
MAX_PERSONAL_BYTES = 64 * 1024 * 1024
MAX_PACK_BYTES = 32 * 1024 * 1024


def fingerprint(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
    ).hexdigest()


async def lock_owner(db: AsyncSession, owner: UUID):
    await db.execute(select(User.id).where(User.id == owner).with_for_update())


async def replay(db, owner, request_id, operation, payload):
    row = await db.get(UserRoleReceipt, (owner, request_id))
    if row is None:
        return None
    if row.operation != operation or row.payload_hash != fingerprint(payload):
        raise HTTPException(409, 'Mã thao tác đã được dùng cho nội dung khác')
    return row.result


def receipt(db, owner, request_id, operation, payload, result):
    db.add(
        UserRoleReceipt(
            owner_user_id=owner,
            request_id=request_id,
            operation=operation,
            payload_hash=fingerprint(payload),
            result=result,
        )
    )


async def owned_set(db, owner, set_id, *, lock=False):
    query = select(UserRoleSet).where(
        UserRoleSet.id == set_id,
        UserRoleSet.owner_user_id == owner,
        UserRoleSet.deleted_at.is_(None),
    )
    if lock:
        query = query.with_for_update()
    row = await db.scalar(query)
    if row is None:
        raise HTTPException(404, 'Không tìm thấy bộ role')
    return row


def metadata(row):
    return {
        'id': str(row.id),
        'name': row.name,
        'description': row.description,
        'revision': row.revision,
        'role_count': row.role_count,
        'total_quantity': row.total_quantity,
        'updated_at': row.updated_at.isoformat(),
    }


async def detail(db, owner, set_id, revision=None):
    row = await owned_set(db, owner, set_id)
    version = row.revision if revision is None else revision
    saved = await db.get(UserRoleSetRevision, (row.id, version))
    if saved is None:
        raise HTTPException(409, 'Phiên bản đã hết hạn; tải lại bộ role')
    return {
        **metadata(row),
        'revision': version,
        'document': saved.document,
        'fingerprint': saved.fingerprint,
    }


async def icon_rows(db, owner, document, *, with_bytes=True):
    ids = {UUID(role['icon_id']) for role in document['roles'] if role.get('icon_id')}
    query = (
        select(UserRoleIcon)
        if with_bytes
        else select(
            UserRoleIcon.id,
            UserRoleIcon.checksum,
            func.octet_length(UserRoleIcon.image_bytes).label('stored_bytes'),
        )
    )
    query = query.where(UserRoleIcon.owner_user_id == owner, UserRoleIcon.id.in_(ids))
    rows = (
        ((await db.scalars(query)).all() if with_bytes else (await db.execute(query)).all())
        if ids
        else []
    )
    if {row.id for row in rows} != ids:
        raise HTTPException(422, 'Icon không thuộc thư viện của bạn hoặc đã bị xóa')
    if (
        sum(len(row.image_bytes) if with_bytes else row.stored_bytes for row in rows)
        > MAX_PACK_BYTES
    ):
        raise HTTPException(413, 'Icon của một bộ tối đa 32 MiB')
    return rows


async def store_icon(db, owner, image, width, height):
    checksum = hashlib.sha256(image).hexdigest()
    found = await db.scalar(
        select(UserRoleIcon.id).where(
            UserRoleIcon.owner_user_id == owner, UserRoleIcon.checksum == checksum
        )
    )
    if found:
        return found
    size = await db.scalar(
        select(func.coalesce(func.sum(func.octet_length(UserRoleIcon.image_bytes)), 0)).where(
            UserRoleIcon.owner_user_id == owner
        )
    )
    if size + len(image) > MAX_PERSONAL_BYTES:
        raise HTTPException(413, 'Thư viện icon cá nhân tối đa 64 MiB')
    row = UserRoleIcon(
        owner_user_id=owner, checksum=checksum, image_bytes=image, width=width, height=height
    )
    db.add(row)
    await db.flush()
    return row.id


async def save_document(db, owner, document, set_id=None, expected=None):
    """Caller holds account lock; transaction/receipt belongs to the command."""
    try:
        document = LibraryDocument.model_validate(document).model_dump(mode='json')
    except ValidationError as error:
        raise HTTPException(
            422,
            'Bộ role không hợp lệ: '
            + '; '.join(
                '.'.join(map(str, item['loc'])) + ': ' + item['msg'] for item in error.errors()[:20]
            ),
        ) from None
    images = await icon_rows(db, owner, document, with_bytes=False)
    # Enforce the portable manifest budget on writes as well as export, so a
    # legal saved set can always make the round trip, including UTF-8 text.
    from app.role_library_files import portable_parts

    portable_parts(
        document, {str(image.id): image for image in images}, zip_format=True, include_images=False
    )
    if set_id:
        row = await owned_set(db, owner, set_id, lock=True)
        if expected != row.revision:
            raise HTTPException(
                409, 'Bộ role đã thay đổi ở nơi khác. Nháp vẫn được giữ; tải lại trước khi lưu.'
            )
        row.revision += 1
    else:
        count = await db.scalar(
            select(func.count())
            .select_from(UserRoleSet)
            .where(UserRoleSet.owner_user_id == owner, UserRoleSet.deleted_at.is_(None))
        )
        if count >= MAX_SETS:
            raise HTTPException(413, 'Mỗi danh tính tối đa 50 bộ role')
        row = UserRoleSet(id=uuid4(), owner_user_id=owner, revision=1)
        db.add(row)
    row.name = document['name']
    row.description = document['description']
    row.role_count = len(document['roles'])
    row.total_quantity = sum(r['quantity'] for r in document['roles'])
    row.updated_at = now_utc()
    await db.flush()
    db.add(
        UserRoleSetRevision(
            set_id=row.id,
            revision=row.revision,
            document=document,
            fingerprint=fingerprint(document),
        )
    )
    await db.execute(
        delete(UserRoleSetRevision).where(
            UserRoleSetRevision.set_id == row.id, UserRoleSetRevision.revision <= row.revision - 10
        )
    )
    await db.flush()
    return await detail(db, owner, row.id)


async def source_document(db, owner, source: RoleSource):
    if source.kind == 'builtin':
        if source.revision != CATALOG_VERSION:
            raise HTTPException(409, 'Mẫu role đã có phiên bản mới; tải lại để xem trước')
        try:
            return catalog_document(source.id)
        except KeyError:
            raise HTTPException(404, 'Không tìm thấy mẫu role') from None
    try:
        set_id, revision = UUID(source.id), int(source.revision)
        if not 1 <= revision <= MAX_REVISION:
            raise ValueError('Revision out of range')
    except ValueError:
        raise HTTPException(422, 'Nguồn bộ role không hợp lệ') from None
    return (await detail(db, owner, set_id, revision))['document']
