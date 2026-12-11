"""Library boundaries, portable roundtrips and atomic, independent room copies."""

import asyncio
from io import BytesIO
import json
from uuid import UUID, uuid4
import zipfile

import httpx
from PIL import Image
import pytest
from fastapi import HTTPException
from sqlalchemy import select, delete, func

from app.main import app
from app.db.models import Room, User, UserRoleSetRevision, UserRoleIcon, UserRoleSet
from app.db.session import session_factory
from app.role_catalog import catalog_document
from app.role_library_schema import LibraryDocument
from app.role_library_files import parse_file, export_file
from app.role_assets import ROLE_ICONS

ORIGIN = {'Origin': 'http://localhost:5173'}


def test_published_catalog_and_portable_validation():
    doc = LibraryDocument.model_validate(catalog_document()).model_dump(mode='json')
    assert len(doc['roles']) == 24
    assert [
        sum(r['faction_label'] == f for r in doc['roles']) for f in ('Làng', 'Sói', 'Trung lập')
    ] == [14, 6, 4]
    assert all(r['quantity'] == 0 and len(r['description']) > 200 for r in doc['roles'])
    assert len({r['icon_key'] for r in doc['roles']}) == 24
    assert len(ROLE_ICONS) == 27
    portable = export_file(doc, {}, zip_format=False)
    parsed, assets = parse_file(portable, 'application/json')
    assert parsed == doc and not assets
    bad = json.loads(portable)
    bad['roles'][0]['host_contact'].pop('when_dead')
    with pytest.raises(HTTPException, match='Role #1'):
        parse_file(json.dumps(bad).encode(), 'application/json')
    with pytest.raises(HTTPException):
        parse_file(b'{"format":"werewolf.roles","format":"x"}', 'application/json')
    archive = BytesIO()
    with zipfile.ZipFile(archive, 'w') as z:
        z.writestr('roles.json', portable)
        z.writestr('../evil.png', b'x')
    with pytest.raises(HTTPException):
        parse_file(archive.getvalue(), 'application/zip')
    bad = json.loads(portable)
    bad['schema_version'] = 2
    with pytest.raises(HTTPException):
        parse_file(json.dumps(bad).encode(), 'application/json')


