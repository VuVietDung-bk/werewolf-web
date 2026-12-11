"""Failure atomicity, bounded history/storage and permission rechecks."""

import asyncio
from datetime import timedelta
from io import BytesIO
import json
import threading
from uuid import UUID, uuid4
import zipfile

import httpx
from PIL import Image
import pytest
from fastapi import HTTPException
from sqlalchemy import select, delete, func, event

from app.main import app
from app.auth import now_utc
from app.db.models import User, Room, UserRoleSetRevision, UserRoleIcon, UserRoleSet, UserRoleImport
from app.db.session import session_factory
from app.role_catalog import catalog_document
from app.role_library_files import parse_file, export_file
from app.role_library_maintenance import maintain
from app import role_library as routes
from app import room_role_library as room_routes

ORIGIN = {'Origin': 'http://localhost:5173'}


def test_bad_portable_files_are_rejected_without_coercing_permissions():
    raw = export_file(catalog_document(), {}, zip_format=False)
    data = json.loads(raw)
    for mutate in [
        lambda d: d['roles'][0].update(icon_id=str(uuid4())),
        lambda d: d['roles'][0]['host_contact'].update(can_initiate='false'),
        lambda d: d['roles'].append(d['roles'][0]),
        lambda d: d['roles'][0].update(icon={'kind': 'builtin', 'key': 'unknown'}),
        lambda d: d['distribution_preferences'].update(candidate_keys=['not-present']),
        lambda d: d.update(schema_version=True),
    ]:
        value = json.loads(raw)
        mutate(value)
        with pytest.raises(HTTPException):
            parse_file(json.dumps(value).encode(), 'application/json')
    for name, mode in [('/evil.png', 0), ('assets/link.png', 0o120777), ('assets/extra.zip', 0)]:
        out = BytesIO()
        with zipfile.ZipFile(out, 'w') as archive:
            archive.writestr('roles.json', raw)
            entry = zipfile.ZipInfo(name)
            entry.external_attr = mode << 16
            archive.writestr(entry, b'bad')
        with pytest.raises(HTTPException):
            parse_file(out.getvalue(), 'application/zip')
    # An entry explosion is rejected from EOCD before building ZipInfo objects.
    out = BytesIO()
    with zipfile.ZipFile(out, 'w') as archive:
        for index in range(102):
            archive.writestr(str(index), b'')
    with pytest.raises(HTTPException):
        parse_file(out.getvalue(), 'application/zip')
    with pytest.raises(HTTPException):
        parse_file(b'x' * (1024 * 1024 + 1), 'application/json')


