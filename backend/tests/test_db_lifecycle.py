"""Slow/cancelled transports must not retain a database lease after producing output."""
import asyncio
import json

import httpx

from app.db.session import session_factory
from app.main import app
from test_chat_timeline import match, command, ORIGIN
from test_channels import catalog, find, v2
from test_live import ASGISocket
from test_live_v2 import Socket


async def observe_http_lifecycle():
    observations = []
    async with match() as (clients, _ids, base, _room):
        host, player, *_ = clients
        channel = find(await catalog(host, base), 'common')
        for name, actor, method, path, body, cancel in [
            ('snapshot-slow-send', player, 'GET', v2(base)+'/snapshot', None, False),
            ('read-state-cancelled-send', player, 'GET', v2(base)+'/read-state', None, True),
            ('committed-chat-slow-send', host, 'POST', v2(base)+'/'+channel['id']+'/messages', command(text='Committed before slow response'), False),
            ('unauthorized-response', clients[-1], 'GET', v2(base)+'/snapshot', None, False),
        ]:
            entered, release = asyncio.Event(), asyncio.Event()
            async def wrapper(scope, receive, send):
                async def blocked(message):
                    if message['type'] == 'http.response.start':
                        entered.set(); await release.wait()
                    await send(message)
                await app(scope, receive, blocked)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=wrapper),base_url='http://test',cookies=actor.cookies) as client:
                task=asyncio.create_task(client.request(method,path,json=body,headers={'Origin':ORIGIN}))
                try:
                    await asyncio.wait_for(entered.wait(),3)
                    held=session_factory().kw['bind'].sync_engine.pool.checkedout()
                    if cancel:
                        task.cancel();await asyncio.gather(task,return_exceptions=True);status='cancelled'
                    else:
                        release.set();response=await asyncio.wait_for(task,3);status=response.status_code
                        assert status==(403 if name=='unauthorized-response' else 200),(name,status)
                    await asyncio.sleep(0)
                    remaining=session_factory().kw['bind'].sync_engine.pool.checkedout()
                    assert remaining==0,(name,remaining)
                    observations.append({'case':name,'checked_out_while_send_blocked':held,'checked_out_after':remaining,'status':status})
                finally:
                    release.set()
                    if not task.done():task.cancel()
                    await asyncio.gather(task,return_exceptions=True)
    return observations


async def observe_websocket_lifecycle():
    observations=[]
    async with match() as (clients,_ids,base,_room):
        player=clients[1]
        for name,socket,expected_type,cancel in [
            ('v2-resync-slow-send',Socket(base,player,'invalid'), 'websocket.send',False),
            ('v2-resync-cancelled-send',Socket(base,player,'invalid'), 'websocket.send',True),
            ('v2-unauthenticated-close',Socket(base,player), 'websocket.close',False),
            ('legacy-unauthenticated-close',ASGISocket(base+'/live',None), 'websocket.close',False),
        ]:
            if name=='v2-unauthenticated-close':socket.scope['headers']=[(b'origin',ORIGIN.encode())]
            entered,release=asyncio.Event(),asyncio.Event()
            async def send(message):
                if message['type']==expected_type:
                    entered.set();await release.wait()
                await socket.output.put(message)
            socket.task=asyncio.create_task(app(socket.scope,socket.input.get,send))
            await socket.input.put({'type':'websocket.connect'})
            try:
                await asyncio.wait_for(entered.wait(),3)
                held=session_factory().kw['bind'].sync_engine.pool.checkedout()
                if cancel:socket.task.cancel()
                else:release.set()
                await asyncio.wait_for(asyncio.gather(socket.task,return_exceptions=cancel),3)
                remaining=session_factory().kw['bind'].sync_engine.pool.checkedout()
                assert remaining==0,(name,remaining)
                observations.append({'case':name,'checked_out_while_send_blocked':held,'checked_out_after':remaining})
            finally:
                release.set()
                if not socket.task.done():socket.task.cancel()
                await asyncio.gather(socket.task,return_exceptions=True)
    return observations


def test_http_does_not_hold_connection_during_slow_or_cancelled_send():
    rows=asyncio.run(observe_http_lifecycle())
    assert all(row['checked_out_while_send_blocked']==0 for row in rows),rows


def test_websocket_rejection_does_not_hold_connection_during_slow_or_cancelled_send():
    rows=asyncio.run(observe_websocket_lifecycle())
    assert all(row['checked_out_while_send_blocked']==0 for row in rows),rows


