"""Behavior checks for plain announcement channels, schedules and roster publication."""
import asyncio
from uuid import UUID, uuid4

from sqlalchemy import func, select

from app.db.events import append_event
from app.db.models import GameEvent, NoticeMessage, Room, RoomDelivery, ScheduledAnnouncement
from app.db.session import session_factory
from test_chat_timeline import match, command, post, ORIGIN


async def channels(client, base):
    url = base.replace('/api/rooms/','/api/v2/rooms/')+'/channels'
    response = await client.get(url)
    assert response.status_code==200,response.text
    refs = {item['kind']:item for item in response.json()['channels'] if item['kind'] in {'common','announcement'}}
    return url,refs


async def advance(host,base):
    room=(await host.get(base)).json()
    return await post(host,base+'/game/advance',command(expected_phase_type=room['phase_type'],expected_round_number=room['round_number']))


async def send(client,url,**body):
    return await post(client,url+'/messages',command(**body))


async def read(client,url,**query):
    response=await client.get(url+'/timeline',params=query)
    assert response.status_code==200,response.text
    data=response.json()
    assert not any(key in item for item in data['items'] for key in ('sequence','updated_sequence','event_id'))
    return data


def test_plain_notice_scope_cursor_revisions_and_postgame():
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,b,_,outside=clients
            root,refs=await channels(a,base);url=root+'/'+refs['announcement']['id']
            common=root+'/'+refs['common']['id']
            sent=await send(host,url,text='Họp làng 🌙 <script>alert(1)</script>')
            body=command(text='Một lần thôi')
            first=await post(host,url+'/messages',body)
            assert (await post(host,url+'/messages',body))['id']==first['id']
            for actor in (a,b,outside):
                response=await actor.post(url+'/messages',json=command(text='Không được gửi'),headers={'Origin':ORIGIN})
                assert response.status_code in (403,404)
            page=await read(a,url);assert len(page['items'])==2
            original=page['items'][0];assert original['source']=={'kind':'announcement','id':sent['id']}
            assert not original['actions']['edit'] and original['history'] is None
            # A cursor cannot be transplanted between actors or channels.
            assert (await b.get(url+'/changes',params={'cursor':page['next_changes']})).status_code==409
            assert (await a.get(common+'/changes',params={'cursor':page['next_changes']})).status_code==409
            assert (await a.get(common+'/timeline',params={'around_item':original['id']})).status_code==404
            revision=url+'/items/announcement/'+sent['id']+'/revisions'
            assert (await a.post(revision,json=command(action='edit',text='Tấn công'),headers={'Origin':ORIGIN})).status_code==403
            edit=command(action='edit',text='Họp lúc bình minh')
            await post(host,revision,edit);await post(host,revision,edit)
            changes=(await a.get(url+'/changes',params={'cursor':page['next_changes']})).json()
            assert changes['changes'][0]['item']['text']=='Họp lúc bình minh'
            await post(host,revision,command(action='delete'))
            assert len((await read(a,url))['items'])==1
            assert (await a.get(url+'/timeline',params={'around_item':original['id']})).status_code==404
            await post(host,base+'/game/finish',{'result_label':'Kết thúc','result_reason':'Kiểm tra lịch sử'})
            history=(await read(a,url))['items'][0]
            assert history['deleted'] and [entry['action'] for entry in history['history']]==['send','edit','delete']
            assert history['history'][0]['text']==original['text']
            assert not any(history['actions'].values())
            # Lost successful ACKs remain repeatable after finish, new writes do not.
            assert (await post(host,url+'/messages',body))['repeated']
            assert (await host.post(url+'/messages',json=command(text='Sau trận'),headers={'Origin':ORIGIN})).status_code==409
    asyncio.run(run())