def test_quota_pagination_revisions_receipts_and_independent_gc():
    async def run():
        uid = None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url='http://test', headers=ORIGIN
        ) as client:
            try:
                uid = UUID(
                    (await client.post('/api/auth/guest', json={'display_name': 'Kho lớn'})).json()[
                        'id'
                    ]
                )
                doc = catalog_document('starter4')
                doc['roles'] = doc['roles'][:1]
                ids = []
                for index in range(50):
                    doc['name'] = f'Bộ {index:02}'
                    result = await client.post(
                        '/api/role-library/sets',
                        json={'document': doc, 'client_request_id': str(uuid4())},
                    )
                    assert result.status_code == 201, result.text
                    ids.append(result.json()['id'])
                assert (
                    await client.post(
                        '/api/role-library/sets',
                        json={'document': doc, 'client_request_id': str(uuid4())},
                    )
                ).status_code == 413
                cursor = None
                seen = []
                sizes = []
                while True:
                    result = (
                        await client.get(
                            '/api/role-library/sets', params={'cursor': cursor} if cursor else {}
                        )
                    ).json()
                    sizes.append(len(result['items']))
                    seen.extend(row['id'] for row in result['items'])
                    cursor = result['next_cursor']
                    if cursor is None:
                        break
                assert sizes == [20, 20, 10] and len(set(seen)) == 50
                statements = []
                engine = session_factory().kw['bind'].sync_engine

                def capture(*args):
                    statements.append(args[2])

                event.listen(engine, 'before_cursor_execute', capture)
                try:
                    assert (
                        len((await client.get('/api/role-library/sets?q=49')).json()['items']) == 1
                    )
                finally:
                    event.remove(engine, 'before_cursor_execute', capture)
                assert len(statements) == 4, statements
                assert all('user_role_set_revisions' not in statement for statement in statements)
                assert (
                    await client.get('/api/role-library/sets?cursor=invalid')
                ).status_code == 422
                sid = ids[0]
                base = '/api/role-library/sets/' + sid
                for version in range(1, 13):
                    doc['description'] = f'Phiên bản {version+1}'
                    result = await client.put(
                        base,
                        json={
                            'document': doc,
                            'expected_revision': version,
                            'client_request_id': str(uuid4()),
                        },
                    )
                    assert result.status_code == 200, result.text
                async with session_factory()() as db:
                    assert (
                        await db.scalar(
                            select(func.count())
                            .select_from(UserRoleSetRevision)
                            .where(UserRoleSetRevision.set_id == UUID(sid))
                        )
                        == 10
                    )
                assert (await client.get(base + '?revision=1')).status_code == 409
                body = {'document': doc, 'expected_revision': 13, 'client_request_id': str(uuid4())}
                first, second = await asyncio.gather(
                    client.put(base, json=body), client.put(base, json=body)
                )
                assert (
                    first.status_code == second.status_code == 200
                    and first.json()['revision'] == second.json()['revision'] == 14
                )
                changed = {**body, 'document': {**doc, 'name': 'Nội dung khác'}}
                assert (await client.put(base, json=changed)).status_code == 409
                # Old orphan upload is collected, referenced revision image is retained.
                async with session_factory()() as db:
                    keep = UserRoleIcon(
                        owner_user_id=uid,
                        checksum='a' * 64,
                        image_bytes=b'kept',
                        width=1,
                        height=1,
                        created_at=now_utc() - timedelta(days=8),
                    )
                    orphan = UserRoleIcon(
                        owner_user_id=uid,
                        checksum='b' * 64,
                        image_bytes=b'orphan',
                        width=1,
                        height=1,
                        created_at=now_utc() - timedelta(days=8),
                    )
                    db.add_all([keep, orphan])
                    await db.flush()
                    keep_id, orphan_id = keep.id, orphan.id
                    saved = await db.get(UserRoleSetRevision, (UUID(sid), 14))
                    value = json.loads(json.dumps(saved.document))
                    value['roles'][0].update(icon_key='upload', icon_id=str(keep_id))
                    saved.document = value
                    stage = UserRoleImport(
                        owner_user_id=uid,
                        content_type='application/json',
                        upload_bytes=b'{}',
                        expires_at=now_utc() - timedelta(seconds=1),
                    )
                    db.add(stage)
                    await db.commit()
                    preview = await maintain(db, apply=False)
                    assert preview['unreferenced_icons'] >= 1
                    assert await db.get(UserRoleIcon, orphan_id)
                    await maintain(db, apply=True)
                    assert await db.get(UserRoleIcon, keep_id)
                    assert await db.get(UserRoleIcon, orphan_id) is None
                # Deleting a set releases its slot but cannot reuse an acknowledged ID.
                delete_body = {'expected_revision': 14, 'client_request_id': str(uuid4())}
                assert (await client.request('DELETE', base, json=delete_body)).status_code == 204
                assert (await client.request('DELETE', base, json=delete_body)).status_code == 204
                assert (await client.put(base, json=body)).status_code == 404
                assert (
                    await client.post(
                        '/api/role-library/sets',
                        json={'document': doc, 'client_request_id': str(uuid4())},
                    )
                ).status_code == 201
            finally:
                if uid:
                    async with session_factory()() as db:
                        await db.execute(delete(User).where(User.id == uid))
                        await db.commit()

    asyncio.run(run())


