"""Denied and postgame badge reads must not evaluate unread source work."""
import asyncio
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import event, select, update

from app import auth, chat_badges
from app.db.events import append_event
from app.db.models import ChatMessage, Room, RoomChannel, RoomMember
from test_event_envelope import fixture
from test_read_state_query import tokens


def test_badge_checkpoint_and_source_work_stays_behind_fresh_authority():
    async def run():
        async with fixture() as f:
            cookies = await tokens(f)
            token = cookies[1][0]
            rid, actor = f.rooms[0], f.players[0][0]
            async with f.factory() as db:
                outsider, outsider_token = auth.new_session(f.players[1][0])
                db.add(outsider)
                source = await append_event(db, rid, f.owners[0], 'chat.sent', 'room', {'channel': 'common'})
                db.add(ChatMessage(room_id=rid, event_id=source.id, sequence=source.sequence,
                    updated_sequence=source.sequence, channel='common', sender_user_id=f.owners[0],
                    recipient_ids=[], text='Only authorized badge reads evaluate this source', created_at=source.created_at))
                await db.commit()
                common = await db.scalar(select(RoomChannel.id).where(RoomChannel.room_id == rid, RoomChannel.kind == 'common'))
            engine = f.factory.kw['bind']

            async def check(room_id, cookie, expected, *, empty=True, expected_actor=None):
                captured = []

                def capture(_c, _cu, statement, parameters, _ctx, _many):
                    captured.append((statement, parameters))

                async with f.factory() as db:
                    event.listen(engine.sync_engine, 'before_cursor_execute', capture)
                    try:
                        try:
                            value = await chat_badges.load_authenticated_read_state(db, room_id, cookie,
                                expected_actor=expected_actor)
                            status = 200
                        except HTTPException as error:
                            value, status = None, error.status_code
                    finally:
                        event.remove(engine.sync_engine, 'before_cursor_execute', capture)
                    assert status == expected
                    if status == 200:
                        assert value == (set() if empty else {common})
                    assert len(captured) == 1
                    if expected != 200 or empty:
                        statement, parameters = captured[0]
                        plan = (await (await db.connection()).exec_driver_sql(
                            'EXPLAIN (ANALYZE,FORMAT JSON) ' + statement, parameters)).scalar_one()[0]['Plan']

                        def nodes(node):
                            yield node
                            for child in node.get('Plans', []):
                                yield from nodes(child)

                        source_tables = {'channel_reads', 'room_channels', 'room_deliveries', 'game_events',
                            'chat_messages', 'content_revisions', 'notice_messages', 'private_messages',
                            'vote_activity', 'role_requests'}
                        work = [node for node in nodes(plan) if node.get('Relation Name') in source_tables]
                        assert work
                        assert all(node['Actual Loops'] == 0 for node in work)

            await check(rid, token, 200, empty=False)
            await check(rid, 'invalid-cookie', 401)
            await check(uuid4(), token, 404)
            await check(rid, outsider_token, 403)
            await check(rid, token, 401, expected_actor=f.players[1][0])
            async with f.factory() as db:
                await db.execute(update(RoomMember).where(RoomMember.room_id == rid, RoomMember.user_id == actor)
                    .values(left_at=auth.now_utc()))
                await db.commit()
            await check(rid, token, 403)
            async with f.factory() as db:
                await db.execute(update(RoomMember).where(RoomMember.room_id == rid, RoomMember.user_id == actor)
                    .values(left_at=None, consent_version='withdrawn'))
                await db.commit()
            await check(rid, token, 403)
            async with f.factory() as db:
                await db.execute(update(Room).where(Room.id == rid).values(status='finished'))
                await db.execute(update(RoomMember).where(RoomMember.room_id == rid, RoomMember.user_id == actor)
                    .values(left_at=auth.now_utc(), consent_version=auth.POSTGAME_POLICY_VERSION))
                await db.commit()
            await check(rid, token, 200)
            await check(rid, cookies[0][0], 200)
    asyncio.run(run())