def test_notice_reads_reactions_and_hidden_schedules():
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,b,_,_=clients
            root,refs=await channels(a,base);url=root+'/'+refs['announcement']['id']
            page=await read(a,url)
            # Host-only schedules neither create public sources nor change another actor's token/badge.
            scheduled=await send(host,url,text='Bí mật tới sáng',publish_timing='next_phase')
            assert scheduled['source_kind']=='scheduled_announcement'
            assert not (await channels(a,base))[1]['announcement']['unread']
            assert (await a.get(url+'/changes',params={'cursor':page['next_changes']})).json()['next_changes']==page['next_changes']
            assert (await a.get(base+'/game/events/scheduled')).status_code==403
            source=await send(host,url,text='Đọc rồi hãy react')
            assert (await channels(a,base))[1]['announcement']['unread']
            reaction=url+'/items/announcement/'+source['id']+'/reactions'
            assert (await a.put(reaction,json=command(emoji='🐺'),headers={'Origin':ORIGIN})).status_code==409
            item=(await read(a,url))['items'][0]
            ack=await a.post(url+'/read',json={'visible_item_id':item['id']},headers={'Origin':ORIGIN})
            assert ack.status_code==204,ack.text
            assert not (await channels(a,base))[1]['announcement']['unread']
            assert (await channels(b,base))[1]['announcement']['unread']
            body=command(emoji='🐺')
            response=await a.put(reaction,json=body,headers={'Origin':ORIGIN});assert response.status_code==200,response.text
            response=await a.put(reaction,json=body,headers={'Origin':ORIGIN});assert response.status_code==200
            summary=(await read(a,url))['items'][0]['reactions'];assert summary==[{'emoji':'🐺','count':1,'mine':True}]
            assert not (await channels(a,base))[1]['announcement']['unread']
            assert (await read(b,url))['items'][0]['reactions'][0]['mine'] is False
            await advance(host,base)
            assert not (await channels(a,base))[1]['announcement']['capabilities']['react']
            response=await a.request('DELETE',reaction,json=command(emoji='🐺'),headers={'Origin':ORIGIN});assert response.status_code==403
            texts=[item['text'] for item in (await read(a,url))['items']]
            assert texts.count('Bí mật tới sáng')==1
    asyncio.run(run())


def test_schedule_edit_cancel_version_retry_and_release():
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,_,_,_=clients
            root,refs=await channels(a,base);url=root+'/'+refs['announcement']['id'];schedules=base+'/game/events/scheduled'
            source=await send(host,url,text='Bản hẹn cũ',publish_timing='next_phase')
            item=(await host.get(schedules)).json()[0];assert item['version']==1
            body=command(expected_version=1,text='Bản hẹn mới')
            response=await host.patch(schedules+'/'+source['id'],json=body,headers={'Origin':ORIGIN});assert response.status_code==200,response.text
            assert (await host.patch(schedules+'/'+source['id'],json=body,headers={'Origin':ORIGIN})).json()['repeated']
            stale=await host.post(schedules+'/'+source['id']+'/cancel',json=command(expected_version=1),headers={'Origin':ORIGIN});assert stale.status_code==409
            assert (await a.patch(schedules+'/'+source['id'],json=command(expected_version=2,text='Giả mạo'),headers={'Origin':ORIGIN})).status_code==403
            await post(host,base+'/game/pause',{'reason':'Đợi'})
            assert (await read(a,url))['items']==[]
            assert (await host.post(base+'/game/advance',json={'expected_phase_type':'day','expected_round_number':0},headers={'Origin':ORIGIN})).status_code==409
            await post(host,base+'/game/resume')
            await advance(host,base)
            await advance(host,base)
            assert [item['text'] for item in (await read(a,url))['items']]==['Bản hẹn mới']
            # A completed edit can ACK again after release; a new edit cannot resurrect the schedule.
            assert (await host.patch(schedules+'/'+source['id'],json=body,headers={'Origin':ORIGIN})).json()['repeated']
            assert (await host.patch(schedules+'/'+source['id'],json=command(expected_version=2,text='Muộn'),headers={'Origin':ORIGIN})).status_code==404
            cancelled=await send(host,url,text='Hủy trước sáng',publish_timing='next_phase')
            cancel=command(expected_version=1)
            await post(host,schedules+'/'+cancelled['id']+'/cancel',cancel)
            assert (await post(host,schedules+'/'+cancelled['id']+'/cancel',cancel))['repeated']
            await send(host,url,text='Không được đăng khi kết thúc',publish_timing='next_phase')
            await post(host,base+'/game/finish',{'result_label':'Kết thúc','result_reason':'Hết ván'})
            assert [item['text'] for item in (await read(a,url))['items']]==['Bản hẹn mới']
            async with session_factory()() as db:
                assert await db.scalar(select(func.count()).select_from(ScheduledAnnouncement).where(ScheduledAnnouncement.room_id==rid))==0
    asyncio.run(run())