def test_upload_rechecks_revoked_session_and_releases_admission(monkeypatch):
    entered, release = threading.Event(), threading.Event()
    original = routes.normalize_icon

    def delayed(raw, mime):
        entered.set()
        assert release.wait(10)
        return original(raw, mime)

    monkeypatch.setattr(routes, 'normalize_icon', delayed)

    async def run():
        uid = None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url='http://test', headers=ORIGIN
        ) as client:
            try:
                uid = UUID(
                    (
                        await client.post('/api/auth/guest', json={'display_name': 'Phiên tải'})
                    ).json()['id']
                )
                image = BytesIO()
                Image.new('RGBA', (32, 32), 'red').save(image, format='PNG')
                upload = asyncio.create_task(
                    client.post(
                        '/api/role-library/icons',
                        content=image.getvalue(),
                        headers={'Content-Type': 'image/png'},
                    )
                )
                assert await asyncio.to_thread(entered.wait, 5)
                assert session_factory().kw['bind'].pool.checkedout() == 0
                assert routes.file_jobs_in_progress() == 1
                other = await client.post(
                    '/api/role-library/icons',
                    content=image.getvalue(),
                    headers={'Content-Type': 'image/png'},
                )
                assert other.status_code == 429
                assert (await client.post('/api/auth/logout')).status_code == 204
                release.set()
                response = await upload
                assert response.status_code == 401, response.text
                async with session_factory()() as db:
                    assert (
                        await db.scalar(
                            select(func.count())
                            .select_from(UserRoleIcon)
                            .where(UserRoleIcon.owner_user_id == uid)
                        )
                        == 0
                    )
                assert routes.file_jobs_in_progress() == 0
            finally:
                release.set()
                if uid:
                    async with session_factory()() as db:
                        await db.execute(delete(User).where(User.id == uid))
                        await db.commit()

    asyncio.run(run())


def test_create_copy_failure_rolls_back_entire_room_and_user_can_retry(monkeypatch):
    original = room_routes.apply_document

    async def fail_after_copy(*args, **kwargs):
        await original(*args, **kwargs)
        raise HTTPException(413, 'Mô phỏng lỗi sau khi copy')

    async def run():
        uid = rid = None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url='http://test', headers=ORIGIN
        ) as client:
            try:
                uid = UUID(
                    (
                        await client.post('/api/auth/guest', json={'display_name': 'Rollback'})
                    ).json()['id']
                )
                body = {
                    'name': 'Copy nguyên tử',
                    'seat_limit': 2,
                    'role_source': {'kind': 'builtin', 'id': 'core24', 'revision': '2026.12.1'},
                    'client_request_id': str(uuid4()),
                }
                monkeypatch.setattr(room_routes, 'apply_document', fail_after_copy)
                assert (await client.post('/api/rooms', json=body)).status_code == 413
                assert (await client.get('/api/rooms/mine')).json() == []
                monkeypatch.setattr(room_routes, 'apply_document', original)
                response = await client.post('/api/rooms', json=body)
                assert response.status_code == 201, response.text
                rid = UUID(response.json()['id'])
                assert (
                    len((await client.get(f'/api/rooms/{rid}/role-catalog')).json()['roles']) == 24
                )
            finally:
                async with session_factory()() as db:
                    if rid:
                        await db.execute(delete(Room).where(Room.id == rid))
                    if uid:
                        await db.execute(delete(User).where(User.id == uid))
                    await db.commit()

    asyncio.run(run())


def test_import_storage_failure_is_atomic_and_retry_uses_same_stage(monkeypatch):
    import hashlib
    from types import SimpleNamespace
    from app import role_library_store as store

    assert store.MAX_PERSONAL_BYTES == 64 * 1024 * 1024
    images = {}
    doc = catalog_document('starter4')
    doc['roles'] = doc['roles'][:2]
    for role, color in zip(doc['roles'], ['red', 'blue']):
        output = BytesIO()
        Image.new('RGBA', (32, 32), color).save(output, format='PNG')
        value = output.getvalue()
        key = str(uuid4())
        images[key] = SimpleNamespace(checksum=hashlib.sha256(value).hexdigest(), image_bytes=value)
        role.update(icon_key='upload', icon_id=key)
    portable = export_file(doc, images, zip_format=True)

    async def run():
        uid = None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url='http://test', headers=ORIGIN
        ) as client:
            try:
                uid = UUID(
                    (
                        await client.post('/api/auth/guest', json={'display_name': 'Quota nhập'})
                    ).json()['id']
                )
                preview = await client.post(
                    '/api/role-library/imports/preview',
                    content=portable,
                    headers={'Content-Type': 'application/zip'},
                )
                assert preview.status_code == 201, preview.text
                stage = preview.json()['id']
                body = {'name': 'Bộ nguyên tử', 'client_request_id': str(uuid4())}
                monkeypatch.setattr(store, 'MAX_PERSONAL_BYTES', preview.json()['icon_bytes'] - 1)
                result = await client.post(f'/api/role-library/imports/{stage}/commit', json=body)
                assert result.status_code == 413, result.text
                async with session_factory()() as db:
                    assert (
                        await db.scalar(
                            select(func.count())
                            .select_from(UserRoleIcon)
                            .where(UserRoleIcon.owner_user_id == uid)
                        )
                        == 0
                    )
                    assert (
                        await db.scalar(
                            select(func.count())
                            .select_from(UserRoleSet)
                            .where(UserRoleSet.owner_user_id == uid)
                        )
                        == 0
                    )
                    assert await db.get(UserRoleImport, UUID(stage))
                monkeypatch.setattr(store, 'MAX_PERSONAL_BYTES', 64 * 1024 * 1024)
                result = await client.post(f'/api/role-library/imports/{stage}/commit', json=body)
                assert result.status_code == 200, result.text
                assert len(result.json()['document']['roles']) == 2
            finally:
                if uid:
                    async with session_factory()() as db:
                        await db.execute(delete(User).where(User.id == uid))
                        await db.commit()

    asyncio.run(run())


