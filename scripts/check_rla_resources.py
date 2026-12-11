"""Bounded-library resource probe against the owned API process, not a500-user test.

REST seeds50sets/100roles. Browser checks pagination/search and lazy detail.
A31.6MiB synthetic PNG pack overlaps8chat actors (one message each) and two
rejected import attempts. Only users/rooms created in this script are removed.
"""

import argparse
from copy import deepcopy
from io import BytesIO
import json
import os
from pathlib import Path
import random
import threading
import time
from uuid import uuid4
import zipfile

import httpx
from PIL import Image
from playwright.sync_api import sync_playwright, expect
import psycopg

ROOT = Path(__file__).resolve().parents[1]
API = 'http://127.0.0.1:8027'
WEB = 'http://127.0.0.1:4177'
HEADERS = {'Origin': WEB}


def rss():
    try:
        status = Path('/proc') / os.environ['UXR_API_PID'] / 'status'
        return {
            line.split(':')[0]: int(line.split()[1])
            for line in status.read_text().splitlines()
            if line.startswith(('VmRSS:', 'VmHWM:'))
        }
    except (OSError, KeyError):
        return {}


def request(client, method, path, **kwargs):
    response = client.request(method, API + path, **kwargs)
    if response.status_code >= 400:
        raise AssertionError(f'{method} {path}: {response.status_code} {response.text[:300]}')
    return response