def test_roster_publication_without_message_and_scheduled_optional_text():
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,b,_,_=clients
            root,refs=await channels(a,base);url=root+'/'+refs['announcement']['id']
            target=base+'/game/players/'+ids[1]
            await post(host,target+'/actions',command(action='kill'))
            # Stale state must not accidentally publish a different outcome.
            assert (await host.post(target+'/announce',json=command(publish_notice=False,expected_is_alive=True),headers={'Origin':ORIGIN})).status_code==409
            await post(host,target+'/announce',command(publish_notice=False,expected_is_alive=False))
            assert (await read(a,url))['items']==[]
            room=(await b.get(base)).json();assert not next(item for item in room['members'] if item['user_id']==ids[1])['public_is_alive']
            await post(host,target+'/actions',command(action='revive'))
            await post(host,target+'/announce',command(publish_notice=False,expected_is_alive=True,public_message='Một người đã trở về',publish_timing='next_phase'))
            assert (await read(a,url))['items']==[]
            await advance(host,base)
            assert [item['text'] for item in (await read(a,url))['items']]==['Một người đã trở về']
            room=(await b.get(base)).json();assert next(item for item in room['members'] if item['user_id']==ids[1])['public_is_alive']
            source=(await read(a,url))['items'][0]['source']
            await post(host,url+'/items/announcement/'+source['id']+'/revisions',command(action='delete'))
            room=(await b.get(base)).json();assert next(item for item in room['members'] if item['user_id']==ids[1])['public_is_alive']
    asyncio.run(run())


def test_legacy_notice_full_text_edit_and_pagination():
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,_,_,_=clients
            root,refs=await channels(a,base);url=root+'/'+refs['announcement']['id'];target=base+'/game/players/'+ids[1]
            await post(host,target+'/actions',command(action='kill'))
            await post(host,target+'/announce',command(public_cause='Nguyên nhân cũ',reveal_role=True))
            original=(await read(a,url))['items'][0];assert 'A timeline đã chết.' in original['text'] and 'Nguyên nhân cũ' in original['text']
            await post(host,base+'/game/content/'+original['source']['id']+'/revisions',command(action='edit',text='Nguyên nhân sửa'))
            revised=(await read(a,url))['items'][0];assert revised['text'].endswith('Nguyên nhân sửa') and revised['text'].startswith('A timeline đã chết.')
            await post(host,url+'/items/announcement/'+original['source']['id']+'/revisions',command(action='edit',text='Toàn bộ nội dung thay thế'))
            assert (await read(a,url))['items'][0]['text']=='Toàn bộ nội dung thay thế'
            # Unequal committed ordinals, not UUID/timestamp order, determine all pages.
            for index in range(7):await send(host,url,text=f'Thông báo {index}')
            latest=await read(a,url,limit=3);assert [item['text'] for item in latest['items']]==['Thông báo 4','Thông báo 5','Thông báo 6']
            older=await read(a,url,limit=3,before=latest['next_before']);assert [item['text'] for item in older['items']]==['Thông báo 1','Thông báo 2','Thông báo 3']
            around=await read(a,url,limit=2,around_item=original['id']);assert around['items'][0]['id']==original['id'] and around['next_after']
            await post(host,base+'/game/finish',{'result_label':'Kết thúc','result_reason':'Xem bản gốc'})
            old=(await read(a,url,around_item=original['id']))['items'][0]
            assert [item['text'] for item in old['history']]==[original['text'],revised['text'],'Toàn bộ nội dung thay thế']
    asyncio.run(run())


def test_lobby_announcement_edit_unread_and_reaction():
    async def run():
        async with match(start=False) as (clients,ids,base,rid):
            host,a,_,_,_=clients
            root,refs=await channels(a,base);url=root+'/'+refs['announcement']['id']
            source=await send(host,url,text='Luật phòng trước khi bắt đầu')
            assert (await channels(a,base))[1]['announcement']['unread']
            assert (await read(a,url))['items'][0]['text']=='Luật phòng trước khi bắt đầu'
            await post(host,url+'/items/announcement/'+source['id']+'/revisions',command(action='edit',text='Luật phòng đã chỉnh'))
            assert (await read(a,url))['items'][0]['text']=='Luật phòng đã chỉnh'
            item='announcement:'+source['id']
            assert (await a.post(url+'/read',json={'visible_item_id':item},headers={'Origin':ORIGIN})).status_code==204
            assert (await a.put(url+'/items/announcement/'+source['id']+'/reactions',json=command(emoji='✅'),headers={'Origin':ORIGIN})).status_code==200
            assert (await host.post(url+'/messages',json=command(text='Chưa có pha',publish_timing='next_phase'),headers={'Origin':ORIGIN})).status_code==409
            # Timing must not silently apply to ordinary chat channels.
            assert (await host.post(root+'/'+refs['common']['id']+'/messages',json=command(text='Không hợp lệ',publish_timing='next_phase'),headers={'Origin':ORIGIN})).status_code==422
    asyncio.run(run())