def test_invalid_unicode_null_and_oversized_library_body_return_client_errors():
    async def run():
        uid = None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url='http://test', headers=ORIGIN
        ) as client:
            try:
                for value in ['bad\x00name', 'bad\ud800name']:
                    response = await client.post(
                        '/api/auth/guest',
                        content=json.dumps({'display_name': value}, ensure_ascii=True),
                        headers={'Content-Type': 'application/json'},
                    )
                    assert response.status_code == 422, response.text
                    assert all('input' not in error for error in response.json()['detail'])
                uid = UUID(
                    (
                        await client.post('/api/auth/guest', json={'display_name': 'Văn bản RLA'})
                    ).json()['id']
                )
                for value in ['bad\x00text', 'bad\ud800text']:
                    doc = catalog_document()
                    doc['roles'][0]['description'] = value
                    body = {'document': doc, 'client_request_id': str(uuid4())}
                    response = await client.post(
                        '/api/role-library/sets',
                        content=json.dumps(body, ensure_ascii=True),
                        headers={'Content-Type': 'application/json'},
                    )
                    assert response.status_code == 422, response.text
                    portable = json.loads(export_file(catalog_document(), {}, zip_format=False))
                    portable['roles'][0]['name'] = value
                    result = await client.post(
                        '/api/role-library/imports/preview',
                        content=json.dumps(portable, ensure_ascii=True),
                        headers={'Content-Type': 'application/json'},
                    )
                    assert result.status_code == 422, result.text
                response = await client.post(
                    '/api/role-library/sets',
                    content=b' ' * (2 * 1024 * 1024 + 1),
                    headers={'Content-Type': 'application/json'},
                )
                assert response.status_code == 413

                async def chunks():
                    for _ in range(3):
                        yield b' ' * 1024 * 1024

                response = await client.post(
                    '/api/role-library/sets',
                    content=chunks(),
                    headers={'Content-Type': 'application/json'},
                )
                assert response.status_code == 413, response.text
                assert (await client.get('/api/role-library/sets')).json()['count'] == 0
            finally:
                if uid:
                    async with session_factory()() as db:
                        await db.execute(delete(User).where(User.id == uid))
                        await db.commit()

    asyncio.run(run())


