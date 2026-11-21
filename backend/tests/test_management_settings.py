"""Opaque setting revisions protect independent host windows without exposing room ordering."""
import asyncio
from contextlib import AsyncExitStack
from uuid import UUID,uuid4

import httpx
from sqlalchemy import delete,func,select

from app.db.models import GameEvent,Room,User
from app.db.session import session_factory
from app.main import app

ORIGIN='http://localhost:5173'


async def seed():
    stack=AsyncExitStack();transport=httpx.ASGITransport(app=app)
    clients=[await stack.enter_async_context(httpx.AsyncClient(transport=transport,base_url='http://test')) for _ in range(3)]
    ids=[]
    for index,client in enumerate(clients):
        response=await client.post('/api/auth/guest',json={'display_name':f'Settings {index}'},headers={'Origin':ORIGIN});assert response.status_code==200;ids.append(response.json()['id'])
    room=await clients[0].post('/api/rooms',json={'name':'Settings revision','seat_limit':2},headers={'Origin':ORIGIN});assert room.status_code==201
    data=room.json();joined=await clients[1].post('/api/rooms/join',json={'code':data['code'],'accept_postgame_transcript':True},headers={'Origin':ORIGIN});assert joined.status_code==200
    return stack,clients,ids,data


async def cleanup(rid,ids):
    async with session_factory()() as db:
        await db.execute(delete(Room).where(Room.id==UUID(rid)));await db.execute(delete(User).where(User.id.in_([UUID(uid) for uid in ids])));await db.commit()


def test_room_settings_revision_serializes_writers_and_replays_ack_without_false_chat_conflict():
    async def run():
        stack,clients,ids,room=await seed();host,player,outsider=clients;url='/api/rooms/'+room['id']
        async def patch(client,body):return await client.patch(url+'/settings',json=body,headers={'Origin':ORIGIN})
        try:
            assert room['settings_version'] is None
            bodies=[{'name':name,'seat_limit':2,'registration_open':False,'expected_settings_version':None,'client_request_id':str(uuid4())} for name in ['Window A','Window B']]
            attempts=await asyncio.gather(*(patch(host,body) for body in bodies));assert sorted(row.status_code for row in attempts)==[200,409]
            winner=next(index for index,row in enumerate(attempts) if row.status_code==200);version=attempts[winner].json()['settings_version'];assert version
            repeated=await patch(host,bodies[winner]);assert repeated.status_code==200 and repeated.json()['settings_version']==version
            assert (await patch(host,{**bodies[winner],'name':'Collision'})).status_code==409
            assert (await patch(player,bodies[winner])).status_code==403
            assert (await patch(outsider,bodies[winner])).status_code==403
            assert (await player.get(url)).json()['settings_version'] is None
            sent=await player.post(url+'/chat/messages',json={'client_request_id':str(uuid4()),'channel':'common','text':'Unrelated chat'},headers={'Origin':ORIGIN});assert sent.status_code==200
            assert (await host.get(url)).json()['settings_version']==version
            next_body={**bodies[winner],'name':'After chat','expected_settings_version':version,'client_request_id':str(uuid4())}
            assert (await patch(host,next_body)).status_code==200
            assert (await patch(host,{**next_body,'client_request_id':str(uuid4())})).status_code==409
            async with session_factory()() as db:
                count=await db.scalar(select(func.count()).select_from(GameEvent).where(GameEvent.room_id==UUID(room['id']),GameEvent.kind=='room.settings_updated'));assert count==2
        finally:await stack.aclose();await cleanup(room['id'],ids)
    asyncio.run(run())


def test_policy_revision_concurrent_save_retry_legacy_compatibility_and_host_only_token():
    async def run():
        stack,clients,ids,room=await seed();host,player,outsider=clients;url='/api/rooms/'+room['id']+'/chat'
        async def patch(client,body):return await client.patch(url+'/policy',json=body,headers={'Origin':ORIGIN})
        try:
            initial=(await host.get(url+'/context')).json();assert initial['policy_version'] is None
            bodies=[{**initial['policy'],'slow_mode_seconds':slow,'expected_policy_version':None,'client_request_id':str(uuid4())} for slow in [2,3]]
            attempts=await asyncio.gather(*(patch(host,body) for body in bodies));assert sorted(row.status_code for row in attempts)==[200,409]
            winner=next(index for index,row in enumerate(attempts) if row.status_code==200)
            repeated=await patch(host,bodies[winner]);assert repeated.status_code==200 and repeated.json()['repeated']
            current=(await host.get(url+'/context')).json();assert current['policy_version']==attempts[winner].json()['event_id']
            assert (await player.get(url+'/context')).json()['policy_version'] is None
            assert (await patch(player,bodies[winner])).status_code==403 and (await patch(outsider,bodies[winner])).status_code==403
            assert (await patch(host,{**bodies[winner],'slow_mode_seconds':5,'client_request_id':str(uuid4())})).status_code==409
            sent=await host.post(url+'/messages',json={'client_request_id':str(uuid4()),'channel':'common','text':'Unrelated policy chat'},headers={'Origin':ORIGIN});assert sent.status_code==200
            assert (await host.get(url+'/context')).json()['policy_version']==current['policy_version']
            valid={**current['policy'],'slow_mode_seconds':4,'expected_policy_version':current['policy_version'],'client_request_id':str(uuid4())}
            assert (await patch(host,valid)).status_code==200
            legacy={**current['policy'],'slow_mode_seconds':6,'client_request_id':str(uuid4())}
            assert (await patch(host,legacy)).status_code==200
            assert (await patch(host,legacy)).json()['repeated']
        finally:await stack.aclose();await cleanup(room['id'],ids)
    asyncio.run(run())
