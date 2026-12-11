"""Personal role library HTTP API; guest identity is enough, no room required."""

import asyncio
import base64
from io import BytesIO
from PIL import Image
from contextlib import asynccontextmanager
from datetime import timedelta, datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import select, func, delete, tuple_, text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.names import normalize_name
from app.auth import current_user, current_identity, now_utc
from app.db.models import (
    User,
    UserRoleSet,
    UserRoleSetRevision,
    UserRoleImport,
    UserRoleIcon,
    UserRoleReceipt,
    Session,
)
from app.db.session import request_db
from app.icons import normalize_icon, ACCEPTED_FORMATS, MAX_UPLOAD_BYTES
from app.role_catalog import CATALOG_VERSION, catalog_document
from app.role_library_schema import (
    SaveLibraryInput,
    DeleteLibraryInput,
    CommitImportInput,
    MAX_REVISION,
)
from app.role_library_store import (
    lock_owner,
    replay,
    receipt,
    owned_set,
    detail,
    metadata,
    save_document,
    store_icon,
    icon_rows,
    MAX_SETS,
    fingerprint,
)
from app.role_library_files import parse_file, export_file, MAX_ZIP, MAX_JSON

router = APIRouter(prefix='/api/role-library', tags=['role library'])
_busy = False


def file_jobs_in_progress() -> int:
    """Per-process occupancy, without exposing any owner/file identifiers."""
    return int(_busy)


@asynccontextmanager
async def upload_slot():
    global _busy
    if _busy:
        raise HTTPException(
            429, 'Đang xử lý một tệp khác. Hãy thử lại sau.', headers={'Retry-After': '2'}
        )
    _busy = True
    try:
        yield
    finally:
        _busy = False


async def library_io_slot(user: User = Depends(current_user), db: AsyncSession = request_db):
    await db.close()
    async with upload_slot():
        yield


async def read_bounded(request, limit):
    async def read():
        value = bytearray()
        async for chunk in request.stream():
            if len(value) + len(chunk) > limit:
                raise HTTPException(413, 'Tệp vượt giới hạn kích thước')
            value.extend(chunk)
        if not value:
            raise HTTPException(422, 'Tệp rỗng')
        return bytes(value)

    try:
        return await asyncio.wait_for(read(), timeout=45)
    except asyncio.TimeoutError:
        raise HTTPException(
            408, 'Tải tệp quá 45 giây; chọn lại tệp và thử trên mạng ổn định hơn'
        ) from None


