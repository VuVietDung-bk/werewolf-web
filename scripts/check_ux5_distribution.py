"""UX5.3 distribution workspace: actual random/draft flows, pool and host turn safety."""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import psycopg
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
API = 'http://127.0.0.1:8026'; WEB = 'http://127.0.0.1:4176'


def main():
    parsed = urlsplit(os.environ.get('DATABASE_URL', ''))
    if parsed.hostname not in ('127.0.0.1', 'localhost') or parsed.port != 55432 or parsed.path != '/ma_soi_ux2':
        raise SystemExit('Use disposable ma_soi_ux2 at localhost:55432 only')
    clients, ids, rooms, checks, errors = [], [], [], [], []
    out = ROOT / 'docs/ux-5'; (out / 'screenshots').mkdir(parents=True, exist_ok=True)
    def post(actor, path, **body):
        response = actor.post(path, json=body, headers={'Origin': WEB})
        assert response.status_code in (200, 201), (path, response.status_code, response.text[:300])
        return response.json()
    def patch(actor, path, **body):
        response = actor.patch(path, json=body, headers={'Origin': WEB}); assert response.status_code == 200, response.text
        return response.json()
    def passed(case):
        checks.append({'case': case, 'result': 'pass'}); print('UX5 distribution passed: ' + case, flush=True)
    def seed(count, role_count, name):
        actors = [httpx.Client(base_url=API, trust_env=False, timeout=20) for _ in range(count + 1)]; clients.extend(actors)
        local_ids = [post(actor, '/api/auth/guest', display_name=f'{name} {i}')['id'] for i, actor in enumerate(actors)]; ids.extend(local_ids)
        host = actors[0]; room = post(host, '/api/rooms', name=name, seat_limit=count); rooms.append(room['id'])
        for actor in actors[1:]: post(actor, '/api/rooms/join', code=room['code'], accept_postgame_transcript=True)
        roles = []
        for i in range(role_count):
            roles.append(post(host, '/api/rooms/' + room['id'] + '/roles', name=f'Role {i:02d} ' + ['Làng', 'Sói', 'Trung lập'][i % 3],
                description=f'Mô tả role {i}; quản trò tự quyết định mọi tác động.', faction_label=['Làng', 'Sói', 'Trung lập'][i % 3],
                seer_result='Không rõ', role_kind='passive', quantity=1 if name == 'Phát random UX5' and i < count else 0))
        return host, actors[1:], local_ids[1:], room, roles
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path='/root/.cache/ms-playwright/chromium-1091/chrome-linux/chrome', args=['--no-sandbox', '--disable-dev-shm-usage'])
            def page_for(actor, rid, route='#role/distribution'):
                context = browser.new_context(viewport={'width': 1440, 'height': 900})
                context.add_cookies([{'name': 'ma_soi_session', 'value': actor.cookies['ma_soi_session'], 'url': WEB, 'httpOnly': True}])
                context.add_init_script("localStorage.setItem('ma-soi-active-room'," + json.dumps(rid) + ')')
                page = context.new_page(); page.set_default_timeout(15000)
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.goto(WEB + '/' + route); page.locator('.room-topbar').wait_for(); return page
            # Random and draft are adjacent modes; registration and quantity errors explain the blocked action.
            host, players, pids, room, roles = seed(2, 4, 'Phát random UX5'); base = '/api/rooms/' + room['id']
            page = page_for(host, room['id'])
            modes = page.get_by_role('group', name='Chọn cách phát role'); expect(modes.get_by_role('button')).to_have_count(2)
            random_start = page.get_by_role('button', name='Phát role ngẫu nhiên', exact=True)
            expect(random_start).to_be_disabled(); expect(page.get_by_role('link', name='Đến cài đặt phòng')).to_be_visible()
            patch(host, base + '/settings', name=room['name'], seat_limit=2, registration_open=False)
            expect(random_start).to_be_enabled()
            patch(host, base + '/roles/' + roles[0]['id'] + '/quantity', quantity=2)
            expect(random_start).to_be_disabled(); expect(page.get_by_text('Cần 2 bản role; hiện có 3.', exact=True)).to_be_visible()
            patch(host, base + '/roles/' + roles[0]['id'] + '/quantity', quantity=1); expect(random_start).to_be_enabled()
            passed('adjacent-random-draft-modes-registration-and-quantity-preflight-refresh-live')
            random_start.click(); dialog = page.locator('.distribution-dialog')
            expect(dialog).to_contain_text('2 bản role sẽ được xáo và phát kín.')
            dialog.get_by_role('button', name='Hủy', exact=True).click()
            assert host.get(base + '/roles/assignments').json() == []
            random_start.click(); dialog.get_by_role('button', name='Xác nhận phát role', exact=True).click()
            page.get_by_role('button', name='Bắt đầu ngày 0', exact=True).wait_for()
            assignments = host.get(base + '/roles/assignments').json()
            assert len(assignments) == 2 and {row['role']['id'] for row in assignments} == {role['id'] for role in roles[:2]}
            assert host.get(base + '/role-catalog').json()['distribution_mode'] == 'random'
            passed('random-confirm-cancel-does-nothing-confirm-distributes-exact-configured-copies')
            post(host, base + '/game/start'); page.goto(WEB + '/#role/catalog'); page.locator('.role-library-list').wait_for()
            expect(page.locator('.room-sidebar').get_by_role('button', name='Phát role', exact=True)).to_have_count(0)
            expect(page.locator('.role-library-actions')).to_have_count(0)
            passed('distribution-nav-hidden-and-catalog-readonly-after-start')
            # 33-role draft configuration with a three-role pool, ignoring all random quantities (zero).
            host, players, pids, room, roles = seed(3, 33, 'Chọn role UX5'); base = '/api/rooms/' + room['id']
            page = page_for(host, room['id']); modes = page.get_by_role('group', name='Chọn cách phát role')
            modes.get_by_role('button').filter(has_text='Chọn tối đa 3 role').click()
            expect(page.locator('.distribution-role-preview li')).to_have_count(33)
            page.get_by_role('button', name='Chọn kho role', exact=True).click(); dialog = page.locator('.distribution-dialog')
            dialog.get_by_role('button', name='Bỏ kết quả lọc', exact=True).click()
            expect(dialog.get_by_text('Đã chọn 0/33 role', exact=True)).to_be_visible()
            dialog.get_by_role('button', name='Hủy', exact=True).click()
            expect(page.locator('.distribution-role-preview li')).to_have_count(33)
            page.get_by_role('button', name='Chọn kho role', exact=True).click()
            dialog.get_by_label('Lọc phe trong kho', exact=True).select_option('Sói')
            expect(dialog.locator('.distribution-pool-picker li')).to_have_count(11)
            dialog.get_by_label('Tìm role', exact=True).fill('role 01'); expect(dialog.locator('.distribution-pool-picker li')).to_have_count(1)
            page.set_viewport_size({'width': 320, 'height': 844})
            assert not dialog.evaluate('(e)=>e.scrollWidth>e.clientWidth')
            expect(dialog.get_by_role('button', name='Áp dụng kho role', exact=True)).to_be_in_viewport()
            page.screenshot(path=str(out / 'screenshots/pool-picker-320.png'))
            page.set_viewport_size({'width': 1440, 'height': 900})
            dialog.get_by_label('Tìm role', exact=True).fill(''); dialog.get_by_label('Lọc phe trong kho', exact=True).select_option('')
            dialog.get_by_role('button', name='Bỏ kết quả lọc', exact=True).click()
            for role in roles[:3]: dialog.get_by_role('checkbox', name='Tham gia kho: ' + role['name'], exact=True).check()
            dialog.get_by_role('button', name='Áp dụng kho role', exact=True).click()
            expect(page.locator('.distribution-role-preview li')).to_have_count(3)
            page.reload(); expect(page.locator('.distribution-role-preview li')).to_have_count(3)
            expect(page.get_by_role('group', name='Chọn cách phát role').get_by_role('button').filter(has_text='Chọn tối đa 3 role')).to_have_attribute('aria-pressed', 'true')
            passed('33-role-pool-picker-search-faction-bulk-cancel-apply-reload-and-320px')
            modes = page.get_by_role('group', name='Chọn cách phát role')
            modes.get_by_role('button').filter(has_text='Phát ngẫu nhiên').click()
            expect(page.get_by_role('button', name='Phát role ngẫu nhiên', exact=True)).to_be_disabled()
            modes.get_by_role('button').filter(has_text='Chọn tối đa 3 role').click()
            patch(host, base + '/settings', name=room['name'], seat_limit=3, registration_open=False)
            start = page.get_by_role('button', name='Xáo lượt và bắt đầu chọn role', exact=True); expect(start).to_be_enabled()
            page.get_by_role('button', name='Chọn kho role', exact=True).click()
            dialog.get_by_role('checkbox', name='Tham gia kho: ' + roles[2]['name'], exact=True).uncheck()
            dialog.get_by_role('button', name='Áp dụng kho role', exact=True).click()
            expect(start).to_be_disabled()
            expect(page.get_by_text('Cần ít nhất 3 role riêng; hiện có 2.', exact=True)).to_be_visible()
            page.get_by_role('button', name='Chọn kho role', exact=True).click()
            dialog.get_by_role('checkbox', name='Tham gia kho: ' + roles[2]['name'], exact=True).check()
            dialog.get_by_role('button', name='Áp dụng kho role', exact=True).click()
            expect(start).to_be_enabled()
            passed('insufficient-pool-blocks-start-with-count-and-can-be-fixed-without-leaving-workspace')
            page.set_viewport_size({'width': 390, 'height': 844})
            page.screenshot(path=str(out / 'screenshots/distribution-config-390.png'))
            assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
            start.click(); dialog.get_by_role('button', name='Xác nhận phát role', exact=True).click()
            page.locator('.distribution-current-turn').wait_for()
            state = host.get(base + '/roles/draft/status').json()
            assert state['status'] == 'drafting' and state['completed'] == 0
            assert len(state['candidate_role_ids']) == 3
            passed('switching-modes-preserves-pool-draft-start-uses-unique-types-not-random-quantities')
            page.set_viewport_size({'width': 1440, 'height': 900})
            page.screenshot(path=str(out / 'screenshots/distribution-progress-desktop.png'))
            actor_by_id = dict(zip(pids, players))
            first, second, third = state['host_turns']
            a = page_for(actor_by_id[first['user_id']], room['id']); expect(a.locator('.draft-offers .role-card')).to_have_count(3)
            waiting = actor_by_id[second['user_id']].get(base + '/roles/draft/status').json()
            assert waiting['my_offers'] is None and waiting['host_turns'] is None
            assert 'chosen_role_id' not in json.dumps(waiting)
            assert actor_by_id[second['user_id']].get(base + '/roles/assignments').status_code == 403
            first_choice = actor_by_id[first['user_id']].get(base + '/roles/draft/status').json()['my_offers'][0]
            a.locator('.draft-offers .role-card').first.get_by_role('button', name='Chọn role này', exact=True).click()
            page.get_by_role('button', name='Kho còn lại (2)', exact=True).click()
            pool = page.get_by_role('list', name='Kho role còn lại'); expect(pool.locator('li')).to_have_count(2)
            assert first_choice['name'] not in pool.inner_text()
            passed('first-player-sees-three-private-offers-and-chosen-role-leaves-host-pool')
            b = page_for(actor_by_id[second['user_id']], room['id']); expect(b.locator('.draft-offers .role-card')).to_have_count(2)
            assert first_choice['name'] not in b.locator('.draft-offers').inner_text()
            page.get_by_role('button', name='Chọn ngẫu nhiên hộ', exact=True).click()
            expect(page.locator('.distribution-dialog')).to_contain_text('Lượt 2')
            page.locator('#draft-host-reason').fill('Người chơi vắng, đang cân nhắc chọn hộ')
            b.get_by_role('button', name='Random từ kho role hợp lệ', exact=True).click()
            expect(page.locator('.distribution-dialog').get_by_role('alert')).to_contain_text('Lượt này đã kết thúc')
            expect(page.get_by_role('button', name='Xác nhận Random hộ', exact=True)).to_be_disabled()
            response = host.post(base + '/roles/draft/host-random', json={'reason': 'Popup cũ', 'expected_turn_index': 2}, headers={'Origin': WEB}); assert response.status_code == 409
            assert host.get(base + '/roles/draft/status').json()['completed'] == 2
            passed('two-offer-turn-player-random-advances-stale-host-dialog-cannot-select-next-player')
            page.locator('.distribution-dialog').get_by_role('button', name='Hủy', exact=True).click()
            c = page_for(actor_by_id[third['user_id']], room['id']); expect(c.locator('.draft-offers .role-card')).to_have_count(1)
            page.get_by_role('button', name='Kho còn lại (1)', exact=True).click()
            expect(page.get_by_role('list', name='Kho role còn lại').locator('li')).to_have_count(1)
            page.get_by_role('button', name='Chọn ngẫu nhiên hộ', exact=True).click()
            expect(page.locator('#draft-host-reason')).to_have_value('')
            page.locator('#draft-host-reason').fill('Người chơi cuối vắng mặt')
            page.set_viewport_size({'width': 390, 'height': 844})
            assert not page.locator('.distribution-dialog').evaluate('(e)=>e.scrollWidth>e.clientWidth')
            page.screenshot(path=str(out / 'screenshots/host-random-390.png'))
            requests = []
            def lose_ack(route):
                requests.append(route.request.post_data_json)
                response = route.fetch(); assert response.status == 200
                route.abort()
            page.route('**/roles/draft/host-random', lose_ack)
            page.get_by_role('button', name='Xác nhận Random hộ', exact=True).click()
            page.get_by_role('button', name='Bắt đầu ngày 0', exact=True).wait_for()
            final = host.get(base + '/roles/draft/status').json()
            assert final['completed'] == 3 and final['status'] == 'assigned'
            assert len({turn['chosen_role_id'] for turn in final['host_turns']}) == 3
            assert final['host_turns'][2]['choice_reason'] == 'Người chơi cuối vắng mặt'
            assert len(requests) == 1 and requests[0]['expected_turn_index'] == 3
            assert len(host.get(base + '/roles/assignments').json()) == 3
            expect(c.locator('.draft-offers')).to_have_count(0)
            passed('last-player-sees-one-offer-host-random-lost-ack-recovers-to-assigned-once')
            assert not errors, errors
            browser.close()
        (out / 'distribution-results.json').write_text(json.dumps({'scope': 'UX5.3 real HTTP/WebSocket PostgreSQL14 + Chromium desktop/320/390; random and shrinking 3→2→1 draft pool', 'checks': checks, 'page_errors': errors}, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps({'ux5_distribution_checks_passed': len(checks), 'page_errors': errors}), flush=True)
    finally:
        with psycopg.connect(os.environ['DATABASE_URL'].replace('postgresql+psycopg://', 'postgresql://')) as db:
            for rid in rooms: db.execute('DELETE FROM rooms WHERE id=%s', (rid,))
            for uid in ids: db.execute('DELETE FROM users WHERE id=%s', (uid,))
        for client in clients: client.close()


if __name__ == '__main__': main()
