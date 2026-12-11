"""Boundary validation must not rename existing identities or rooms."""
import asyncio
from uuid import UUID, uuid4

import httpx
from sqlalchemy import delete, select

from app.db.models import GameEvent, Room, User
from app.db.session import session_factory
from app.main import app

ORIGIN = {"Origin": "http://localhost:5173"}


def test_short_names_unicode_boundaries_and_legacy_settings() -> None:
    async def run() -> None:
        room_id = user_id = None
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            try:
                bad = await client.post('/api/auth/guest', json={'display_name': 'Ư' * 21}, headers=ORIGIN)
                assert bad.status_code == 422 and not client.cookies
                guest = await client.post('/api/auth/guest', json={'display_name': ' A\u0301' + 'A\u0301' * 19 + ' '}, headers=ORIGIN)
                assert guest.status_code == 200 and guest.json()['display_name'] == 'Á' * 20
                user_id = UUID(guest.json()['id'])
                assert (await client.post('/api/rooms', json={'name': 'W' * 21, 'seat_limit': 2}, headers=ORIGIN)).status_code == 422
                assert (await client.get('/api/rooms/mine')).json() == []
                created = await client.post('/api/rooms', json={'name': '🌙' * 20, 'seat_limit': 2}, headers=ORIGIN)
                assert created.status_code == 201 and created.json()['name'] == '🌙' * 20
                room_id = UUID(created.json()['id']);base = f'/api/rooms/{room_id}'
                assert (await client.patch(base+'/settings', json={'name':'W'*21,'seat_limit':2,'registration_open':True}, headers=ORIGIN)).status_code == 422
                assert (await client.get(base)).json()['name'] == '🌙' * 20
                # Model storage stays wide for data created before this policy.
                legacy_room = 'Phòng cũ ' + 'W' * 111
                legacy_user = 'Người cũ ' + 'W' * 71
                async with session_factory()() as db:
                    room = await db.get(Room, room_id);room.name = legacy_room
                    user = await db.get(User, user_id);user.display_name = legacy_user
                    await db.commit()
                assert (await client.get('/api/auth/me')).json()['display_name'] == legacy_user
                assert (await client.get(base)).json()['name'] == legacy_room
                body = {'seat_limit':3,'registration_open':False,'client_request_id':str(uuid4())}
                changed = await client.patch(base+'/settings', json=body, headers=ORIGIN)
                assert changed.status_code == 200 and changed.json()['name'] == legacy_room
                repeated = await client.patch(base+'/settings', json=body, headers=ORIGIN)
                assert repeated.status_code == 200 and repeated.json()['settings_version'] == changed.json()['settings_version']
                renamed = await client.patch(base+'/settings', json={'name':'  ' + 'A\u0301'*20 + '  ','seat_limit':3,'registration_open':False}, headers=ORIGIN)
                assert renamed.status_code == 200 and renamed.json()['name'] == 'Á' * 20
                async with session_factory()() as db:
                    events = (await db.scalars(select(GameEvent).where(GameEvent.room_id==room_id).order_by(GameEvent.sequence))).all()
                    assert [event.payload['name'] for event in events] == ['🌙'*20,legacy_room,'Á'*20]
            finally:
                async with session_factory()() as db:
                    if room_id:await db.execute(delete(Room).where(Room.id==room_id))
                    if user_id:await db.execute(delete(User).where(User.id==user_id))
                    await db.commit()
    asyncio.run(run())
