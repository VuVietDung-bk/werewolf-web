"""Reaction folding keeps actor-private counts and a coherent page snapshot."""
import asyncio
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import event, select

from app.chat import ChatPage, read_chat_page
from app.chat_access import load_chat_access
from app.chat_timeline import output_items
from app.db.models import ChatMessage, MessageReaction, User
from app.db.session import session_factory
from test_chat_page_templates import sources
from test_chat_reads import read
from test_chat_timeline import command, match
from test_chat_timeline_v2 import fetch
from test_channels import addressed, catalog, find, v2
from test_event_envelope import fixture
from test_reactions import react


@pytest.mark.parametrize('actor', [0, 1])
def test_reaction_page_matches_legacy_items_across_rooms_and_recipient_filters(actor):
    async def run():
        async with fixture() as f:
            ids = await sources(f)
            async with f.factory() as db:
                for (ri, _channel, _index), source_id in ids.items():
                    source = await db.get(ChatMessage, source_id)
                    for user_id in f.players[ri][:2]:
                        db.add(MessageReaction(room_id=f.rooms[ri], source_event_id=source.event_id,
                                               user_id=user_id, emoji='👨‍👩‍👧‍👦'))
                await db.commit()
            for ri in (0, 1, 0):
                for channel in ('common', 'team'):
                    async with f.factory() as db:
                        user = await db.get(User, f.players[ri][actor])
                        access = await load_chat_access(db, f.rooms[ri], user.id)
                        args = dict(limit=2, team_label='Shared team' if channel == 'team' else None,
                            participant_user_id=None, include_private=True, include_requests=True,
                            changes_after_sequence=0, access=access)
                        ref = SimpleNamespace(capabilities=SimpleNamespace(react=True))
                        legacy = await read_chat_page(db, user, f.rooms[ri], channel, None, None, 0, **args)
                        expected = await output_items(db, legacy.messages, access.room, user, ref)
                        queries = []

                        def capture(_conn, _cursor, sql, _params, _ctx, _many):
                            queries.append(sql)

                        engine = f.factory.kw['bind'].sync_engine
                        event.listen(engine, 'before_cursor_execute', capture)
                        try:
                            page = await read_chat_page(db, user, f.rooms[ri], channel, None, None, 0,
                                                        include_reactions=True, **args)
                            items = await output_items(db, page.messages, access.room, user, ref,
                                                       reaction_summaries=page._reaction_summaries)
                        finally:
                            event.remove(engine, 'before_cursor_execute', capture)
                        assert len(queries) == 1
                        assert page.model_dump(mode='json') == legacy.model_dump(mode='json')
                        assert [item.model_dump(mode='json') for item in items] == [item.model_dump(mode='json') for item in expected]
                        assert all(item.reactions[0].count == 2 and item.reactions[0].mine for item in items)
                        assert '_reaction_summaries' not in ChatPage.model_json_schema()['properties']
    asyncio.run(run())


def test_committed_reactions_do_not_change_a_held_page_but_next_changes_are_fresh():
    async def run():
        async with match() as (clients, ids, base, rid):
            host, a, b, *_ = clients
            ref = find(await catalog(a, base), 'common')
            sent = (await addressed(host, base, ref, command(text='Snapshot reaction source'))).json()
            source = 'chat:' + sent['id']
            for client in (a, b):
                assert (await read(client, base, ref, source)).status_code == 204
            url = v2(base) + '/' + ref['id']
            initial = await fetch(a, url + '/timeline')
            async with session_factory()() as db:
                user = await db.get(User, UUID(ids[1]))
                access = await load_chat_access(db, rid, user.id)
                page = await read_chat_page(db, user, rid, 'common', None, None, 0,
                    limit=30, team_label=None, participant_user_id=None, include_private=True,
                    changes_after_sequence=0, include_reactions=True, access=access)
                assert all(not summaries for summaries in page._reaction_summaries.values())
                assert (await react(a, base, ref, source, emoji='🙂')).status_code == 200
                assert (await react(b, base, ref, source, emoji='🙂')).status_code == 200
                held = await output_items(db, page.messages, access.room, user,
                    SimpleNamespace(capabilities=SimpleNamespace(react=True)),
                    reaction_summaries=page._reaction_summaries)
                assert all(not item.reactions for item in held)
            queries = []

            def capture(_conn, _cursor, sql, _params, _ctx, _many):
                queries.append(sql)

            engine = session_factory().kw['bind'].sync_engine
            event.listen(engine, 'before_cursor_execute', capture)
            try:
                changed = await fetch(a, url + '/changes', cursor=initial['next_changes'])
            finally:
                event.remove(engine, 'before_cursor_execute', capture)
            assert len(queries) == 2
            assert len(changed['changes']) == 1 and changed['changes'][0]['insert'] is False
            assert changed['changes'][0]['item']['reactions'] == [{'emoji': '🙂', 'count': 2, 'mine': True}]
            assert (await react(a, base, ref, source, emoji='🙂', present=False)).status_code == 200
            removed = await fetch(a, url + '/changes', cursor=changed['next_changes'])
            assert removed['changes'][0]['item']['reactions'] == [{'emoji': '🙂', 'count': 1, 'mine': False}]
    asyncio.run(run())
