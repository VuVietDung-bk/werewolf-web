"""Real Chromium lost-response/reconnect coverage inside the SQL.KT3 fixture."""
import hashlib
import json
import os
import signal
import time

import psycopg
import redis
from playwright.sync_api import sync_playwright,expect

from run_checkpoint_g_load import ROOT,PYTHON,REDIS,WEB,docker


def run_browser_faults(f):
    assert f.args.faults and f.args.browser_faults
    def count(text):
        with psycopg.connect(f.direct) as db:
            return db.execute('SELECT count(*) FROM chat_messages WHERE room_id=%s AND text=%s',(f.room['id'],text)).fetchone()[0]
    errors=[];request_ids=[];worker_pids=set();contexts=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,executable_path='/root/.cache/ms-playwright/chromium-1091/chrome-linux/chrome',args=['--no-sandbox','--disable-dev-shm-usage'])
        try:
            pages=[]
            for actor in (f.a1,f.a2):
                context=browser.new_context(viewport={'width':1440,'height':900});contexts.append(context)
                context.add_cookies([{'name':'ma_soi_session','value':actor.cookies['ma_soi_session'],'url':WEB,'httpOnly':True}])
                context.add_init_script("localStorage.setItem('ma-soi-active-room',"+json.dumps(f.room['id'])+')')
                context.add_init_script('window.__kt3Sockets=[];const Native=window.WebSocket;window.WebSocket=class extends Native{constructor(...args){super(...args);window.__kt3Sockets.push(this)}}')
                page=context.new_page();page.set_default_timeout(15000);page.on('pageerror',lambda e:errors.append(str(e)))
                def response_seen(response):
                    pid=response.headers.get('x-checkpoint-worker-pid')
                    if pid:worker_pids.add(int(pid))
                page.on('response',response_seen)
                page.goto(WEB+'/#chat/general');page.locator('.room-live-state[data-state=live]').wait_for();page.locator('#chat-text').wait_for()
                pages.append(page)
            first,second=pages
            def row(page,text):return page.locator('.u3-message').filter(has=page.locator('.u3-message-content > p').filter(has_text=text))
            def until(fn,timeout=20):
                deadline=time.monotonic()+timeout
                while not fn():
                    if time.monotonic()>deadline:raise AssertionError('Browser recovery did not converge')
                    first.wait_for_timeout(100)
            def send(text):
                first.locator('#chat-text').fill(text);first.locator('#chat-text').press('Enter')
                expect(first.locator('#chat-text')).to_have_value('')
                for page in pages:expect(row(page,text)).to_have_count(1)
            send('KT3 browser baseline')
            worker=f.services.processes['worker'];os.killpg(worker.pid,signal.SIGKILL);worker.wait(timeout=5)
            docker('stop','-t','1',f.services.name)
            send('KT3 browser no Redis or outbox')
            f.passed('KT3-Chromium-two-auth-sessions-render-once-with-Redis-and-outbox-offline')
            text='KT3 browser lost ACK'
            def lose_ack(route):
                request_ids.append(route.request.post_data_json['client_request_id'])
                response=route.fetch();assert response.status==200
                route.abort()
            first.route('**/channels/*/messages',lose_ack)
            first.locator('#chat-text').fill(text);first.locator('#chat-text').press('Enter')
            expect(first.get_by_role('alert').first).to_be_visible();expect(first.locator('#chat-text')).to_have_value(text)
            first.unroute('**/channels/*/messages',lose_ack)
            expect(row(second,text)).to_have_count(1);assert count(text)==1
            cursor_key='ma-soi-room-live-v2:'+f.room['id']+':'+f.ids[1]
            old_cursor=second.evaluate('key=>sessionStorage.getItem(key)',cursor_key);assert old_cursor
            indices=range(1,f.services.api_workers+1)
            old_pids={key:p.pid for key,p in f.services.processes.items() if key=='api' or key.startswith('api_')}
            for index in indices:f.services.stop_api(index,hard=True)
            for index in indices:f.services.launch_api(index)
            for index in indices:
                def ready():
                    try:return f.host.get('http://127.0.0.1:'+str(8030+index)+'/api/health/live',timeout=1).status_code==200
                    except Exception:return False
                until(ready)
            until(lambda:all(page.evaluate('window.__kt3Sockets.filter(s=>s.readyState===1).length')==1 for page in pages))
            for page in pages:page.locator('.room-live-state[data-state=live]').wait_for()
            assert f.sync(f.a2,old_cursor)['next_cursor']
            expect(first.locator('#chat-text')).to_have_value(text)
            def retry_seen(request):
                if request.method=='POST' and request.url.endswith('/messages'):request_ids.append(request.post_data_json['client_request_id'])
            first.on('request',retry_seen);first.locator('#chat-text').press('Enter');expect(first.locator('#chat-text')).to_have_value('')
            assert len(request_ids)==2 and request_ids[0]==request_ids[1],request_ids
            for page in pages:expect(row(page,text)).to_have_count(1)
            assert count(text)==1
            f.passed('KT3-Chromium-retains-draft-and-intent-after-lost-ACK-all-API-restart-retry-renders-once')
            docker('start',f.services.name)
            f.services.launch('worker',[PYTHON,'-m','app.outbox_worker'],pool=f.services.outbox_pool)
            with redis.Redis.from_url(REDIS,socket_connect_timeout=1,socket_timeout=1) as cache:
                def redis_ready():
                    try:return cache.ping()
                    except redis.RedisError:return False
                until(redis_ready)
            def drained():
                with psycopg.connect(f.direct) as db:
                    return db.execute('SELECT count(*) FROM outbox o JOIN game_events e ON e.id=o.event_id WHERE e.room_id=%s AND o.published_at IS NULL',(f.room['id'],)).fetchone()[0]==0
            until(drained)
            send('KT3 browser after recovery')
            assert not errors,errors
            alive={key:f.services.processes[key].pid for key in old_pids}
            assert all(alive[k]!=old_pids[k] for k in old_pids)
            assert set(alive.values()).intersection(worker_pids),'Browser made no HTTP request to restarted API'
            f.passed('KT3-Chromium-recovered-services-drain-outbox-no-JS-errors-and-one-open-socket-per-session')
            return {'pages':2,'independent_auth_sessions':2,'page_errors':errors,'message_count_after_retry':1,
                'same_request_id_reused':True,'sockets_per_page_after_recovery':[page.evaluate('window.__kt3Sockets.filter(s=>s.readyState===1).length') for page in pages],
                'api_pids_seen_in_browser_HTTP':sorted(worker_pids),'old_api_pids':old_pids,'replacement_api_pids':alive,
                'test_source_sha256':hashlib.sha256((ROOT/'scripts/check_checkpoint_fault_browser.py').read_bytes()).hexdigest(),
                'limits':['Two desktop pages; mobile/metadata cross-feature regressions run separately.','Test-only shared listener, not a production supervisor test.']}
        finally:
            for context in contexts:context.close()
            browser.close()