async def recheck(request, db, actor):
    await lock_owner(db, actor)
    identity = await current_identity(request, db)
    if identity[0].id != actor:
        raise HTTPException(401, 'Phiên làm việc đã thay đổi')
    session = await db.scalar(
        select(Session)
        .where(Session.id == identity[1].id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if session is None or session.revoked_at is not None or session.expires_at <= now_utc():
        raise HTTPException(401, 'Phiên không hợp lệ hoặc đã hết hạn')


@router.get('/templates')
async def templates():
    return [
        {
            'id': key,
            'revision': CATALOG_VERSION,
            'name': catalog_document(key)['name'],
            'description': catalog_document(key)['description'],
            'fingerprint': fingerprint(catalog_document(key)),
            'role_count': len(catalog_document(key)['roles']),
        }
        for key in ('core24', 'starter4')
    ]


@router.get('/templates/{key}')
async def template(key: str):
    try:
        return {
            'id': key,
            'revision': CATALOG_VERSION,
            'document': catalog_document(key),
            'fingerprint': fingerprint(catalog_document(key)),
        }
    except KeyError:
        raise HTTPException(404, 'Không tìm thấy mẫu role') from None


@router.get('/sets')
async def list_sets(
    q: str = Query('', max_length=120, pattern=r'^[^\x00]*$'),
    cursor: str | None = None,
    limit: int = Query(20, ge=1, le=20),
    user: User = Depends(current_user),
    db: AsyncSession = request_db,
):
    query = select(UserRoleSet).where(
        UserRoleSet.owner_user_id == user.id, UserRoleSet.deleted_at.is_(None)
    )
    q = str(normalize_name(q))
    if q.strip():
        query = query.where(
            UserRoleSet.name.ilike(
                '%' + q.strip().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
            )
        )
    if cursor:
        try:
            timestamp, key = cursor.split('|')
            point = datetime.fromisoformat(timestamp)
            if point.tzinfo is None:
                raise ValueError()
            query = query.where(
                tuple_(UserRoleSet.updated_at, UserRoleSet.id) < tuple_(point, UUID(key))
            )
        except (ValueError, TypeError):
            raise HTTPException(422, 'Con trỏ trang không hợp lệ') from None
    rows = (
        await db.scalars(
            query.order_by(UserRoleSet.updated_at.desc(), UserRoleSet.id.desc()).limit(limit + 1)
        )
    ).all()
    shown = rows[:limit]
    count = await db.scalar(
        select(func.count())
        .select_from(UserRoleSet)
        .where(UserRoleSet.owner_user_id == user.id, UserRoleSet.deleted_at.is_(None))
    )
    size = await db.scalar(
        select(func.coalesce(func.sum(func.octet_length(UserRoleIcon.image_bytes)), 0)).where(
            UserRoleIcon.owner_user_id == user.id
        )
    )
    return {
        'items': [metadata(row) for row in shown],
        'count': count,
        'limit': MAX_SETS,
        'icon_bytes': size,
        'next_cursor': (
            f'{shown[-1].updated_at.isoformat()}|{shown[-1].id}' if len(rows) > limit else None
        ),
    }


@router.get('/operations/{request_id}')
async def operation_status(
    request_id: UUID, user: User = Depends(current_user), db: AsyncSession = request_db
):
    row = await db.get(UserRoleReceipt, (user.id, request_id))
    if row is None:
        raise HTTPException(404, 'Chưa có xác nhận thao tác này')
    return {'request_id': str(request_id), 'operation': row.operation, 'result': row.result}


@router.get('/sets/{set_id}')
async def get_set(
    set_id: UUID,
    revision: int | None = Query(None, ge=1, le=MAX_REVISION),
    user: User = Depends(current_user),
    db: AsyncSession = request_db,
):
    return await detail(db, user.id, set_id, revision)


async def save_command(body, user, db, request, set_id=None):
    await recheck(request, db, user.id)
    payload = body.model_dump(mode='json')
    operation = 'save:' + (str(set_id) if set_id else 'new')
    previous = await replay(db, user.id, body.client_request_id, operation, payload)
    if previous:
        return await detail(db, user.id, UUID(previous['id']), previous['revision'])
    result = await save_document(db, user.id, payload['document'], set_id, body.expected_revision)
    receipt(
        db,
        user.id,
        body.client_request_id,
        operation,
        payload,
        {'id': result['id'], 'revision': result['revision']},
    )
    await db.commit()
    return result


@router.post('/sets', status_code=201)
async def create_set(
    body: SaveLibraryInput,
    request: Request,
    user: User = Depends(current_user),
    db: AsyncSession = request_db,
):
    if body.expected_revision is not None:
        raise HTTPException(422, 'Bộ mới không có phiên bản trước')
    return await save_command(body, user, db, request)


@router.put('/sets/{set_id}')
async def update_set(
    set_id: UUID,
    body: SaveLibraryInput,
    request: Request,
    user: User = Depends(current_user),
    db: AsyncSession = request_db,
):
    return await save_command(body, user, db, request, set_id)


@router.delete('/sets/{set_id}', status_code=204)
async def delete_set(
    set_id: UUID,
    body: DeleteLibraryInput,
    request: Request,
    user: User = Depends(current_user),
    db: AsyncSession = request_db,
):
    await recheck(request, db, user.id)
    payload = body.model_dump(mode='json')
    operation = 'delete:' + str(set_id)
    if await replay(db, user.id, body.client_request_id, operation, payload):
        return
    row = await owned_set(db, user.id, set_id, lock=True)
    if row.revision != body.expected_revision:
        raise HTTPException(409, 'Bộ role vừa được sửa; tải lại trước khi xóa')
    row.deleted_at = now_utc()
    row.name = 'Đã xóa'
    row.description = ''
    row.role_count = 0
    row.total_quantity = 0
    await db.execute(delete(UserRoleSetRevision).where(UserRoleSetRevision.set_id == set_id))
    receipt(db, user.id, body.client_request_id, operation, payload, {'deleted': True})
    await db.commit()


@router.post('/icons', status_code=201)
async def upload_icon(
    request: Request, user: User = Depends(current_user), db: AsyncSession = request_db
):
    actor = user.id
    mime = request.headers.get('content-type', '').split(';')[0].lower()
    if mime not in ACCEPTED_FORMATS:
        raise HTTPException(415, 'Chọn ảnh PNG, WebP hoặc JPEG tĩnh')
    await db.close()
    async with upload_slot():
        raw = await read_bounded(request, MAX_UPLOAD_BYTES)
        image, width, height = await run_in_threadpool(normalize_icon, raw, mime)
        if len(image) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, 'Ảnh sau xử lý vượt 1 MiB')
        await recheck(request, db, actor)
        icon_id = await store_icon(db, actor, image, width, height)
        await db.commit()
        return {
            'id': str(icon_id),
            'width': width,
            'height': height,
            'url': f'/api/role-library/icons/{icon_id}',
        }


@router.get('/icons/{icon_id}')
async def get_icon(
    icon_id: UUID, user: User = Depends(current_user), db: AsyncSession = request_db
):
    row = await db.scalar(
        select(UserRoleIcon).where(
            UserRoleIcon.id == icon_id, UserRoleIcon.owner_user_id == user.id
        )
    )
    if row is None:
        raise HTTPException(404, 'Không tìm thấy icon')
    return Response(
        row.image_bytes,
        media_type='image/png',
        headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'},
    )


def preview_result(stage, document, images):
    thumbnails = {}
    for key, value in images.items():
        with Image.open(BytesIO(value[0])) as picture:
            picture.thumbnail((64, 64), Image.Resampling.NEAREST)
            output = BytesIO()
            picture.save(output, format='PNG', optimize=True)
            thumbnails[key] = (
                'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode()
            )
    return {
        'id': str(stage.id),
        'expires_at': stage.expires_at.isoformat(),
        'document': document,
        'role_count': len(document['roles']),
        'icon_count': len(images),
        'icon_bytes': sum(len(i[0]) for i in images.values()),
        'thumbnails': thumbnails,
        'warnings': [],
    }


@router.post('/imports/preview', status_code=201)
async def preview(
    request: Request, user: User = Depends(current_user), db: AsyncSession = request_db
):
    actor = user.id
    mime = request.headers.get('content-type', '').split(';')[0].lower()
    if mime not in ('application/json', 'application/zip'):
        raise HTTPException(415, 'Chọn JSON hoặc ZIP')
    await db.close()
    async with upload_slot():
        raw = await read_bounded(request, MAX_ZIP if mime == 'application/zip' else MAX_JSON)
        document, images = await run_in_threadpool(parse_file, raw, mime)
        await recheck(request, db, actor)
        # A short global DB lock bounds persisted stages across workers/instances.
        await db.execute(text('SELECT pg_advisory_xact_lock(1782443911)'))
        await db.execute(delete(UserRoleImport).where(UserRoleImport.expires_at <= now_utc()))
        await db.execute(delete(UserRoleImport).where(UserRoleImport.owner_user_id == actor))
        used = await db.scalar(
            select(func.coalesce(func.sum(func.octet_length(UserRoleImport.upload_bytes)), 0))
        )
        if used + len(raw) > 256 * 1024 * 1024:
            raise HTTPException(429, 'Bộ nhớ xem trước đang đầy; thử lại sau')
        stage = UserRoleImport(
            id=uuid4(),
            owner_user_id=actor,
            content_type=mime,
            upload_bytes=raw,
            expires_at=now_utc() + timedelta(minutes=15),
        )
        db.add(stage)
        await db.commit()
        return await run_in_threadpool(preview_result, stage, document, images)


@router.get('/imports/{stage_id}')
async def get_preview(
    stage_id: UUID, user: User = Depends(current_user), db: AsyncSession = request_db
):
    async with upload_slot():
        stage = await db.scalar(
            select(UserRoleImport).where(
                UserRoleImport.id == stage_id,
                UserRoleImport.owner_user_id == user.id,
                UserRoleImport.expires_at > now_utc(),
            )
        )
        if stage is None:
            raise HTTPException(404, 'Bản xem trước đã hết hạn; chọn lại tệp')
        raw, mime = stage.upload_bytes, stage.content_type
        await db.close()
        document, images = await run_in_threadpool(parse_file, raw, mime)
        return await run_in_threadpool(preview_result, stage, document, images)


@router.post('/imports/{stage_id}/commit')
async def commit_import(
    stage_id: UUID,
    body: CommitImportInput,
    request: Request,
    user: User = Depends(current_user),
    db: AsyncSession = request_db,
):
    actor, payload = user.id, body.model_dump(mode='json')
    operation = 'import:' + str(stage_id)
    previous = await replay(db, actor, body.client_request_id, operation, payload)
    if previous:
        return await detail(db, actor, UUID(previous['id']), previous['revision'])
    async with upload_slot():
        stage = await db.scalar(
            select(UserRoleImport).where(
                UserRoleImport.id == stage_id,
                UserRoleImport.owner_user_id == actor,
                UserRoleImport.expires_at > now_utc(),
            )
        )
        if stage is None:
            raise HTTPException(404, 'Bản xem trước đã hết hạn; chọn lại tệp')
        raw, mime = stage.upload_bytes, stage.content_type
        await db.close()
        document, images = await run_in_threadpool(parse_file, raw, mime)
        await recheck(request, db, actor)
        previous = await replay(db, actor, body.client_request_id, operation, payload)
        if previous:
            return await detail(db, actor, UUID(previous['id']), previous['revision'])
        fresh = await db.scalar(
            select(UserRoleImport.id)
            .where(
                UserRoleImport.id == stage_id,
                UserRoleImport.owner_user_id == actor,
                UserRoleImport.expires_at > now_utc(),
            )
            .with_for_update()
        )
        if fresh is None:
            raise HTTPException(409, 'Bản xem trước đã đổi hoặc hết hạn; chọn lại tệp')
        ids = {}
        for key, (image, width, height) in images.items():
            ids[key] = str(await store_icon(db, actor, image, width, height))
        for role in document['roles']:
            key = role.pop('asset_key', None)
            if key:
                role['icon_id'] = ids[key]
        document['name'] = body.name
        result = await save_document(db, actor, document, body.target_id, body.expected_revision)
        receipt(
            db,
            actor,
            body.client_request_id,
            operation,
            payload,
            {'id': result['id'], 'revision': result['revision']},
        )
        await db.execute(
            delete(UserRoleImport).where(
                UserRoleImport.id == fresh, UserRoleImport.owner_user_id == actor
            )
        )
        await db.commit()
        return result


@router.get('/sets/{set_id}/export')
async def export(
    set_id: UUID,
    format: str = Query('zip', pattern='^(zip|json)$'),
    revision: int | None = Query(None, ge=1, le=MAX_REVISION),
    allow_fallback: bool = False,
    user: User = Depends(current_user),
    db: AsyncSession = request_db,
):
    async with upload_slot():
        document = (await detail(db, user.id, set_id, revision))['document']
        rows = await icon_rows(db, user.id, document)
        images = {str(row.id): row for row in rows}
        await db.close()
        value = await run_in_threadpool(
            export_file, document, images, zip_format=format == 'zip', allow_fallback=allow_fallback
        )
        return Response(
            value,
            media_type='application/zip' if format == 'zip' else 'application/json',
            headers={
                'Content-Disposition': f'attachment; filename="roles.{format}"',
                'Cache-Control': 'private, no-store',
                'X-Content-Type-Options': 'nosniff',
            },
        )
