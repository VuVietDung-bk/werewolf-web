"""Mode-aware vote API, public projection and recipient-scoped privacy."""
import asyncio
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, select

from app.db.models import GameEvent, Room, RoomDelivery, RoomMember, User, VoteActivity, VoteBallot, VoteRound
from app.db.session import session_factory
from test_chat_timeline import match, command, post, ORIGIN


def roots(base):
    v2=base.replace('/api/rooms/','/api/v2/rooms/')
    return base+'/votes',v2+'/votes',v2+'/channels'


async def channel(client,base):
    old,v2,registry=roots(base)
    ref=next(item for item in (await client.get(registry)).json()['channels'] if item['kind']=='vote')
    return registry+'/'+ref['id'],ref


async def timeline(client,url,round_id,**params):
    response=await client.get(url+'/timeline',params={'round_id':round_id,**params})
    assert response.status_code==200,response.text
    return response.json()


async def cast(client,v2,vote_id,mode='secret',**payload):
    return await post(client,v2+'/'+vote_id+'/ballots',command(expected_visibility=mode,**payload))


def test_visibility_immutable_actor_bound_and_legacy_public_gate():
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,b,_,outside=clients;old,v2,registry=roots(base)
            body=command(visibility='public',countdown_seconds=60)
            result=await post(host,old,body);vote_id=result['vote_round_id']
            assert (await post(host,old,body))['repeated']
            assert (await host.post(old,json={**body,'visibility':'secret'},headers={'Origin':ORIGIN})).status_code==409
            assert (await a.get(old+'/latest')).status_code==426
            assert (await a.post(old+'/'+vote_id+'/ballots',json=command(choice='skip'),headers={'Origin':ORIGIN})).status_code==426
            state=(await a.get(v2+'/'+vote_id)).json()
            assert state['visibility']=='public' and state['my_choice'] is None and state['submitted_count'] is None
            assert (await outside.get(v2)).status_code==403
            assert (await a.get(old+'/'+vote_id+'/review')).status_code==403
            assert (await a.post(v2+'/'+vote_id+'/ballots',json=command(choice='skip',expected_visibility='secret'),headers={'Origin':ORIGIN})).status_code==409
            invalid=await a.post(v2+'/'+vote_id+'/ballots',json=command(choice='skip',expected_visibility='public',visibility='secret'),headers={'Origin':ORIGIN})
            assert invalid.status_code==422
            body=command(choice='target',target_user_id=ids[2],expected_visibility='public')
            await post(a,v2+'/'+vote_id+'/ballots',body)
            # Another actor cannot use a known request ID even with an identical body.
            assert (await b.post(v2+'/'+vote_id+'/ballots',json=body,headers={'Origin':ORIGIN})).status_code==409
            assert (await post(a,v2+'/'+vote_id+'/ballots',body))['repeated']
            async with session_factory()() as db:
                assert await db.scalar(select(func.count()).select_from(VoteActivity).where(VoteActivity.room_id==rid))==2
                vote=await db.get(VoteRound,UUID(vote_id));assert vote.visibility=='public'
    asyncio.run(run())