def large_pack(base):
    roles = []
    assets = []
    images = {}
    for index in range(42):
        path = f'assets/noise-{index}.png'
        output = BytesIO()
        picture = Image.frombytes('RGBA', (512, 384), random.Random(index).randbytes(512 * 384 * 4))
        picture.save(output, format='PNG', compress_level=1)
        images[path] = output.getvalue()
        assert len(images[path]) < 1024 * 1024
        assets.append({'key': f'noise-{index}', 'path': path, 'content_type': 'image/png'})
    for index, raw in enumerate(base['roles']):
        role = {key: value for key, value in raw.items() if key not in {'icon_key', 'icon_id'}}
        role['icon'] = {'kind': 'asset', 'key': f'noise-{index%42}'}
        roles.append(role)
    manifest = {
        'format': 'werewolf.roles',
        'schema_version': 1,
        'name': 'Bộ ảnh lớn',
        'description': 'Synthetic fixture, not game art.',
        'roles': roles,
        'distribution_preferences': base['distribution_preferences'],
        'assets': assets,
    }
    archive = BytesIO()
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr('roles.json', json.dumps(manifest, ensure_ascii=False).encode())
        for path, data in images.items():
            z.writestr(path, data)
    return archive.getvalue(), sum(map(len, images.values()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--mode', choices=['postgres', 'redis'], required=True)
    args = parser.parse_args()
    out = ROOT / '.local/ux-evidence/rla' / args.mode / 'resources'
    out.mkdir(parents=True, exist_ok=True)
    users = []
    rooms = []
    clients = []
    checks = []
    report = {
        'mode': args.mode,
        'workers': 1,
        'pool_size': 4,
        'overflow': 0,
        'chat_messages_per_actor': 1,
        'users': 10,
    }
    monitor_stop = threading.Event()
    samples = []

    def actor(name):
        client = httpx.Client(headers=HEADERS, timeout=90, trust_env=False)
        clients.append(client)
        person = request(client, 'POST', '/api/auth/guest', json={'display_name': name}).json()
        users.append(person['id'])
        return client

    def passed(name):
        checks.append(name)
        print('PASS ' + name, flush=True)

    try:
        owner = actor('Kho RLA')
        doc = request(owner, 'GET', '/api/role-library/templates/core24').json()['document']
        prototype = doc['roles'][0]
        doc['roles'] = []
        for index in range(100):
            role = deepcopy(prototype)
            role.update(
                key=f'role-{index:03}',
                name=f'Role thử {index:03}',
                description=('Điều kiện do quản trò xét. ' + 'A' * 4000)[:4000],
                icon_key=['guardian', 'cub', 'seer', 'potion'][index % 4],
            )
            doc['roles'].append(role)
        for index in range(50):
            doc['name'] = f'Bộ tài nguyên {index:02}'
            request(
                owner,
                'POST',
                '/api/role-library/sets',
                json={'document': doc, 'client_request_id': str(uuid4())},
            )
        listed = request(owner, 'GET', '/api/role-library/sets')
        assert len(listed.json()['items']) == 20 and len(listed.content) < 12000
        report['metadata_bytes'] = len(listed.content)
        report['detail_roles'] = 100
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True, args=['--no-sandbox', '--disable-dev-shm-usage']
            )
            context = browser.new_context(viewport={'width': 1440, 'height': 900})
            context.add_cookies(
                [
                    {
                        'name': 'ma_soi_session',
                        'value': owner.cookies.get('ma_soi_session'),
                        'url': WEB,
                    }
                ]
            )
            page = context.new_page()
            page.set_default_timeout(20000)
            requests = []
            page.on('request', lambda req: requests.append(req.url))
            page.goto(WEB + '/#library/mine')
            expect(page.locator('.rla-set-row')).to_have_count(20)
            assert not any(
                '/assets/v' in url or '/api/role-library/sets/' in url for url in requests
            ), requests
            page.get_by_role('button', name='Tải thêm bộ', exact=True).click()
            expect(page.locator('.rla-set-row')).to_have_count(40)
            page.get_by_role('button', name='Tải thêm bộ', exact=True).click()
            expect(page.locator('.rla-set-row')).to_have_count(50)
            page.locator('.rla-set-row').last.scroll_into_view_if_needed()
            scroll = page.locator('main').evaluate('(e)=>e.scrollTop')
            page.get_by_role('button', name='Mở bộ Bộ tài nguyên 00', exact=True).click()
            expect(page.locator('.role-library-row')).to_have_count(100)
            page.go_back()
            expect(page.locator('.rla-set-row')).to_have_count(50)
            page.wait_for_function(
                '(wanted)=>document.querySelector("main").scrollTop>=wanted-10', arg=scroll
            )
            restored_scroll = page.locator('main').evaluate('(e)=>e.scrollTop')
            assert restored_scroll >= scroll - 10, {
                'before': scroll,
                'after': restored_scroll,
                'positions': page.evaluate(
                    "Object.fromEntries(Object.entries(sessionStorage).filter(([k])=>k.includes('scroll:')))"
                ),
            }
            page.get_by_label('Tìm bộ role', exact=True).fill('Bộ tài nguyên 49')
            page.get_by_role('button', name='Tìm', exact=True).click()
            expect(page.locator('.rla-set-row')).to_have_count(1)
            page.get_by_role('button', name='Mở bộ Bộ tài nguyên 49', exact=True).click()
            expect(page.locator('.role-library-row')).to_have_count(100)
            for width, height in [(1440, 900), (1024, 768), (390, 844), (320, 740)]:
                page.set_viewport_size({'width': width, 'height': height})
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                assert page.locator('.rla-editor-head').evaluate(
                    '(e)=>e.getBoundingClientRect().height<190'
                )
                page.screenshot(path=str(out / f'100-roles-{width}.png'))
            page.go_back()
            expect(page.locator('.rla-set-row')).to_have_count(1)
            expect(page.get_by_label('Tìm bộ role', exact=True)).to_have_value('Bộ tài nguyên 49')
            page.go_back()
            expect(page.locator('.rla-set-row')).to_have_count(50)
            expect(page.get_by_label('Tìm bộ role', exact=True)).to_have_value('')
            browser.close()
        passed(
            '50-sets-100-roles-paginate-metadata-without-detail-or-art-fanout-and-fit-four-viewports'
        )
        importer = actor('Người tải RLA')
        chat = []
        for index in range(8):
            client = actor(f'Chat RLA {index}')
            room = request(
                client, 'POST', '/api/rooms', json={'name': f'Kênh đo RLA {index}', 'seat_limit': 2}
            ).json()
            rooms.append(room['id'])
            chat.append((client, room['id']))
        pack, image_bytes = large_pack(doc)
        report.update(
            zip_bytes=len(pack), normalized_input_icon_bytes=image_bytes, baseline_rss_kib=rss()
        )

        def monitor():
            while not monitor_stop.wait(0.05):
                samples.append(rss())

        thread = threading.Thread(target=monitor, daemon=True)
        thread.start()

        def probe():
            started = time.monotonic()
            result = importer.post(
                API + '/api/role-library/imports/preview',
                content=pack,
                headers={'Content-Type': 'application/zip'},
            )
            return result, time.monotonic() - started

        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=3) as executor:
            upload = executor.submit(probe)
            # Wait until that worker admits the upload; do not infer admission from a sleep.
            busy = False
            for _ in range(100):
                response = owner.get(
                    API + '/internal/metrics',
                    headers={'Authorization': 'Bearer rla-local-probe-only'},
                )
                assert response.status_code == 200
                if 'ma_soi_role_library_file_jobs 1\n' in response.text:
                    busy = True
                    break
                time.sleep(0.01)
            assert busy, ('Did not observe admitted file', upload.result(timeout=90)[0].status_code)
            rejected = [
                owner.post(
                    API + '/api/role-library/imports/preview',
                    content=b'{}',
                    headers={'Content-Type': 'application/json'},
                ).status_code
                for _ in range(2)
            ]
            assert rejected == [429, 429], rejected
            latencies = []
            for index, (client, room_id) in enumerate(chat):
                started = time.monotonic()
                response = request(
                    client,
                    'POST',
                    f'/api/rooms/{room_id}/chat/messages',
                    json={
                        'channel': 'common',
                        'text': f'Tin duy nhất của actor {index}',
                        'client_request_id': str(uuid4()),
                    },
                )
                latencies.append((time.monotonic() - started) * 1000)
                assert response.status_code == 200
            response, seconds = upload.result(timeout=90)
            assert response.status_code == 201, response.text[:500]
        preview = response.json()
        assert (
            preview['role_count'] == 100
            and preview['icon_count'] == 42
            and preview['icon_bytes'] <= 32 * 1024 * 1024
        )
        result = request(
            importer,
            'POST',
            f"/api/role-library/imports/{preview['id']}/commit",
            json={'name': 'Bộ ảnh lớn RLA', 'client_request_id': str(uuid4())},
        ).json()
        assert len(result['document']['roles']) == 100
        exported = request(
            importer, 'GET', f"/api/role-library/sets/{result['id']}/export?format=zip"
        )
        assert len(exported.content) <= 34 * 1024 * 1024
        report.update(
            preview_seconds=round(seconds, 3),
            chat_ms=[round(v, 2) for v in latencies],
            chat_max_ms=round(max(latencies), 2),
            rejected_imports=rejected,
            peak_rss_kib=max((v.get('VmRSS', 0) for v in samples), default=0),
            post_file_rss_kib=rss(),
            preview_response_bytes=len(response.content),
        )
        report['file_cycles'] = [
            {
                'preview_seconds': round(seconds, 3),
                'post_export_rss_kib': rss(),
            }
        ]
        del exported, response
        for cycle in range(2, 9):
            response, seconds = probe()
            assert response.status_code == 201, response.text[:500]
            preview = response.json()
            phase = {
                'cycle': cycle,
                'preview_seconds': round(seconds, 3),
                'post_preview_rss_kib': rss(),
            }
            result = request(
                importer,
                'POST',
                f"/api/role-library/imports/{preview['id']}/commit",
                json={
                    'name': 'Bộ ảnh lớn RLA',
                    'target_id': result['id'],
                    'expected_revision': result['revision'],
                    'client_request_id': str(uuid4()),
                },
            ).json()
            phase['post_commit_rss_kib'] = rss()
            exported = request(
                importer, 'GET', f"/api/role-library/sets/{result['id']}/export?format=zip"
            )
            assert len(exported.content) <= 34 * 1024 * 1024
            phase['post_export_rss_kib'] = rss()
            report['file_cycles'].append(phase)
            del exported, response
        report['peak_rss_kib'] = max((v.get('VmRSS', 0) for v in samples), default=0)
        report['post_file_rss_kib'] = rss()
        passed(
            'near-32MiB-icon-pack-preview-commit-export-overlaps-eight-single-chat-messages-and-rejects-extra-file-jobs'
        )
        metrics = owner.get(
            API + '/internal/metrics', headers={'Authorization': 'Bearer rla-local-probe-only'}
        )
        assert metrics.status_code == 200
        (out / 'metrics.txt').write_text(metrics.text)
        report['database_connections'] = next(
            (
                line.split()[-1]
                for line in metrics.text.splitlines()
                if line.startswith('ma_soi_database_connections ')
            ),
            None,
        )
        report['checks'] = checks
        print(json.dumps(report, ensure_ascii=False), flush=True)
    finally:
        monitor_stop.set()
        for client in clients:
            client.close()
        if users:
            with psycopg.connect('postgresql://postgres@127.0.0.1:55432/ma_soi_uxr') as db:
                db.execute('DELETE FROM rooms WHERE id=ANY(%s::uuid[])', (rooms,))
                db.execute('DELETE FROM users WHERE id=ANY(%s::uuid[])', (users,))
        report['checks'] = checks
        (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
