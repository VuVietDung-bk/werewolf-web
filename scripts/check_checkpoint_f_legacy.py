"""Checkpoint F.7: real source records through schema 0027 -> 0034 and postgame exports."""
import asyncio
import csv
import json
import os
from pathlib import Path
import subprocess
from io import StringIO
from urllib.parse import urlsplit,urlunsplit
from uuid import UUID,uuid4

import psycopg
from psycopg import sql

ROOT=Path(__file__).resolve().parents[1]
ORIGIN='http://localhost:5173'


def main():
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('127.0.0.1','localhost') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':
        raise SystemExit('Use disposable ma_soi_ux2 at localhost:55432 only')
    name='ma_soi_checkpoint_f_'+uuid4().hex[:10]
    admin_url=urlunsplit(parsed._replace(scheme='postgresql',path='/postgres'))
    url=urlunsplit(parsed._replace(scheme='postgresql',path='/'+name))
    env={**os.environ,'DATABASE_URL':url.replace('postgresql://','postgresql+psycopg://',1),'APP_ENV':'local','APP_ORIGINS':ORIGIN}
    with psycopg.connect(admin_url,autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(name)))
        try:
            def migrate(target,direction='upgrade'):
                result=subprocess.run([str(ROOT/'.venv/bin/alembic'),'-c','backend/alembic.ini',direction,target],cwd=ROOT,env=env,capture_output=True,text=True)
                assert result.returncode==0,result.stderr[-2500:]
            migrate('head')
            os.environ.update({key:env[key] for key in ('DATABASE_URL','APP_ENV','APP_ORIGINS')})
            asyncio.run(exercise(url,migrate))
        finally:admin.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))