def test_public_change_skip_withdraw_pagination_read_and_no_auto_gameplay():
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,b,c,_=clients;old,v2,registry=roots(base)
            vote_id=(await post(host,old,command(visibility='public')))['vote_round_id']
            url,ref=await channel(b,base)
            first=await timeline(b,url,vote_id)
            first_item=first['items'][0]
            assert first_item['source']['kind']=='vote_activity' and not any(first_item['actions'].values())
            assert (await b.post(url+'/read',json={'visible_item_id':first_item['id']},headers={'Origin':ORIGIN})).status_code==204
            for payload in [dict(choice='target',target_user_id=ids[2]),dict(choice='target',target_user_id=ids[3]),dict(choice='skip'),dict(choice='withdraw')]:
                await cast(a,v2,vote_id,'public',**payload)
            latest=await timeline(b,url,vote_id,limit=2)
            assert [item['text'] for item in latest['items']]==['bỏ qua (trước đó: C timeline)','rút phiếu (trước đó: bỏ qua)']
            older=await timeline(b,url,vote_id,limit=2,before=latest['next_before'])
            assert [item['text'] for item in older['items']]==['vote B timeline','vote C timeline (trước đó: B timeline)']
            assert all(item['author']['id']==ids[1] and not item['author']['is_host'] for item in latest['items'])
            assert all(not any(key in item for key in ('sequence','updated_sequence','event_id')) for item in latest['items'])
            ref=next(item for item in (await b.get(registry)).json()['channels'] if item['kind']=='vote');assert ref['unread']
            assert (await b.post(url+'/read',json={'visible_item_id':latest['items'][-1]['id']},headers={'Origin':ORIGIN})).status_code==204
            ref=next(item for item in (await b.get(registry)).json()['channels'] if item['kind']=='vote');assert not ref['unread']
            assert (await b.post(url+'/messages',json=command(text='Không phải chat'),headers={'Origin':ORIGIN})).status_code==409
            source=latest['items'][-1]['source']
            assert (await b.put(url+'/items/vote_activity/'+source['id']+'/reactions',json=command(emoji='🐺'),headers={'Origin':ORIGIN})).status_code==404
            await post(host,old+'/'+vote_id+'/close',command())
            review=(await host.get(old+'/'+vote_id+'/review')).json();assert review['withdrawn_count']==1 and review['not_submitted_count']==2
            await post(host,old+'/'+vote_id+'/decision',command(decision_text='Không loại ai',reason='Quản trò xử lý theo role'))
            room=(await b.get(base)).json();assert room['phase_type']=='day' and all(item['public_is_alive'] for item in room['members'])
            await post(host,base+'/game/finish',{'result_label':'Xong','result_reason':'Kiểm tra vote'})
            assert len((await timeline(b,url,vote_id))['items'])==6
            assert (await b.get(v2+'/'+vote_id)).json()['eligible'] is False
    asyncio.run(run())


def test_secret_ballot_changes_no_other_cursor_badge_delivery_or_public_version():
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,b,_,_=clients;old,v2,registry=roots(base)
            vote_id=(await post(host,old,command()))['vote_round_id']
            assert (await a.get(v2+'/'+vote_id)).json()['visibility']=='secret'
            url,ref=await channel(a,base)
            page=await timeline(a,url,vote_id)
            assert (await a.post(url+'/read',json={'visible_item_id':page['items'][-1]['id']},headers={'Origin':ORIGIN})).status_code==204
            catalog_before=(await a.get(registry)).json()
            version=(await a.get(base)).json()['version']
            async with session_factory()() as db:
                deliveries=await db.scalar(select(func.count()).select_from(RoomDelivery).where(RoomDelivery.room_id==rid,RoomDelivery.user_id==UUID(ids[1])))
            for payload in [dict(choice='target',target_user_id=ids[1]),dict(choice='skip'),dict(choice='withdraw')]:
                await cast(b,v2,vote_id,**payload)
            assert (await a.get(registry)).json()==catalog_before
            assert (await a.get(base)).json()['version']==version
            response=(await a.get(url+'/changes',params={'cursor':page['next_changes'],'round_id':vote_id})).json()
            assert response=={'changes':[],'next_changes':page['next_changes'],'has_more':False}
            assert (await a.get(v2+'/'+vote_id)).json()['my_choice'] is None
            assert (await b.get(v2+'/'+vote_id)).json()['my_choice']=='withdrawn'
            assert (await a.get(v2+'/'+vote_id)).json()['submitted_count'] is None
            assert (await host.get(old+'/'+vote_id+'/review')).json()['withdrawn_count']==1
            async with session_factory()() as db:
                assert await db.scalar(select(func.count()).select_from(RoomDelivery).where(RoomDelivery.room_id==rid,RoomDelivery.user_id==UUID(ids[1])))==deliveries
                assert await db.scalar(select(func.count()).select_from(VoteActivity).where(VoteActivity.room_id==rid))==1
    asyncio.run(run())


