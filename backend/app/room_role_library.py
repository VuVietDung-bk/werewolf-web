"""Transactional library-to-room copies. Caller owns account then room lock."""

from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select, func, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import current_user, require_room_host
from app.db.events import append_event
from app.db.models import User, RoleDefinition, RoleSet, RoleIcon
from app.db.session import request_db
from app.roles import locked_host_room, role_data, get_catalog, role_name_key
from app.role_library import library_io_slot, recheck
from app.role_library_schema import (
    ApplyLibraryInput,
    SaveRoomLibraryInput,
    LibraryDocument,
    MAX_REVISION,
)
from app.role_library_store import (
    replay,
    receipt,
    source_document,
    icon_rows,
    fingerprint,
    save_document,
    store_icon,
)

router = APIRouter(prefix='/api/rooms/{room_id}/role-library', tags=['role library'])


async def apply_document(db, room_id, actor, document, *, mode='replace', selected_keys=None):
    document = LibraryDocument.model_validate(document).model_dump(mode='json')
    chosen = document['roles']
    if selected_keys is not None:
        if len(set(selected_keys)) != len(selected_keys) or not set(selected_keys) <= {
            r['key'] for r in chosen
        }:
            raise HTTPException(422, 'Danh sách role chọn không hợp lệ')
        chosen = [r for r in chosen if r['key'] in selected_keys]
    existing = (
        await db.scalars(select(RoleDefinition).where(RoleDefinition.room_id == room_id))
    ).all()
    if len(chosen) + (len(existing) if mode == 'add' else 0) > 100:
        raise HTTPException(413, 'Một phòng tối đa 100 loại role')
    if mode == 'add' and {role_name_key(r.name) for r in existing} & {
        role_name_key(r['name']) for r in chosen
    }:
        raise HTTPException(409, 'Tên role bị trùng trong phòng; đổi tên hoặc chọn thay thế')
    # Count all room icons, including those referenced by historical events.
    images = await icon_rows(db, actor, {**document, 'roles': chosen})
    existing_images = (
        await db.execute(
            select(
                RoleIcon.id,
                func.encode(func.sha256(RoleIcon.image_bytes), 'hex'),
                func.octet_length(RoleIcon.image_bytes),
            ).where(RoleIcon.room_id == room_id)
        )
    ).all()
    hashes = {checksum: str(key) for key, checksum, _ in existing_images}
    new_images = [image for image in images if image.checksum not in hashes]
    if (
        len(existing_images) + len(new_images) > 128
        or sum(size for _, _, size in existing_images)
        + sum(len(image.image_bytes) for image in new_images)
        > 32 * 1024 * 1024
    ):
        raise HTTPException(413, 'Bản sao vượt giới hạn icon phòng (128 ảnh / 32 MiB, gồm lịch sử)')
    for image in new_images:
        icon = RoleIcon(
            id=uuid4(),
            room_id=room_id,
            image_bytes=image.image_bytes,
            width=image.width,
            height=image.height,
        )
        db.add(icon)
        hashes[image.checksum] = str(icon.id)
    copied = {str(image.id): hashes[image.checksum] for image in images}
    if mode == 'replace':
        await db.execute(delete(RoleDefinition).where(RoleDefinition.room_id == room_id))
    keys, public = {}, []
    for data in chosen:
        data = dict(data)
        key = data.pop('key')
        data['icon_id'] = UUID(copied[data['icon_id']]) if data.get('icon_id') else None
        role = RoleDefinition(id=uuid4(), room_id=room_id, **data)
        db.add(role)
        keys[key] = str(role.id)
        public.append(role_data(role))
    role_set = await db.get(RoleSet, room_id)
    if role_set is None:
        role_set = RoleSet(room_id=room_id, catalog_version=0)
        db.add(role_set)
    role_set.catalog_version = (role_set.catalog_version or 0) + 1
    if mode == 'replace':
        role_set.name = document['name']
        preferences = document['distribution_preferences']
        role_set.distribution_preferences = {
            'mode': preferences['mode'],
            'candidate_role_ids': [keys[k] for k in preferences['candidate_keys'] if k in keys],
        }
    await db.flush()
    # Contains the copied public config, never private source IDs/owner/history.
    return {
        'mode': mode,
        'name': role_set.name,
        'roles': public,
        'catalog_version': role_set.catalog_version,
        'distribution_preferences': role_set.distribution_preferences,
        'fingerprint': fingerprint(public),
    }


@router.post('/apply', dependencies=[Depends(library_io_slot, scope='function')])
async def apply(
    room_id: UUID,
    body: ApplyLibraryInput,
    request: Request,
    user: User = Depends(current_user),
    db: AsyncSession = request_db,
):
    await recheck(request, db, user.id)
    payload = {'room_id': str(room_id), **body.model_dump(mode='json')}
    previous = await replay(db, user.id, body.client_request_id, 'room-apply', payload)
    if previous:
        await require_room_host(db, room_id, user.id)
        return await get_catalog(room_id, user, db)
    await locked_host_room(db, room_id, user.id)
    document = await source_document(db, user.id, body.source)
    role_set = await db.get(RoleSet, room_id)
    if (role_set.catalog_version if role_set else 0) != body.expected_catalog_version:
        raise HTTPException(409, 'Danh mục role vừa thay đổi; xem lại khác biệt trước khi áp dụng')
    result = await apply_document(
        db, room_id, user.id, document, mode=body.mode, selected_keys=body.selected_keys
    )
    result['source_version'] = body.source.revision
    await append_event(db, room_id, user.id, 'role_set.applied', 'room', result)
    receipt(db, user.id, body.client_request_id, 'room-apply', payload, {'applied': True})
    await db.commit()
    return await get_catalog(room_id, user, db)