def test_cancelling_connected_websocket_during_valid_frame_send_releases_feed_and_db(monkeypatch):
    from app import live,live_v2
    monkeypatch.setattr(live,'POLL_INTERVAL_SECONDS',.02)
    async def run():
        async with match() as (clients,_ids,base,room_id):
            host,player,*_=clients
            socket=Socket(base,player)
            entered,release=asyncio.Event(),asyncio.Event()
            async def blocked_send(message):
                if message['type']=='websocket.send' and json.loads(message.get('text','{}')).get('type')=='invalidation':
                    entered.set();await release.wait()
                await socket.output.put(message)
            socket.task=asyncio.create_task(app(socket.scope,socket.input.get,blocked_send))
            await socket.input.put({'type':'websocket.connect'})
            try:
                assert (await asyncio.wait_for(socket.output.get(),2))['type']=='websocket.accept'
                assert (await socket.frame())['type']=='ready'
                channel=find(await catalog(host,base),'common')
                response=await host.post(v2(base)+'/'+channel['id']+'/messages',json=command(text='Cancel during valid live delivery'),headers={'Origin':ORIGIN})
                assert response.status_code==200
                await asyncio.wait_for(entered.wait(),2)
                assert session_factory().kw['bind'].sync_engine.pool.checkedout()==0
                socket.task.cancel()
                result=await asyncio.wait_for(asyncio.gather(socket.task,return_exceptions=True),2)
                assert isinstance(result[0],asyncio.CancelledError)
                assert room_id not in live_v2.hub.feeds
                assert session_factory().kw['bind'].sync_engine.pool.checkedout()==0
            finally:
                release.set()
                if not socket.task.done():socket.task.cancel()
                await asyncio.gather(socket.task,return_exceptions=True)
    asyncio.run(run())


async def observe_icon_lifecycle():
    from test_icons import picture
    observations=[]
    async with match(start=False) as (clients,_ids,base,_room):
        host=clients[0];entered,release=asyncio.Event(),asyncio.Event()
        async def chunks():
            raw=picture();yield raw[:8]
            entered.set();await release.wait();yield raw[8:]
        task=asyncio.create_task(host.post(base+'/icons',content=chunks(),headers={'Origin':ORIGIN,'Content-Type':'image/png'}))
        try:
            await asyncio.wait_for(entered.wait(),3)
            held=session_factory().kw['bind'].sync_engine.pool.checkedout()
            release.set();response=await asyncio.wait_for(task,3)
            assert response.status_code==201,response.text
            observations.append({'case':'icon-upload-awaiting-body','checked_out_while_send_blocked':held,
                'checked_out_after':session_factory().kw['bind'].sync_engine.pool.checkedout(),'status':response.status_code})
        finally:
            release.set()
            if not task.done():task.cancel()
            await asyncio.gather(task,return_exceptions=True)
    return observations


def test_icon_upload_has_no_lease_while_waiting_for_body():
    rows=asyncio.run(observe_icon_lifecycle())
    assert all(row['checked_out_while_send_blocked']==0 and row['checked_out_after']==0 for row in rows),rows


import pytest


@pytest.mark.parametrize('change',['freeze','logout','disconnect'])
def test_icon_upload_rechecks_after_body_and_cleans_up_on_disconnect(change):
    from sqlalchemy import func,select
    from app.db.models import GameEvent,RoleIcon
    from test_chat_timeline import post
    from test_icons import picture
    async def run():
        async with match(start=False) as (clients,_ids,base,room_id):
            host=clients[0];entered,release=asyncio.Event(),asyncio.Event()
            async def chunks():
                raw=picture();yield raw[:8]
                entered.set();await release.wait();yield raw[8:]
            task=asyncio.create_task(host.post(base+'/icons',content=chunks(),headers={'Origin':ORIGIN,'Content-Type':'image/png'}))
            try:
                await asyncio.wait_for(entered.wait(),3)
                assert session_factory().kw['bind'].sync_engine.pool.checkedout()==0
                if change=='disconnect':
                    task.cancel();await asyncio.gather(task,return_exceptions=True)
                else:
                    if change=='freeze':
                        response=await host.patch(base+'/settings',json={'name':'Freeze during upload','seat_limit':3,'registration_open':False},headers={'Origin':ORIGIN})
                        assert response.status_code==200
                        await asyncio.wait_for(post(host,base+'/roles/distribute-random'),3)
                    else:assert (await host.post('/api/auth/logout',headers={'Origin':ORIGIN})).status_code==204
                    release.set();response=await asyncio.wait_for(task,3)
                    assert response.status_code==(409 if change=='freeze' else 401),response.text
                assert session_factory().kw['bind'].sync_engine.pool.checkedout()==0
                async with session_factory()() as db:
                    assert await db.scalar(select(func.count()).select_from(RoleIcon).where(RoleIcon.room_id==room_id))==0
                    assert await db.scalar(select(func.count()).select_from(GameEvent).where(GameEvent.room_id==room_id,GameEvent.kind=='role.icon_uploaded'))==0
            finally:
                release.set()
                if not task.done():task.cancel()
                await asyncio.gather(task,return_exceptions=True)
    asyncio.run(run())