def test_public_secret_round_scopes_are_distinct_and_full_audit_is_postgame():
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,b,_,_=clients;old,v2,registry=roots(base)
            public=(await post(host,old,command(visibility='public')))['vote_round_id']
            await cast(a,v2,public,'public',choice='skip')
            await post(host,old+'/'+public+'/close',command())
            secret=(await post(host,old,command()))['vote_round_id']
            await cast(b,v2,secret,choice='target',target_user_id=ids[1])
            url,ref=await channel(a,base)
            public_page=await timeline(a,url,public)
            secret_page=await timeline(a,url,secret)
            assert len(public_page['items'])==3 and len(secret_page['items'])==1
            assert (await a.get(url+'/changes',params={'cursor':public_page['next_changes'],'round_id':secret})).status_code==409
            assert (await a.get(url+'/timeline',params={'round_id':secret,'around_item':public_page['items'][1]['id']})).status_code==404
            first=(await a.get(v2,params={'limit':1})).json();assert first['items'][0]['id']==secret and first['next_before']
            second=(await a.get(v2,params={'before':first['next_before'],'limit':1})).json();assert second['items'][0]['id']==public and second['next_before'] is None
            await post(host,old+'/'+secret+'/close',command())
            await post(host,base+'/game/finish',{'result_label':'Xong','result_reason':'Xem cả hai mode'})
            events=(await a.get(base+'/transcript',params={'category':'vote','limit':100})).json()['events']
            ballots=[event for event in events if event['kind']=='vote.ballot_submitted']
            assert {item['payload']['visibility'] for item in ballots}=={'public','secret'}
            assert len([item for item in events if item['kind']=='vote.ballot_published'])==1
            assert (await a.get(old+'/'+secret+'/review')).status_code==403
    asyncio.run(run())


def test_public_retry_concurrency_and_close_race():
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,_,_,_=clients;old,v2,_=roots(base)
            vote=(await post(host,old,command(visibility='public')))['vote_round_id']
            body=command(choice='skip',expected_visibility='public')
            replies=await asyncio.gather(*[a.post(v2+'/'+vote+'/ballots',json=body,headers={'Origin':ORIGIN}) for _ in range(3)])
            assert all(item.status_code==200 for item in replies)
            assert sorted(item.json()['repeated'] for item in replies)==[False,True,True]
            replies=await asyncio.gather(
                a.post(v2+'/'+vote+'/ballots',json=command(choice='withdraw',expected_visibility='public'),headers={'Origin':ORIGIN}),
                host.post(old+'/'+vote+'/close',json=command(),headers={'Origin':ORIGIN}))
            assert replies[1].status_code==200 and replies[0].status_code in (200,409)
            url,_=await channel(a,base)
            items=(await timeline(a,url,vote))['items']
            assert sum(item['text']=='bỏ qua' for item in items)==1
            assert items[-1]['text']=='Vòng vote đã đóng.'
            assert len(items)==(4 if replies[0].status_code==200 else 3)
    asyncio.run(run())


def test_public_ballot_projection_delivery_and_state_roll_back_together(monkeypatch):
    import app.vote_projection as projection
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,b,_,_=clients;old,v2,registry=roots(base)
            vote=(await post(host,old,command(visibility='public')))['vote_round_id']
            catalog=(await b.get(registry)).json();version=(await b.get(base)).json()['version']
            async with session_factory()() as db:
                count=await db.scalar(select(func.count()).select_from(GameEvent).where(GameEvent.room_id==rid))
                delivery=await db.scalar(select(func.count()).select_from(RoomDelivery).where(RoomDelivery.room_id==rid))
            original=projection.project_vote_activity
            async def fail(db,event):
                await original(db,event)
                if event.kind=='vote.ballot_published':raise RuntimeError('Simulated vote projection failure')
            monkeypatch.setattr(projection,'project_vote_activity',fail)
            try:await cast(a,v2,vote,'public',choice='skip')
            except RuntimeError as error:assert str(error)=='Simulated vote projection failure'
            else:raise AssertionError('Expected rollback')
            monkeypatch.setattr(projection,'project_vote_activity',original)
            assert (await b.get(registry)).json()==catalog and (await b.get(base)).json()['version']==version
            async with session_factory()() as db:
                assert await db.scalar(select(func.count()).select_from(VoteBallot).where(VoteBallot.vote_round_id==UUID(vote)))==0
                assert await db.scalar(select(func.count()).select_from(VoteActivity).where(VoteActivity.room_id==rid))==1
                assert await db.scalar(select(func.count()).select_from(GameEvent).where(GameEvent.room_id==rid))==count
                assert await db.scalar(select(func.count()).select_from(RoomDelivery).where(RoomDelivery.room_id==rid))==delivery
    asyncio.run(run())