@router.post('/save', status_code=201, dependencies=[Depends(library_io_slot, scope='function')])
async def save_room(
    room_id: UUID,
    body: SaveRoomLibraryInput,
    request: Request,
    user: User = Depends(current_user),
    db: AsyncSession = request_db,
):
    await recheck(request, db, user.id)
    payload = {'room_id': str(room_id), **body.model_dump(mode='json')}
    previous = await replay(db, user.id, body.client_request_id, 'room-save', payload)
    if previous:
        from app.role_library_store import detail

        return await detail(db, user.id, UUID(previous['id']), previous['revision'])
    await locked_host_room(db, room_id, user.id)
    role_set = await db.get(RoleSet, room_id)
    if (role_set.catalog_version if role_set else 0) != body.expected_catalog_version:
        raise HTTPException(409, 'Danh mục role vừa thay đổi; tải lại trước khi lưu')
    roles = (
        await db.scalars(
            select(RoleDefinition)
            .where(RoleDefinition.room_id == room_id)
            .order_by(RoleDefinition.name)
        )
    ).all()
    if len(roles) > 100:
        raise HTTPException(
            413, 'Bộ phòng có hơn100 loại role; giảm còn tối đa100 trước khi lưu về thư viện'
        )
    ids = {r.icon_id for r in roles if r.icon_id}
    icons = (
        (
            await db.scalars(
                select(RoleIcon).where(RoleIcon.room_id == room_id, RoleIcon.id.in_(ids))
            )
        ).all()
        if ids
        else []
    )
    copies = {}
    for icon in icons:
        copies[str(icon.id)] = str(
            await store_icon(db, user.id, icon.image_bytes, icon.width, icon.height)
        )
    document_roles = []
    local_keys = {str(role.id): f'role-{index+1:03}' for index, role in enumerate(roles)}
    for role in roles:
        data = role_data(role)
        data['key'] = local_keys[data.pop('id')]
        if data['icon_id']:
            data['icon_id'] = copies[data['icon_id']]
        document_roles.append(data)
    prefs = role_set.distribution_preferences or {}
    document = {
        'name': body.name,
        'description': body.description,
        'roles': document_roles,
        'distribution_preferences': {
            'mode': prefs.get('mode', 'random'),
            'candidate_keys': [
                local_keys[r] for r in prefs.get('candidate_role_ids', []) if r in local_keys
            ],
        },
    }
    result = await save_document(db, user.id, document)
    receipt(
        db,
        user.id,
        body.client_request_id,
        'room-save',
        payload,
        {'id': result['id'], 'revision': result['revision']},
    )
    await db.commit()
    return result


from pydantic import BaseModel, Field
from typing import Literal


class RoomPreferencesInput(BaseModel):
    mode: Literal['random', 'draft']
    candidate_role_ids: list[UUID] = Field(max_length=100)
    expected_catalog_version: int = Field(ge=0, le=MAX_REVISION)
    client_request_id: UUID


@router.patch('/preferences')
async def preferences(
    room_id: UUID,
    body: RoomPreferencesInput,
    request: Request,
    user: User = Depends(current_user),
    db: AsyncSession = request_db,
):
    await recheck(request, db, user.id)
    payload = {'room_id': str(room_id), **body.model_dump(mode='json')}
    previous = await replay(db, user.id, body.client_request_id, 'room-preferences', payload)
    if previous:
        await require_room_host(db, room_id, user.id)
        return await get_catalog(room_id, user, db)
    await locked_host_room(db, room_id, user.id)
    role_set = await db.get(RoleSet, room_id)
    if role_set.catalog_version != body.expected_catalog_version:
        raise HTTPException(409, 'Danh mục role vừa thay đổi; tải lại trước khi lưu cách phát')
    ids = set(await db.scalars(select(RoleDefinition.id).where(RoleDefinition.room_id == room_id)))
    if (
        len(set(body.candidate_role_ids)) != len(body.candidate_role_ids)
        or not set(body.candidate_role_ids) <= ids
    ):
        raise HTTPException(422, 'Kho ứng viên có role lặp hoặc không thuộc phòng')
    role_set.distribution_preferences = {
        'mode': body.mode,
        'candidate_role_ids': [str(i) for i in body.candidate_role_ids],
    }
    role_set.catalog_version += 1
    await append_event(
        db,
        room_id,
        user.id,
        'role_set.preferences_updated',
        'room',
        {
            'catalog_version': role_set.catalog_version,
            'distribution_preferences': role_set.distribution_preferences,
        },
    )
    receipt(db, user.id, body.client_request_id, 'room-preferences', payload, {'saved': True})
    await db.commit()
    return await get_catalog(room_id, user, db)
