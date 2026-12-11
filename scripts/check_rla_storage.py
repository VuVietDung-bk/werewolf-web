"""Disposable migration/backup/retention rehearsal on the labelled QA Postgres.

Never uses existing UI/regression databases. Drops only names created here.
"""

import asyncio
from datetime import timedelta
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / '.local/ux-evidence/rla/storage'
OUT.mkdir(parents=True, exist_ok=True)
CONTAINER = 'ma-soi-uxr-db'
suffix = str(os.getpid())
source = 'rla_storage_' + suffix
restored = 'rla_restore_' + suffix
created = []
checks = []
LEGACY_USER, LEGACY_ROOM = uuid4(), uuid4()


def command(args, **options):
    return subprocess.run(args, cwd=ROOT, check=True, capture_output=True, **options).stdout


def sql(database, statement):
    return command(
        [
            'docker',
            'exec',
            '-i',
            CONTAINER,
            'psql',
            '-U',
            'postgres',
            '-d',
            database,
            '-v',
            'ON_ERROR_STOP=1',
            '-Atc',
            statement,
        ],
        text=True,
    ).strip()


def migration(target, *args, check=True):
    env = {**os.environ, 'DATABASE_URL': f'postgresql+psycopg://postgres@127.0.0.1:55432/{target}'}
    return subprocess.run(
        [str(ROOT / '.venv/bin/alembic'), '-c', 'backend/alembic.ini', *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=check,
    )


def passed(name):
    checks.append(name)
    print('PASS ' + name, flush=True)


async def seed_and_verify():
    from app.db.session import session_factory
    from app.db.models import RoleSet, Room
    from app.auth import new_session
    from app.main import app
    from app.role_catalog import catalog_document
    import httpx

    uid, room_id = LEGACY_USER, LEGACY_ROOM
    async with session_factory()() as db:
        old = await db.get(RoleSet, room_id)
        assert old.catalog_version == 0 and old.distribution_preferences == {}
        session, token = new_session(uid)
        db.add(session)
        await db.commit()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url='http://test',
        headers={'Origin': 'http://localhost:5173'},
        cookies={'ma_soi_session': token},
    ) as client:
        image = BytesIO()
        from PIL import Image

        Image.new('RGBA', (32, 32), (70, 90, 110, 255)).save(image, format='PNG')
        response = await client.post(
            '/api/role-library/icons',
            content=image.getvalue(),
            headers={'Content-Type': 'image/png'},
        )
        assert response.status_code == 201, response.text
        doc = catalog_document()
        doc['roles'][0].update(icon_key='upload', icon_id=response.json()['id'])
        saved = await client.post(
            '/api/role-library/sets', json={'document': doc, 'client_request_id': str(uuid4())}
        )
        assert saved.status_code == 201, saved.text
        applied = await client.post(
            f'/api/rooms/{room_id}/role-library/apply',
            json={
                'source': {'kind': 'saved', 'id': saved.json()['id'], 'revision': '1'},
                'expected_catalog_version': 0,
                'mode': 'replace',
                'client_request_id': str(uuid4()),
            },
        )
        assert applied.status_code == 200, applied.text
        # Published 90-day room deletion SQL never mentions personal library tables.
        async with session_factory()() as db:
            room = await db.get(Room, room_id)
            room.status = 'finished'
            from app.auth import now_utc

            room.ended_at = now_utc() - timedelta(days=91)
            await db.commit()
        before = sql(
            source,
            "SELECT (SELECT count(*) FROM user_role_sets),(SELECT count(*) FROM user_role_icons),(SELECT md5(image_bytes) FROM user_role_icons LIMIT 1)",
        )
        dump = command(
            [
                'docker',
                'exec',
                CONTAINER,
                'pg_dump',
                '-U',
                'postgres',
                '-d',
                source,
                '-Fc',
                '--no-owner',
                '--no-acl',
            ]
        )
        archive = OUT / 'restore-rehearsal.dump'
        archive.write_bytes(dump)
        command(
            [
                'docker',
                'exec',
                '-i',
                CONTAINER,
                'pg_restore',
                '-U',
                'postgres',
                '-d',
                restored,
                '--exit-on-error',
                '--no-owner',
                '--no-acl',
            ],
            input=dump,
        )
        assert (
            sql(
                restored,
                "SELECT (SELECT count(*) FROM user_role_sets),(SELECT count(*) FROM user_role_icons),(SELECT md5(image_bytes) FROM user_role_icons LIMIT 1)",
            )
            == before
        )
        assert sql(restored, "SELECT count(*) FROM role_definitions") == "24"
        passed('backup-restore-preserves-library-owner-revision-icon-bytes-and-room-copy')
        # Actual production retention query has a bounded batch size and approved90days.
        environment = {
            **os.environ,
            'PG_CLIENT': 'host',
            'PGHOST': '127.0.0.1',
            'PGPORT': '55432',
            'PGUSER': 'postgres',
            'PGDATABASE': source,
            'RETENTION_POLICY_APPROVED': '1',
        }
        output = command(
            ['bash', 'scripts/postgres_maintenance.sh', 'retention-delete', '90'],
            env=environment,
            text=True,
        )
        assert '1 room(s) removed' in output, output
        assert sql(source, 'SELECT count(*) FROM rooms') == '0'
        assert (
            sql(
                source,
                "SELECT (SELECT count(*) FROM user_role_sets),(SELECT count(*) FROM user_role_icons),(SELECT md5(image_bytes) FROM user_role_icons LIMIT 1)",
            )
            == before
        )
        passed('room-cascade-deletion-does-not-delete-personal-library-or-icon')
        # Nonempty-library downgrade is deliberately blocked, data stays present.
        blocked = migration(source, 'downgrade', '0034_vote_visibility', check=False)
        assert blocked.returncode != 0 and 'Role library data exists' in blocked.stderr
        assert sql(source, 'SELECT count(*) FROM user_role_sets') == '1'
        assert sql(source, 'SELECT version_num FROM alembic_version') == '0036_active_library_index'
        migration(source, 'check')
        passed('populated-downgrade-refuses-data-loss')