def test_deadline_rechecked_after_room_lock_and_system_close_has_no_fake_host(monkeypatch):
    import app.votes as votes
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,_,_,_=clients;old,v2,_=roots(base)
            vote=(await post(host,old,command(visibility='public',countdown_seconds=10)))['vote_round_id']
            async with session_factory()() as db:
                row=await db.get(VoteRound,UUID(vote));deadline=row.closes_at
            gate=asyncio.Event()
            original=votes.require_room_access
            async def entered(db,room_id,user_id):
                result=await original(db,room_id,user_id)
                if user_id==UUID(ids[1]):gate.set()
                return result
            monkeypatch.setattr(votes,'require_room_access',entered)
            async with session_factory()() as db:
                await db.scalar(select(Room).where(Room.id==rid).with_for_update())
                task=asyncio.create_task(a.post(v2+'/'+vote+'/ballots',json=command(choice='skip',expected_visibility='public'),headers={'Origin':ORIGIN}))
                await asyncio.wait_for(gate.wait(),2)
                monkeypatch.setattr(votes,'now_utc',lambda:deadline+timedelta(milliseconds=1))
                await db.commit()
            response=await task;assert response.status_code==409,response.text
            state=(await a.get(v2+'/'+vote)).json();assert state['status']=='closed' and not state['eligible']
            url,_=await channel(a,base);items=(await timeline(a,url,vote))['items']
            assert len(items)==2 and items[-1]['author']=={'id':None,'name':'Hệ thống','is_host':False}
            assert items[-1]['text']=='Hết giờ, vòng vote tự đóng.'
            assert (await a.get(base)).json()['phase_type']=='day'
    asyncio.run(run())


def test_public_life_pause_and_postgame_retry_are_separate_from_true_life():
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,b,_,_=clients;old,v2,_=roots(base)
            vote=(await post(host,old,command(visibility='public')))['vote_round_id']
            await post(host,base+f'/game/players/{ids[1]}/actions',command(action='kill'))
            assert (await a.get(v2+'/'+vote)).json()['eligible']  # hidden death stays hidden
            body=command(choice='skip',expected_visibility='public')
            await post(a,v2+'/'+vote+'/ballots',body)
            await post(host,base+'/game/pause',{'reason':'Chờ xử lý'})
            assert not (await a.get(v2+'/'+vote)).json()['eligible']
            assert (await a.post(v2+'/'+vote+'/ballots',json=command(choice='withdraw',expected_visibility='public'),headers={'Origin':ORIGIN})).status_code==409
            await post(host,base+'/game/resume')
            await post(host,base+f'/game/players/{ids[1]}/announce',command(publish_notice=False,expected_is_alive=False))
            assert (await a.post(v2+'/'+vote+'/ballots',json=command(choice='withdraw',expected_visibility='public'),headers={'Origin':ORIGIN})).status_code==403
            assert (await b.post(v2+'/'+vote+'/ballots',json=command(choice='target',target_user_id=ids[1],expected_visibility='public'),headers={'Origin':ORIGIN})).status_code==422
            await post(host,old+'/'+vote+'/close',command())
            await post(host,base+'/game/finish',{'result_label':'Xong','result_reason':'Kiểm tra retry'})
            assert (await post(a,v2+'/'+vote+'/ballots',body))['repeated']
            assert (await a.post(v2+'/'+vote+'/ballots',json=command(choice='withdraw',expected_visibility='public'),headers={'Origin':ORIGIN})).status_code==409
    asyncio.run(run())


def test_queued_ballot_rechecks_departure_after_room_lock(monkeypatch):
    import app.votes as votes
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,_,_,_=clients;old,v2,_=roots(base)
            vote=(await post(host,old,command(visibility='public')))['vote_round_id']
            gate=asyncio.Event();original=votes.require_room_access
            async def entered(db,room_id,user_id):
                allowed=await original(db,room_id,user_id)
                if user_id==UUID(ids[1]):gate.set()
                return allowed
            monkeypatch.setattr(votes,'require_room_access',entered)
            async with session_factory()() as db:
                await db.scalar(select(Room).where(Room.id==rid).with_for_update())
                task=asyncio.create_task(a.post(v2+'/'+vote+'/ballots',json=command(choice='skip',expected_visibility='public'),headers={'Origin':ORIGIN}))
                await asyncio.wait_for(gate.wait(),2)
                # Simulate the committed state after another controller closed the
                # round and removed this member while the ballot awaited its lock.
                row=await db.get(VoteRound,UUID(vote));row.status='closed';row.closed_at=votes.now_utc()
                member=await db.get(RoomMember,(rid,UUID(ids[1])));member.left_at=votes.now_utc()
                await db.commit()
            response=await task;assert response.status_code==403,response.text
            async with session_factory()() as db:
                assert await db.scalar(select(func.count()).select_from(VoteBallot).where(VoteBallot.vote_round_id==UUID(vote)))==0
                assert await db.scalar(select(func.count()).select_from(VoteActivity).where(VoteActivity.room_id==rid))==1
    asyncio.run(run())