def test_personal_ownership_revisions_import_and_room_copy():
    async def run():
        users = []
        rooms = []
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url='http://test', headers=ORIGIN
            ) as a,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url='http://test', headers=ORIGIN
            ) as b,
        ):
            try:
                for client, name in [(a, 'Chủ bộ'), (b, 'Người khác')]:
                    response = await client.post('/api/auth/guest', json={'display_name': name})
                    assert response.status_code == 200, response.text
                    users.append(UUID(response.json()['id']))
                assert (await a.get('/api/rooms/mine')).json() == []
                doc = catalog_document()
                doc['name'] = 'Bộ thử trước phòng'
                token = str(uuid4())
                body = {'document': doc, 'client_request_id': token}
                response = await a.post('/api/role-library/sets', json=body)
                assert response.status_code == 201, response.text
                saved = response.json()
                sid = saved['id']
                base = '/api/role-library/sets/' + sid
                assert (await a.post('/api/role-library/sets', json=body)).json()['id'] == sid
                assert (await a.get('/api/role-library/sets')).json()['count'] == 1
                assert (await b.get(base)).status_code == 404
                assert (await b.put(base, json={**body, 'expected_revision': 1})).status_code == 404
                # Create an icon outside any room, normalize and enforce owner on GET.
                raw = BytesIO()
                Image.new('RGBA', (32, 32), (40, 90, 180, 255)).save(raw, format='PNG')
                upload = await a.post(
                    '/api/role-library/icons',
                    content=raw.getvalue(),
                    headers={'Content-Type': 'image/png'},
                )
                assert upload.status_code == 201, upload.text
                icon = upload.json()['id']
                url = upload.json()['url']
                assert (await a.get(url)).headers['cache-control'] == 'private, no-store'
                assert (await b.get(url)).status_code == 404
                doc['roles'][0].update(icon_key='upload', icon_id=icon, quantity=2)
                doc['distribution_preferences'] = {
                    'mode': 'draft',
                    'candidate_keys': [doc['roles'][0]['key']],
                }
                response = await a.put(
                    base,
                    json={
                        'document': doc,
                        'expected_revision': 1,
                        'client_request_id': str(uuid4()),
                    },
                )
                assert response.status_code == 200, response.text
                assert response.json()['revision'] == 2
                assert (
                    await a.put(
                        base,
                        json={
                            'document': doc,
                            'expected_revision': 1,
                            'client_request_id': str(uuid4()),
                        },
                    )
                ).status_code == 409
                wrong = await b.post(
                    '/api/role-library/sets',
                    json={'document': doc, 'client_request_id': str(uuid4())},
                )
                assert wrong.status_code == 422
                assert (await a.get(base + '/export?format=json')).status_code == 409
                exported = await a.get(base + '/export?format=zip&revision=2')
                assert exported.status_code == 200, exported.text
                assert icon.encode() not in exported.content
                preview = await b.post(
                    '/api/role-library/imports/preview',
                    content=exported.content,
                    headers={'Content-Type': 'application/zip'},
                )
                assert preview.status_code == 201, preview.text
                stage = preview.json()['id']
                assert (await b.get('/api/role-library/sets')).json()['count'] == 0
                commit = {'name': 'Bản nhập', 'client_request_id': str(uuid4())}
                imported = await b.post(
                    '/api/role-library/imports/' + stage + '/commit', json=commit
                )
                assert imported.status_code == 200, imported.text
                assert (
                    await b.post('/api/role-library/imports/' + stage + '/commit', json=commit)
                ).json()['id'] == imported.json()['id']
                new_icon = imported.json()['document']['roles'][0]['icon_id']
                assert new_icon != icon
                # Source scope is independent and copying is one idempotent command.
                source = {'kind': 'saved', 'id': sid, 'revision': '2'}
                create = {
                    'name': 'Ván thư viện',
                    'seat_limit': 2,
                    'role_source': source,
                    'client_request_id': str(uuid4()),
                }
                response = await a.post('/api/rooms', json=create)
                assert response.status_code == 201, response.text
                rid = response.json()['id']
                rooms.append(UUID(rid))
                rbase = '/api/rooms/' + rid
                assert (await a.post('/api/rooms', json=create)).json()['id'] == rid
                catalog = (await a.get(rbase + '/role-catalog')).json()
                assert len(catalog['roles']) == 24, catalog
                assert catalog['catalog_version'] == 1
                assert catalog['distribution_preferences']['mode'] == 'draft'
                copied = next(r for r in catalog['roles'] if r['name'] == 'Dân làng')
                assert copied['icon_id'] != icon
                assert (await a.get(rbase + '/icons/' + copied['icon_id'])).status_code == 200
                assert (
                    await a.post(
                        rbase + '/chat/messages',
                        json={
                            'channel': 'common',
                            'text': 'Chat không sửa catalog',
                            'client_request_id': str(uuid4()),
                        },
                    )
                ).status_code == 200
                assert (await a.get(rbase + '/role-catalog')).json()['catalog_version'] == 1
                room_copy = await a.post(
                    rbase + '/role-library/save',
                    json={
                        'name': 'Từ sảnh',
                        'expected_catalog_version': 1,
                        'client_request_id': str(uuid4()),
                    },
                )
                assert room_copy.status_code == 201, room_copy.text
                portable_copy = await a.get(
                    '/api/role-library/sets/'
                    + room_copy.json()['id']
                    + '/export?format=json&allow_fallback=true'
                )
                assert portable_copy.status_code == 200
                assert all(role['id'] not in portable_copy.text for role in catalog['roles'])
                quantity = await a.patch(
                    rbase + '/roles/' + copied['id'] + '/quantity', json={'quantity': 1}
                )
                assert quantity.status_code == 200
                apply = {
                    'source': {'kind': 'builtin', 'id': 'starter4', 'revision': '2026.12.1'},
                    'mode': 'replace',
                    'expected_catalog_version': 1,
                    'client_request_id': str(uuid4()),
                }
                assert (await a.post(rbase + '/role-library/apply', json=apply)).status_code == 409
                apply['expected_catalog_version'] = 2
                response = await a.post(rbase + '/role-library/apply', json=apply)
                assert response.status_code == 200, response.text
                assert len(response.json()['roles']) == 4
                assert (await a.post(rbase + '/role-library/apply', json=apply)).json()[
                    'catalog_version'
                ] == 3
                # New mutations recheck the current room phase and host. A lost
                # ACK can still replay its already committed result after locking.
                for status in ['drafting', 'assigned', 'playing', 'finished', 'cancelled']:
                    async with session_factory()() as db:
                        room = await db.get(Room, UUID(rid))
                        room.status = status
                        await db.commit()
                    fresh = {
                        **apply,
                        'expected_catalog_version': 3,
                        'client_request_id': str(uuid4()),
                    }
                    assert (
                        await a.post(rbase + '/role-library/apply', json=fresh)
                    ).status_code == 409
                    assert (
                        await a.post(
                            rbase + '/role-library/save',
                            json={
                                'name': 'Không lưu ván khóa',
                                'expected_catalog_version': 3,
                                'client_request_id': str(uuid4()),
                            },
                        )
                    ).status_code == 409
                    assert (
                        await a.post(rbase + '/role-library/apply', json=apply)
                    ).status_code == 200
                async with session_factory()() as db:
                    room = await db.get(Room, UUID(rid))
                    room.status = 'open'
                    await db.commit()
                assert (
                    await b.post(
                        rbase + '/role-library/apply',
                        json={
                            **apply,
                            'expected_catalog_version': 3,
                            'client_request_id': str(uuid4()),
                        },
                    )
                ).status_code == 403
                assert (await a.get(rbase + '/role-catalog')).json()['catalog_version'] == 3
                # Deleting the source does not touch room icons or copied catalog.
                assert (
                    await a.request(
                        'DELETE',
                        base,
                        json={'expected_revision': 2, 'client_request_id': str(uuid4())},
                    )
                ).status_code == 204
                assert (await a.get(base)).status_code == 404
                assert (await a.get(rbase + '/icons/' + copied['icon_id'])).status_code == 200
                assert (
                    await a.post('/api/rooms', json={**create, 'name': 'Lặp lại'})
                ).status_code == 409
                # Failure before/inside copy cannot leave an active room for another user.
                fail = await b.post(
                    '/api/rooms',
                    json={
                        'name': 'Không tạo được',
                        'seat_limit': 2,
                        'role_source': source,
                        'client_request_id': str(uuid4()),
                    },
                )
                assert fail.status_code == 404 and (await b.get('/api/rooms/mine')).json() == []
            finally:
                async with session_factory()() as db:
                    for rid in rooms:
                        await db.execute(delete(Room).where(Room.id == rid))
                    for uid in users:
                        await db.execute(delete(User).where(User.id == uid))
                    await db.commit()

    asyncio.run(run())