def main():
    label = command(
        ['docker', 'inspect', '-f', '{{ index .Config.Labels "ma-soi-test" }}', CONTAINER],
        text=True,
    ).strip()
    if label != 'uxr':
        raise SystemExit('QA label missing; refusing DB mutations')
    try:
        for name in (source, restored):
            command(['docker', 'exec', CONTAINER, 'createdb', '-U', 'postgres', name])
            created.append(name)
        migration(source, 'upgrade', '0034_vote_visibility')
        sql(
            source,
            f"INSERT INTO users(id,display_name) VALUES('{LEGACY_USER}','Legacy keeper'); INSERT INTO rooms(id,owner_user_id,code,name,seat_limit) VALUES('{LEGACY_ROOM}','{LEGACY_USER}','RLAOLD01','Legacy lobby',2); INSERT INTO role_sets(room_id,name) VALUES('{LEGACY_ROOM}','Legacy role set');",
        )
        migration(source, 'upgrade', 'head')
        migration(source, 'check')
        passed('upgrade-legacy-schema-and-metadata-comparison')
        migration(source, 'downgrade', '0034_vote_visibility')
        migration(source, 'upgrade', 'head')
        passed('empty-library-downgrade-upgrade')
        os.environ['DATABASE_URL'] = f'postgresql+psycopg://postgres@127.0.0.1:55432/{source}'
        os.environ['APP_ENV'] = 'local'
        asyncio.run(seed_and_verify())
    finally:
        for name in reversed(created):
            command(['docker', 'exec', CONTAINER, 'dropdb', '-U', 'postgres', '--force', name])
        (OUT / 'checks.json').write_text(
            json.dumps({'checks': checks, 'scratch_databases_removed': created}, indent=2)
        )


if __name__ == '__main__':
    main()