async def exercise(url,migrate):
    import httpx
    from sqlalchemy import select,update
    from app.main import app
    from app.db.models import ChatMessage,PrivateMessage,RoomMember
    from app.db.session import session_factory
    engine=session_factory().kw["bind"]
    checks=[]
    def passed(case):checks.append(case);print('Legacy F check passed: '+case,flush=True)
    async def post(client,path,**body):
        response=await client.post(path,json=body,headers={'Origin':ORIGIN})
        assert response.status_code in (200,201),(path,response.status_code,response.text[:300])
        return response.json()
    async def command(client,path,**body):return await post(client,path,client_request_id=str(uuid4()),**body)
    async def catalog(client,base):
        response=await client.get(base.replace('/api/rooms/','/api/v2/rooms/')+'/channels');assert response.status_code==200,response.text
        return response.json()['channels']
    async def timeline(client,base,ref):
        response=await client.get(base.replace('/api/rooms/','/api/v2/rooms/')+'/channels/'+ref['id']+'/timeline',params={'limit':50})
        assert response.status_code==200,response.text
        return response.json()['items']
    def fingerprint(room):
        with psycopg.connect(url) as db:
            return db.execute('SELECT id,sequence,actor_user_id,kind,visibility,payload,created_at,client_request_id FROM game_events WHERE room_id=%s ORDER BY sequence',(room,)).fetchall()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as host,\
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as a,\
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as b,\
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as c,\
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as outside:
        ids=[]
        for actor,name in zip((host,a,b,c,outside),('=GM Legacy F','An Legacy F','Bình Legacy F','Chi Legacy F','Ngoài Legacy F')):
            ids.append((await post(actor,'/api/auth/guest',display_name=name))['id'])
        room=await post(host,'/api/rooms',name='Ván cũ checkpoint F',seat_limit=3);rid=UUID(room['id']);base='/api/rooms/'+room['id']
        for actor in (a,b,c):await post(actor,'/api/rooms/join',code=room['code'],accept_postgame_transcript=True)
        await post(host,base+'/roles',name='Role cũ',description='Mô tả cũ',faction_label='Làng',seer_result='Làng',team_chat_label='Đội cũ',quantity=3,role_kind='active',request_phases=['day','night'],host_contact={'can_initiate':True,'initiate_phases':['day','night'],'reply_allowed':True})
        response=await host.patch(base+'/settings',json={'name':room['name'],'seat_limit':3,'registration_open':False},headers={'Origin':ORIGIN});assert response.status_code==200
        await post(host,base+'/roles/distribute-random');await post(host,base+'/game/start')
        private=base+'/game/players/'+ids[1]+'/private-messages'
        first=await command(host,private,text='Tin riêng gốc 👻\nDòng thứ hai, có "dấu nháy"')
        await command(host,base+'/game/content/'+first['event_id']+'/revisions',action='edit',text='Tin riêng đã sửa 🌙')
        deleted=await command(host,private,text='Tin riêng sẽ xóa')
        await command(host,base+'/game/content/'+deleted['event_id']+'/revisions',action='delete')
        chat=await command(host,base+'/chat/messages',channel='host',participant_user_id=ids[1],text='Chat hai chiều cũ')
        await command(a,base+'/chat/messages',channel='host',text='Phản hồi người chơi cũ')
        await command(host,base+'/chat/messages',channel='common',text='=SUM(1,2)\nChữ công khai có dấu và emoji 👨‍👩‍👧‍👦')
        request=await command(a,base+'/role-requests',text='Yêu cầu cũ không tự tác động')
        await command(host,base+'/role-requests/'+request['id']+'/review',status='accepted',reply_text='Phản hồi request kín cũ')
        vote=(await command(host,base+'/votes'))['vote_round_id']
        await command(a,base+'/votes/'+vote+'/ballots',choice='target',target_user_id=ids[2])
        await command(b,base+'/votes/'+vote+'/ballots',choice='skip')
        await command(host,base+'/votes/'+vote+'/close')
        await command(host,base+'/votes/'+vote+'/decision',decision_text='Kết quả cũ',reason='Lý do kín cũ')
        await command(host,base+'/votes/'+vote+'/publication',include_result=True,include_voter_names=False,include_reason=False)
        await command(host,base+'/game/players/'+ids[2]+'/actions',action='kill')
        await command(host,base+'/game/players/'+ids[2]+'/announce',public_cause='Nguyên nhân gốc cũ',reveal_role=True)
        notice=(await b.get(base+'/game/death-notices')).json()[0]
        await command(host,base+'/game/content/'+notice['id']+'/revisions',action='edit',text='Nguyên nhân đã sửa cũ')
        announcement=await command(host,base+'/game/events/announcements',text='Thông báo gốc cũ')
        await command(host,base+'/game/content/'+announcement['event_id']+'/revisions',action='edit',text='Thông báo sửa rồi xóa')
        await command(host,base+'/game/content/'+announcement['event_id']+'/revisions',action='delete')
        await command(host,base+'/game/advance',expected_phase_type='day',expected_round_number=0)
        await command(a,base+'/chat/messages',channel='team',text='Đội cũ vào ban đêm')
        async with session_factory()() as db:
            pm=await db.scalar(select(PrivateMessage).where(PrivateMessage.event_id==UUID(first['event_id'])))
            await db.execute(update(ChatMessage).where(ChatMessage.event_id==UUID(chat['event_id'])).values(id=pm.id))
            removed_pm=await db.scalar(select(PrivateMessage).where(PrivateMessage.event_id==UUID(deleted['event_id'])))
            deleted_source_id=str(removed_pm.id)
            await db.commit()
        original=fingerprint(rid)
        await engine.dispose()
        migrate('0027_vote_countdown','downgrade')
        with psycopg.connect(url) as db:
            assert db.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_name IN ('room_channels','room_deliveries','notice_messages','vote_activity')").fetchone()[0]==0
            assert db.execute("SELECT count(*) FROM information_schema.columns WHERE table_name='private_messages' AND column_name='sequence'").fetchone()[0]==0
            assert db.execute("SELECT count(*) FROM information_schema.columns WHERE table_name='vote_rounds' AND column_name='visibility'").fetchone()[0]==0
        assert fingerprint(rid)==original
        passed('fixture-contains-real-schema-0027-with-old-dm-chat-request-vote-notice-and-revisions')
        migrate('head')
        assert fingerprint(rid)==original
        passed('upgrade-to-0034-does-not-rewrite-original-event-id-order-payload-timestamp-or-request-id')
        refs=await catalog(a,base);dm=next(item for item in refs if item['kind']=='moderator_dm')
        items=await timeline(a,base,dm)
        assert {item['source']['kind'] for item in items}=={'chat','private_message','role_request'}
        assert any(item['text']=='Tin riêng đã sửa 🌙' for item in items)
        assert any(item['text']=='Chat hai chiều cũ' for item in items)
        assert any(item.get('request',{}).get('reply_text')=='Phản hồi request kín cũ' for item in items if item.get('request'))
        assert not any(item['source']['kind']=='private_message' and item['source']['id']==deleted_source_id for item in items)
        assert len({item['id'] for item in items})==len(items)
        collisions=[item for item in items if item['text'] in ('Tin riêng đã sửa 🌙','Chat hai chiều cũ')]
        assert len(collisions)==2 and collisions[0]['source']['id']==collisions[1]['source']['id']
        passed('three-source-unified-dm-retains-revisions-request-reply-and-equal-uuid-across-tables-without-duplicates')
        b_refs=await catalog(b,base);b_dm=next(item for item in b_refs if item['kind']=='moderator_dm')
        assert (await timeline(b,base,b_dm))==[]
        assert (await b.get(base.replace('/api/rooms/','/api/v2/rooms/')+'/channels/'+dm['id']+'/timeline')).status_code==404
        assert (await outside.get(base+'/transcript/export',params={'format':'json'})).status_code==403
        for format in ('json','csv'):assert (await a.get(base+'/transcript/export',params={'format':format})).status_code==409
        passed('private-history-remains-scoped-until-finish-and-export-is-not-an-early-disclosure-route')
        notes=await timeline(a,base,next(item for item in refs if item['kind']=='announcement'))
        assert any('Nguyên nhân đã sửa cũ' in item['text'] and 'Bình Legacy F' in item['text'] for item in notes)
        assert not any('Thông báo sửa rồi xóa' in item['text'] for item in notes)
        assert (await a.get(base.replace('/api/rooms/','/api/v2/rooms/')+'/votes/'+vote)).json()['visibility']=='secret'
        assert not any(item['unread'] for item in refs if item['kind']!='moderator_dm')
        # UX3 deliberately preserves unread request/review updates that were not
        # covered by the old checkpoint; only an observed receipt may ACK them.
        latest_request=next(item for item in items if item.get('request'))
        response=await a.post(base.replace('/api/rooms/','/api/v2/rooms/')+'/channels/'+dm['id']+'/read',json={'visible_item_id':latest_request['id'],'read_receipt':latest_request['read_receipt']},headers={'Origin':ORIGIN})
        assert response.status_code==204,response.text
        assert not next(item for item in await catalog(a,base) if item['kind']=='moderator_dm')['unread']
        passed('legacy-structured-notices-keep-public-name-role-and-edited-cause-deleted-post-hidden-vote-default-secret')
        await command(host,base+'/game/finish',result_label='Ván cũ đã kiểm tra',result_reason='Checkpoint F.7')
        final=(await timeline(a,base,dm))
        removed=next(item for item in final if item['source']['kind']=='private_message' and item['deleted'])
        assert removed['history'][0]['text']=='Tin riêng sẽ xóa'
        assert [entry['action'] for entry in removed['history']]==['send','delete']
        edited=next(item for item in final if item['text']=='Tin riêng đã sửa 🌙')
        assert edited['history'][0]['text'].startswith('Tin riêng gốc 👻') and edited['history'][1]['text']=='Tin riêng đã sửa 🌙'
        passed('postgame-unified-timeline-reveals-deleted-original-and-all-edited-private-versions')
        docs=[]
        for actor in (host,a,b,c):
            response=await actor.get(base+'/transcript/export',params={'format':'json'});assert response.status_code==200,response.text
            doc=response.json();docs.append(doc)
            csv_response=await actor.get(base+'/transcript/export',params={'format':'csv'});assert csv_response.status_code==200
            rows=list(csv.DictReader(StringIO(csv_response.text)))
            assert [row['id'] for row in rows]==[event['id'] for event in doc['events']]
            assert all(row['actor_name']!="=GM Legacy F" for row in rows)
            assert any(row['actor_name']=="'=GM Legacy F" for row in rows)
            assert any('Nguyên nhân gốc cũ' in row['payload'] for row in rows)
            assert any('Nguyên nhân đã sửa cũ' in row['payload'] for row in rows)
            assert any('Phản hồi request kín cũ' in row['payload'] for row in rows)
            assert all(event['created_at'].endswith(('Z','+00:00')) for event in doc['events'])
            assert response.headers['cache-control']=='private, no-store'
        assert all(doc==docs[0] for doc in docs)
        assert [str(row[0]) for row in original]==[event['id'] for event in docs[0]['events'][:len(original)]]
        passed('host-and-consenting-players-export-identical-complete-json-csv-with-utc-and-spreadsheet-safe-cells')
        b_refs=await catalog(b,base);expanded_dm=next(item for item in b_refs if item['kind']=='moderator_dm' and item['participant_user_id']==ids[1])
        assert len(await timeline(b,base,expanded_dm))==len(final)
        async with session_factory()() as db:
            await db.execute(update(RoomMember).where(RoomMember.room_id==rid,RoomMember.user_id==UUID(ids[3])).values(consent_version='obsolete'))
            await db.commit()
        for format in ('json','csv'):assert (await c.get(base+'/transcript/export',params={'format':format})).status_code==403
        passed('postgame-consent-opens-other-dm-history-but-obsolete-consent-and-outsider-remain-blocked')
        result={'scope':'Checkpoint F.7: isolated PostgreSQL14, schema 0027 through 0034, ASGI HTTP API',
            'checks':[{'case':case,'result':'pass'} for case in checks],'source_events_preserved':len(original),
            'postgame_events':len(docs[0]['events']),'database':'temporary database deleted afterwards'}
        out=ROOT/'docs/checkpoint-f';out.mkdir(parents=True,exist_ok=True)
        (out/'legacy-results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    await engine.dispose()
    print(f'Legacy checkpoint F: {len(checks)} checks passed',flush=True)


if __name__=='__main__':main()
