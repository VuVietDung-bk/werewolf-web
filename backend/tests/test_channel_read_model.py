"""Checkpoint seek bounds and typed latest-source metadata retain read semantics."""
import asyncio
from uuid import UUID

from sqlalchemy import select

from app.db.models import ChannelRead, ChatMessage, PrivateMessage, RoomDelivery
from app.db.session import session_factory
from test_chat_timeline import command, match, post, ORIGIN
from test_channels import addressed, catalog, find, v2
from test_chat_reads import read


async def common_state(actor, base):
    return find((await actor.get(v2(base)+'/snapshot')).json()['channels'], 'common')


def test_edits_reactions_deletes_and_missing_checkpoint_do_not_invent_unread():
    async def run():
        async with match() as (clients, ids, base, room_id):
            host, a, *_ = clients
            common = find(await catalog(host, base), 'common')
            first = (await addressed(host, base, common, command(text='Older creation'))).json()
            second = (await addressed(host, base, common, command(text='Latest creation'))).json()
            assert (await read(a, base, common, 'chat:'+second['id'])).status_code == 204
            path=v2(base)+'/'+common['id']+'/items/chat/'
            await post(host,path+first['id']+'/revisions',command(action='edit',text='Edited old creation'))
            state=await common_state(a,base)
            assert not state['unread'] and state['last_activity_id']=='chat:'+second['id']
            reaction=await a.put(path+first['id']+'/reactions',json=command(emoji='👍'),headers={'Origin':ORIGIN})
            assert reaction.status_code==200
            assert not (await common_state(a,base))['unread']
            third=(await addressed(host,base,common,command(text='New but then deleted'))).json()
            assert (await common_state(a,base))['unread']
            await post(host,path+third['id']+'/revisions',command(action='delete'))
            state=await common_state(a,base)
            assert not state['unread'] and state['last_activity_id']=='chat:'+second['id']
            await post(host,path+second['id']+'/revisions',command(action='delete'))
            assert (await common_state(a,base))['last_activity_id']=='chat:'+first['id']
            # A sparse/imported history may lack the checkpoint's old delivery.
            # The optimization must fall back to full proof, not skip new sources.
            async with session_factory()() as db:
                checkpoint=await db.get(ChannelRead,(room_id,UUID(ids[1]),UUID(common['id'])))
                receipt=await db.scalar(select(RoomDelivery).where(RoomDelivery.room_id==room_id,
                    RoomDelivery.user_id==UUID(ids[1]),RoomDelivery.position==checkpoint.position))
                await db.delete(receipt);await db.commit()
            assert not (await common_state(a,base))['unread']
            fourth=(await addressed(host,base,common,command(text='New after sparse checkpoint'))).json()
            state=await common_state(a,base)
            assert state['unread'] and state['last_activity_id']=='chat:'+fourth['id']
    asyncio.run(run())


def test_latest_dm_activity_preserves_source_kind_when_uuid_collides():
    async def run():
        async with match() as (clients, ids, base, room_id):
            host,a,b,*_=clients
            dm=find(await catalog(host,base),'moderator_dm',participant_user_id=ids[1])
            chat=(await addressed(host,base,dm,command(text='Chat source'))).json()
            private=await post(host,base+f'/game/players/{ids[1]}/private-messages',command(text='Private source'))
            async with session_factory()() as db:
                source=await db.scalar(select(PrivateMessage).where(PrivateMessage.event_id==UUID(private['event_id'])))
                source.id=UUID(chat['id']);await db.commit()
            before_b=(await b.get(v2(base)+'/snapshot')).json()
            state=find(await catalog(a,base),'moderator_dm')
            assert state['last_activity_id']=='private_message:'+chat['id']
            assert (await read(a,base,dm,state['last_activity_id'])).status_code==204
            await post(host,v2(base)+f"/{dm['id']}/items/private_message/{chat['id']}/revisions",command(action='delete'))
            state=find(await catalog(a,base),'moderator_dm')
            assert state['last_activity_id']=='chat:'+chat['id'] and not state['unread']
            assert (await b.get(v2(base)+'/snapshot')).json()==before_b
    asyncio.run(run())


def test_prepared_read_expressions_rebind_actor_and_room_on_every_request():
    async def run():
        async with match() as (one, ids1, base1, _):
            async with match() as (two, ids2, base2, _):
                first=find(await catalog(one[0],base1),'common')
                second=find(await catalog(two[0],base2),'common')
                message1=(await addressed(one[0],base1,first,command(text='Only room one'))).json()
                message2=(await addressed(two[0],base2,second,command(text='Only room two'))).json()
                for _ in range(3):
                    for actor,base,ref,message in [(one[1],base1,first,message1),(two[1],base2,second,message2)]:
                        state=await common_state(actor,base)
                        assert state['id']==ref['id'] and state['last_activity_id']=='chat:'+message['id']
                        assert state['unread']
                assert (await read(one[1],base1,first,'chat:'+message1['id'])).status_code==204
                assert not (await common_state(one[1],base1))['unread']
                assert (await common_state(one[2],base1))['unread']
                assert (await common_state(two[1],base2))['unread']
                for host,base in [(one[0],base1),(two[0],base2)]:
                    state=await common_state(host,base)
                    assert state['last_activity_id'] is None and not state['unread']
    asyncio.run(run())
