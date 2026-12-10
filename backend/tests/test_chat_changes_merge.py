"""Creation-first changes keep cursor boundaries, audiences and fresh authority."""
import asyncio
from uuid import UUID

import pytest
from fastapi import HTTPException
from sqlalchemy import event, update

from app.auth import now_utc
from app.chat import ChatPage, read_chat_page
from app.chat_access import load_chat_access
from app.db.models import ChatMessage, ContentRevision, RoomMember, User
from app.db.events import append_event
from app.db.session import session_factory
from test_chat_page_templates import sources
from test_event_envelope import fixture
from test_chat_timeline import match, command, ORIGIN
from test_channels import catalog, find, v2, addressed
from test_chat_timeline_v2 import fetch, drain


def test_folded_changes_equals_legacy_pages_with_fresh_room_actor_and_recipient_binds():
    async def run():
        async with fixture() as f:
            await sources(f)
            for ri, actor in ((0,0),(1,1),(0,1),(1,0)):
                for channel in ('common','team'):
                    for created in (0,999):
                        async with f.factory() as db:
                            user=await db.get(User,f.players[ri][actor])
                            access=await load_chat_access(db,f.rooms[ri],user.id)
                            args=dict(limit=2,team_label='Shared team' if channel=='team' else None,
                                participant_user_id=None,include_private=True,include_requests=True,access=access)
                            arrivals=await read_chat_page(db,user,f.rooms[ri],channel,None,created,None,
                                include_tombstones=True,**args)
                            expected=arrivals if arrivals.messages else await read_chat_page(db,user,f.rooms[ri],channel,
                                None,None,0,**args)
                            queries=[]
                            def capture(_c,_cu,statement,_p,_ctx,_many): queries.append(statement)
                            engine=f.factory.kw['bind']
                            event.listen(engine.sync_engine,'before_cursor_execute',capture)
                            try:
                                actual=await read_chat_page(db,user,f.rooms[ri],channel,None,None,0,
                                    changes_after_sequence=created,include_tombstones=True,**args)
                            finally:
                                event.remove(engine.sync_engine,'before_cursor_execute',capture)
                            assert len(queries)==1
                            assert actual.model_dump(mode='json')==expected.model_dump(mode='json')
                            assert actual._changes_are_arrivals==bool(arrivals.messages)
                            assert '_changes_are_arrivals' not in ChatPage.model_json_schema()['properties']
    asyncio.run(run())


def test_folded_changes_sees_committed_deletions_and_denies_newly_revoked_member():
    async def read(f,created,updated):
        async with f.factory() as db:
            user=await db.get(User,f.players[0][0])
            return await read_chat_page(db,user,f.rooms[0],'common',None,None,updated,
                limit=30,team_label=None,participant_user_id=None,include_private=True,
                changes_after_sequence=created)
    async def run():
        async with fixture() as f:
            ids=await sources(f)
            initial=await read(f,0,0)
            bound=initial.room_cursor
            assert not (await read(f,bound,bound)).messages
            async with f.factory() as db:
                source=await db.get(ChatMessage,ids[0,'common',0])
                revision=await append_event(db,f.rooms[0],f.owners[0],'content.revision_decided','host',
                    {'request':{'source_event_id':str(source.event_id),'action':'delete'}})
                source.updated_sequence=revision.sequence
                db.add(ContentRevision(room_id=f.rooms[0],source_event_id=source.event_id,deleted_at=now_utc()))
                await db.commit()
            changed=await read(f,bound,bound)
            assert not changed._changes_are_arrivals
            assert len(changed.messages)==1 and changed.messages[0].deleted and changed.messages[0].text==''
            async with f.factory() as db:
                await db.execute(update(RoomMember).where(RoomMember.room_id==f.rooms[0],
                    RoomMember.user_id==f.players[0][0]).values(left_at=now_utc()))
                await db.commit()
            with pytest.raises(HTTPException) as denied:
                await read(f,bound,bound)
            assert denied.value.status_code==403
    asyncio.run(run())


def test_http_changes_keeps_creation_first_tombstones_and_empty_cursor_with_fewer_queries():
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,*_=clients
            ref=find(await catalog(a,base),'common')
            url=v2(base)+'/'+ref['id']
            initial=await fetch(a,url+'/timeline')
            sent=[]
            for i in range(3):
                response=await addressed(host,base,ref,command(text=f'Merged arrival {i}'))
                assert response.status_code==200
                sent.append(response.json()['id'])
            response=await host.post(url+'/items/chat/'+sent[1]+'/revisions',
                json=command(action='delete'),headers={'Origin':ORIGIN})
            assert response.status_code==200
            inserted,changes,cursor=await drain(a,url+'/changes',initial['next_changes'],limit=1)
            assert [m['source']['id'] for m in inserted]==sent
            assert inserted[1]['deleted'] and inserted[1]['text']==''
            engine=session_factory().kw['bind'];queries=[]
            def capture(_c,_cu,statement,_p,_ctx,_many):queries.append(statement)
            event.listen(engine.sync_engine,'before_cursor_execute',capture)
            try:
                empty=await fetch(a,url+'/changes',cursor=cursor)
            finally:
                event.remove(engine.sync_engine,'before_cursor_execute',capture)
            assert empty=={'changes':[],'has_more':False,'next_changes':cursor}
            assert len(queries)==2  # fresh auth/channel + one coherent empty page
            response=await host.post(url+'/items/chat/'+sent[0]+'/revisions',
                json=command(action='edit',text='Committed edit'),headers={'Origin':ORIGIN})
            assert response.status_code==200
            queries.clear();event.listen(engine.sync_engine,'before_cursor_execute',capture)
            try:
                revised=await fetch(a,url+'/changes',cursor=cursor)
            finally:
                event.remove(engine.sync_engine,'before_cursor_execute',capture)
            assert not revised['has_more'] and len(revised['changes'])==1
            assert revised['changes'][0]['insert'] is False
            assert revised['changes'][0]['item']['text']=='Committed edit'
            assert len(queries)==2  # fresh auth/channel + page with bounded reaction summaries
            async with session_factory()() as db:
                await db.execute(update(RoomMember).where(RoomMember.room_id==rid,
                    RoomMember.user_id==UUID(ids[1])).values(consent_version='revoked'))
                await db.commit()
            assert (await a.get(url+'/changes',params={'cursor':revised['next_changes']})).status_code==403
    asyncio.run(run())