def test_schedule_concurrent_advance_and_edit_have_one_committed_result():
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,_,_,_=clients
            root,refs=await channels(a,base);url=root+'/'+refs['announcement']['id']
            source=await send(host,url,text='Bản trước race',publish_timing='next_phase')
            advance_body=command(expected_phase_type='day',expected_round_number=0)
            edit=command(expected_version=1,text='Bản sau race')
            result=await asyncio.gather(
                host.patch(base+'/game/events/scheduled/'+source['id'],json=edit,headers={'Origin':ORIGIN}),
                host.post(base+'/game/advance',json=advance_body,headers={'Origin':ORIGIN}),
                host.post(base+'/game/advance',json=command(expected_phase_type='day',expected_round_number=0),headers={'Origin':ORIGIN}))
            assert result[0].status_code in (200,404),result[0].text
            assert sorted(item.status_code for item in result[1:])==[200,409]
            page=await read(a,url)
            assert [item['text'] for item in page['items']]==['Bản sau race' if result[0].status_code==200 else 'Bản trước race']
            assert (await host.get(base+'/game/events/scheduled')).json()==[]
            async with session_factory()() as db:
                assert await db.scalar(select(func.count()).select_from(NoticeMessage).where(NoticeMessage.room_id==rid))==1
    asyncio.run(run())


def test_notice_projection_and_recipient_delivery_rollback_together(monkeypatch):
    import app.notice_projection as projection
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,_,_,_=clients
            root,refs=await channels(a,base);url=root+'/'+refs['announcement']['id']
            async with session_factory()() as db:
                baseline=(await db.get(Room,rid)).version
                deliveries=await db.scalar(select(func.count()).select_from(RoomDelivery).where(RoomDelivery.room_id==rid))
            original=projection.project_notice
            async def fail_after_projection(db,event):
                await original(db,event)
                if event.kind=='event.custom_announcement':raise RuntimeError('Simulated downstream failure')
            monkeypatch.setattr(projection,'project_notice',fail_after_projection)
            try:
                await send(host,url,text='Không được commit')
            except RuntimeError as error:assert str(error)=='Simulated downstream failure'
            else:raise AssertionError('Command should fail')
            monkeypatch.setattr(projection,'project_notice',original)
            async with session_factory()() as db:
                assert (await db.get(Room,rid)).version==baseline
                assert await db.scalar(select(func.count()).select_from(NoticeMessage).where(NoticeMessage.room_id==rid))==0
                assert await db.scalar(select(func.count()).select_from(RoomDelivery).where(RoomDelivery.room_id==rid))==deliveries
            assert (await read(a,url))['items']==[]
            assert not (await channels(a,base))[1]['announcement']['unread']
    asyncio.run(run())


def test_announcement_reactions_obey_mute_death_pause_and_wrong_source():
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,b,_,_=clients
            root,refs=await channels(a,base);url=root+'/'+refs['announcement']['id']
            source=await send(host,url,text='Reaction theo quyền chat chung')
            item='announcement:'+source['id'];path=url+'/items/announcement/'+source['id']+'/reactions'
            assert (await a.post(url+'/read',json={'visible_item_id':item},headers={'Origin':ORIGIN})).status_code==204
            async def react():return await a.put(path,json=command(emoji='✅'),headers={'Origin':ORIGIN})
            assert (await react()).status_code==200
            for muted in (True,False):
                response=await host.patch(base+f'/chat/players/{ids[1]}/mute',json=command(muted=muted,reason='Thử quyền'),headers={'Origin':ORIGIN})
                assert response.status_code==200
                assert (await react()).status_code==(403 if muted else 200)
            await post(host,base+f'/game/players/{ids[1]}/actions',command(action='kill'))
            assert not (await channels(a,base))[1]['announcement']['capabilities']['react']
            assert (await react()).status_code==403
            await post(host,base+f'/game/players/{ids[1]}/actions',command(action='revive'))
            await post(host,base+'/game/pause',{'reason':'Thử reaction'})
            assert (await react()).status_code==403
            await post(host,base+'/game/resume')
            assert (await react()).status_code==200
            common=root+'/'+refs['common']['id']
            assert (await a.post(common+'/read',json={'visible_item_id':item},headers={'Origin':ORIGIN})).status_code==404
            assert (await a.put(common+'/items/announcement/'+source['id']+'/reactions',json=command(emoji='🌙'),headers={'Origin':ORIGIN})).status_code==404
            assert (await host.post(common+'/items/announcement/'+source['id']+'/revisions',json=command(action='edit',text='Sai kênh'),headers={'Origin':ORIGIN})).status_code==404
    asyncio.run(run())