def test_receipts_are_owner_scoped_and_revision_search_inputs_are_bounded():
    async def run():
        users = []
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url='http://test', headers=ORIGIN
            ) as a,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url='http://test', headers=ORIGIN
            ) as b,
        ):
            try:
                for client in [a, b]:
                    users.append(
                        UUID(
                            (
                                await client.post(
                                    '/api/auth/guest', json={'display_name': 'Xác nhận RLA'}
                                )
                            ).json()['id']
                        )
                    )
                body = {'document': catalog_document(), 'client_request_id': str(uuid4())}
                saved = await a.post('/api/role-library/sets', json=body)
                assert saved.status_code == 201, saved.text
                sid = saved.json()['id']
                nonce = body['client_request_id']
                path = '/api/role-library/operations/' + nonce
                status = await a.get(path)
                assert status.status_code == 200, status.text
                assert status.json()['result'] == {'id': sid, 'revision': 1}
                assert (await b.get(path)).status_code == 404
                assert (
                    await a.get('/api/role-library/sets/' + sid + '?revision=999999999999999999999')
                ).status_code == 422
                assert (await a.get('/api/role-library/sets?q=%00')).status_code == 422
                assert (
                    await a.get('/api/role-library/sets', params={'q': 'x' * 121})
                ).status_code == 422
                assert (
                    await a.put(
                        '/api/role-library/sets/' + sid,
                        json={**body, 'expected_revision': 99999999999999999999},
                    )
                ).status_code == 422
                bad = catalog_document()
                bad['roles'] = [
                    {
                        **bad['roles'][0],
                        'key': f'r-{index}',
                        'name': f'Role {index}',
                        'description': '🌙' * 4000,
                    }
                    for index in range(100)
                ]
                result = await a.post(
                    '/api/role-library/sets',
                    json={'document': bad, 'client_request_id': str(uuid4())},
                )
                assert result.status_code == 413, result.text
            finally:
                async with session_factory()() as db:
                    for uid in users:
                        await db.execute(delete(User).where(User.id == uid))
                    await db.commit()

    asyncio.run(run())


@pytest.mark.parametrize('change', ['target-edited', 'stage-expired', 'logged-out'])
def test_import_rechecks_changes_after_decode_without_partial_icon_or_revision(monkeypatch, change):
    entered, release = threading.Event(), threading.Event()
    original = routes.parse_file

    def delayed(raw, mime):
        entered.set()
        assert release.wait(10)
        return original(raw, mime)

    async def run():
        uid = None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url='http://test', headers=ORIGIN
        ) as client:
            try:
                uid = UUID(
                    (
                        await client.post(
                            '/api/auth/guest', json={'display_name': 'Kiểm tra commit'}
                        )
                    ).json()['id']
                )
                doc = catalog_document('starter4')
                saved = (
                    await client.post(
                        '/api/role-library/sets',
                        json={'document': doc, 'client_request_id': str(uuid4())},
                    )
                ).json()
                path = '/api/role-library/sets/' + saved['id']
                portable = export_file(doc, {}, zip_format=False)
                stage = (
                    await client.post(
                        '/api/role-library/imports/preview',
                        content=portable,
                        headers={'Content-Type': 'application/json'},
                    )
                ).json()['id']
                monkeypatch.setattr(routes, 'parse_file', delayed)
                body = {
                    'name': 'Không được ghi',
                    'target_id': saved['id'],
                    'expected_revision': 1,
                    'client_request_id': str(uuid4()),
                }
                pending = asyncio.create_task(
                    client.post(f'/api/role-library/imports/{stage}/commit', json=body)
                )
                assert await asyncio.to_thread(entered.wait, 5)
                assert session_factory().kw['bind'].pool.checkedout() == 0
                if change == 'target-edited':
                    doc['description'] = 'Bản mới phải được giữ'
                    updated = await client.put(
                        path,
                        json={
                            'document': doc,
                            'expected_revision': 1,
                            'client_request_id': str(uuid4()),
                        },
                    )
                    assert updated.status_code == 200, updated.text
                elif change == 'stage-expired':
                    async with session_factory()() as db:
                        row = await db.get(UserRoleImport, UUID(stage))
                        row.expires_at = now_utc() - timedelta(seconds=1)
                        await db.commit()
                else:
                    assert (await client.post('/api/auth/logout')).status_code == 204
                release.set()
                result = await pending
                assert result.status_code == (401 if change == 'logged-out' else 409), result.text
                async with session_factory()() as db:
                    row = await db.get(UserRoleSet, UUID(saved['id']))
                    assert row.revision == (2 if change == 'target-edited' else 1)
                    latest = await db.get(UserRoleSetRevision, (row.id, row.revision))
                    assert latest.document['name'] != 'Không được ghi'
                    assert (
                        await db.scalar(
                            select(func.count())
                            .select_from(UserRoleIcon)
                            .where(UserRoleIcon.owner_user_id == uid)
                        )
                        == 0
                    )
                    assert await db.get(UserRoleImport, UUID(stage))
            finally:
                release.set()
                if uid:
                    async with session_factory()() as db:
                        await db.execute(delete(User).where(User.id == uid))
                        await db.commit()

    asyncio.run(run())
