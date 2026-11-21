"""Cross-feature checkpoint F: close races and secret changes across sync/export boundaries."""
import asyncio
import csv
from io import StringIO
from uuid import UUID

import pytest
from sqlalchemy import select

from app.db.models import GameEvent, VoteActivity
from app.db.session import session_factory
from test_chat_timeline import match, command, post, ORIGIN
from test_vote_channel import roots, channel, timeline


@pytest.mark.parametrize('mode',['public','secret'])
def test_checkpoint_f_ballot_retry_and_close_race(mode):
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,b,_,_=clients;old,v2,_=roots(base)
            vote=(await post(host,old,command(visibility=mode)))['vote_round_id']
            body=command(choice='skip',expected_visibility=mode)
            repeats=await asyncio.gather(*[a.post(v2+'/'+vote+'/ballots',json=body,headers={'Origin':ORIGIN}) for _ in range(3)])
            assert all(response.status_code==200 for response in repeats)
            assert sorted(response.json()['repeated'] for response in repeats)==[False,True,True]
            race=await asyncio.gather(
                b.post(v2+'/'+vote+'/ballots',json=command(choice='target',target_user_id=ids[1],expected_visibility=mode),headers={'Origin':ORIGIN}),
                host.post(old+'/'+vote+'/close',json=command(),headers={'Origin':ORIGIN}))
            assert race[0].status_code in (200,409) and race[1].status_code==200
            accepted=1+(race[0].status_code==200)
            async with session_factory()() as db:
                events=(await db.scalars(select(GameEvent).where(GameEvent.room_id==rid).order_by(GameEvent.sequence))).all()
                writes=[event for event in events if event.kind=='vote.ballot_submitted']
                public=[event for event in events if event.kind=='vote.ballot_published']
                assert len(writes)==accepted and len(public)==(accepted if mode=='public' else 0)
                assert len({event.client_request_id for event in writes})==accepted
                projection=(await db.scalars(select(VoteActivity).where(VoteActivity.room_id==rid))).all()
                assert len(projection)==2+len(public)
                assert all(event.sequence<next(item.sequence for item in events if item.kind=='vote.closed') for event in writes)
            url,_=await channel(a,base)
            page=await timeline(a,url,vote)
            assert len(page['items'])==2+(accepted if mode=='public' else 0)
            assert page['items'][-1]['text']=='Vòng vote đã đóng.'
            room=(await a.get(base)).json();assert room['phase_type']=='day' and all(member['public_is_alive'] for member in room['members'])
            assert (await post(a,v2+'/'+vote+'/ballots',body))['repeated']
    asyncio.run(run())


def test_checkpoint_f_secret_mutations_do_not_touch_observer_sync_and_exports_are_postgame():
    async def run():
        async with match() as (clients,ids,base,rid):
            host,a,b,_,outside=clients;old,v2,registry=roots(base)
            vote=(await post(host,old,command()))['vote_round_id']
            url,_=await channel(a,base)
            initial=await timeline(a,url,vote)
            assert (await a.post(url+'/read',json={'visible_item_id':initial['items'][-1]['id']},headers={'Origin':ORIGIN})).status_code==204
            sync_url=base.replace('/api/rooms/','/api/v2/rooms/')+'/sync'
            sync=(await a.get(sync_url)).json()
            catalog=(await a.get(registry)).json();version=(await a.get(base)).json()['version']
            for payload in [dict(choice='target',target_user_id=ids[1]),dict(choice='target',target_user_id=ids[3]),dict(choice='skip'),dict(choice='withdraw')]:
                body=command(expected_visibility='secret',**payload)
                first=await post(b,v2+'/'+vote+'/ballots',body)
                assert (await post(b,v2+'/'+vote+'/ballots',body))['event_id']==first['event_id']
                assert (await a.post(v2+'/'+vote+'/ballots',json=body,headers={'Origin':ORIGIN})).status_code==409
                assert (await a.get(sync_url,params={'cursor':sync['next_cursor']})).json()==sync
                assert (await a.get(registry)).json()==catalog and (await a.get(base)).json()['version']==version
                assert (await a.get(url+'/changes',params={'round_id':vote,'cursor':initial['next_changes']})).json()=={'changes':[],'next_changes':initial['next_changes'],'has_more':False}
            for path in ('/transcript','/transcript/export?format=json','/transcript/export?format=csv'):
                assert (await a.get(base+path)).status_code==409
                assert (await outside.get(base+path)).status_code==403
            await post(host,old+'/'+vote+'/close',command())
            await post(host,old+'/'+vote+'/decision',command(decision_text='Không loại ai',reason='F_SECRET_REASON'))
            await post(host,base+'/game/finish',{'result_label':'Checkpoint F','result_reason':'Kiểm tra quyền xuất'})
            documents=[]
            for actor in (host,a,b):
                response=await actor.get(base+'/transcript/export',params={'format':'json'})
                assert response.status_code==200 and response.headers['cache-control']=='private, no-store'
                documents.append(response.json())
                csv_response=await actor.get(base+'/transcript/export',params={'format':'csv'})
                rows=list(csv.DictReader(StringIO(csv_response.text)))
                assert [row['id'] for row in rows]==[event['id'] for event in documents[-1]['events']]
                assert any('F_SECRET_REASON' in row['payload'] for row in rows)
                assert any(event['kind']=='vote.ballot_submitted' and event['payload']['current']['choice']=='withdrawn' for event in documents[-1]['events'])
            assert documents[0]==documents[1]==documents[2]
            assert (await a.get(old+'/'+vote+'/review')).status_code==403
            assert (await outside.get(base+'/transcript/export',params={'format':'json'})).status_code==403
    asyncio.run(run())
