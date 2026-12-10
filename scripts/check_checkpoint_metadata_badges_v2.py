"""PG prototype: retain visible metadata with badge-only known content refreshes."""
import argparse,asyncio,copy,hashlib,json,os,statistics,subprocess,time
from pathlib import Path
from urllib.parse import urlsplit,urlunsplit
from uuid import uuid4
import httpx,psycopg
from psycopg import sql
from sqlalchemy import event,select
ROOT=Path(__file__).resolve().parents[1]


def classify(scopes,ids,knowledge=None,*,resync=False):
    if resync:return {'scope':'snapshot','urgent':True,'reset':True}
    permission=any(s in ('room','roles') for s in scopes)
    if not permission and 'channels' not in scopes:return None
    known={c['id']:c['kind'] for c in knowledge['channels']} if knowledge else {}
    eligible=(not permission and set(scopes)=={'channels','chat'} and bool(ids) and knowledge
        and knowledge['context']['policy'].get('slow_mode_seconds')==0
        and all(known.get(cid) in ('common','team') for cid in ids))
    return {'scope':'reads' if eligible else 'snapshot','urgent':permission or not ids,'reset':False}


def patched(before,reads):
    result=copy.deepcopy(before);unread=set(reads['unread_channel_ids'])
    for c in result['channels']:c['unread']=c['id'] in unread
    return result


def visible(snapshot):
    value=copy.deepcopy(snapshot)
    for c in value['channels']:c.pop('last_activity_id')
    return value


async def measure(journal):
    from load_checkpoint_g import seed
    from app.main import app
    from app.db.session import session_factory
    from app.db.models import RoleSnapshot,Room
    factory=session_factory();engine=factory.kw['bind'];rooms=await seed(2,8)
    count=0;record=False;rows=[];fallbacks=[]
    def before(*args):
        nonlocal count
        if record:count+=1
    event.listen(engine.sync_engine,'before_cursor_execute',before)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://localhost:8000',trust_env=False) as client:
            async def request(actor,method,path,body=None):
                response=await client.request(method,path,json=body,headers={'Origin':'http://localhost:5173','Cookie':'ma_soi_session='+actor.cookie})
                assert response.status_code in (200,201,204),(method,path,response.status_code,response.text[:180])
                return response
            async def snapshot(room,actor):return (await request(actor,'GET',room.v2+'/channels/snapshot')).json()
            async def compare(label,room,cid,mutate):
                nonlocal count,record
                actors=[room.host,room.players[0],room.players[1],room.players[-1]]
                old=[await snapshot(room,a) for a in actors];await mutate()
                for index,(actor,prior) in enumerate(zip(actors,old)):
                    scope=classify(['channels','chat'],[cid],prior)['scope']
                    truth=await snapshot(room,actor)
                    reads=(await request(actor,'GET',room.v2+'/channels/read-state')).json()
                    value=patched(prior,reads) if scope=='reads' else truth
                    assert visible(value)==visible(truth),(label,index,'visible metadata changed')
                    cpu={'snapshot':[],'candidate':[]};queries={'snapshot':[],'candidate':[]};sizes={'snapshot':[],'candidate':[]}
                    for repeat in range(6):
                        for mode in (('snapshot','candidate') if repeat%2==0 else ('candidate','snapshot')):
                            count=0;record=True;start=time.process_time()
                            try:
                                use_reads=mode=='candidate' and scope=='reads'
                                response=await request(actor,'GET',room.v2+('/channels/read-state' if use_reads else '/channels/snapshot'))
                                result=patched(prior,response.json()) if use_reads else response.json()
                                cpu[mode].append((time.process_time()-start)*1000)
                            finally:record=False
                            assert visible(result)==visible(truth)
                            queries[mode].append(count);sizes[mode].append(len(response.content))
                    row={'room_index':rooms.index(room),'action':label,'observer':index,'scope':scope,'visible_metadata_equal':True,
                        'comparison':'Every channel/context/capability/unread field, except unrendered last_activity_id (full API remains unchanged)',
                        'CPU_ms_samples':cpu,'CPU_ms_median':{m:statistics.median(v) for m,v in cpu.items()},'SQL_query_samples':queries,'response_bytes':sizes,
                        'new_performance_candidate':label!='readACK' and scope=='reads'}
                    rows.append(row)
                    with journal.open('a') as f:json.dump(row,f);f.write('\n')
                print(json.dumps({'action':label,'room':rooms.index(room),'observers':4,'visible_metadata_equal':True}),flush=True)
            for room in rooms:
                initial=await snapshot(room,room.host)
                common=next(c['id'] for c in initial['channels'] if c['kind']=='common')
                team=next(c['id'] for c in initial['channels'] if c['kind']=='team' and c['team_label']==room.players[0].team)
                sent={}
                async def send_common():
                    sent['common']=(await request(room.host,'POST',room.v2+f'/channels/{common}/messages',{'client_request_id':str(uuid4()),'text':'Metadata public source'})).json()['id']
                async def send_team():
                    sent['team']=(await request(room.players[0],'POST',room.v2+f'/channels/{team}/messages',{'client_request_id':str(uuid4()),'text':'Metadata team source'})).json()['id']
                async def react():await request(room.players[1],'PUT',room.v2+f'/channels/{common}/items/chat/{sent["common"]}/reactions',{'client_request_id':str(uuid4()),'emoji':'👍'})
                async def edit():await request(room.host,'POST',room.v2+f'/channels/{common}/items/chat/{sent["common"]}/revisions',{'client_request_id':str(uuid4()),'action':'edit','text':'Edited metadata source'})
                async def acknowledge():await request(room.players[0],'POST',room.v2+f'/channels/{common}/read',{'visible_item_id':'chat:'+sent['common']})
                async def delete():await request(room.host,'POST',room.v2+f'/channels/{team}/items/chat/{sent["team"]}/revisions',{'client_request_id':str(uuid4()),'action':'delete'})
                for label,cid,fn in [('common-created',common,send_common),('team-created',team,send_team),('reaction',common,react),('edit',common,edit),('readACK',common,acknowledge),('delete',team,delete)]:
                    if label=='reaction':
                        # Follow the production requirement: load and acknowledge
                        # the delivered source before attempting a reaction.
                        timeline=(await request(room.players[1],'GET',room.v2+f'/channels/{common}/timeline')).json()
                        assert any(item['id']=='chat:'+sent['common'] for item in timeline['items'])
                        await request(room.players[1],'POST',room.v2+f'/channels/{common}/read',{'visible_item_id':'chat:'+sent['common']})
                    await compare(label,room,cid,fn)
            room=rooms[0];target=room.players[0]
            async with factory() as db:
                role=await db.get(RoleSnapshot,room.id)
                role.definitions=[{**item,'host_contact':{**item['host_contact'],'can_initiate':False,'reply_allowed':True}} for item in role.definitions]
                await db.commit()
            prior=await snapshot(room,target);assert prior['context']['can_send_host'] is False
            dm=next(c['id'] for c in prior['channels'] if c['kind']=='moderator_dm')
            await request(room.host,'POST',room.v2+f'/channels/{dm}/messages',{'client_request_id':str(uuid4()),'text':'Enable reply-only host contact'})
            after=await snapshot(room,target);assert after['context']['can_send_host'] is True
            assert classify(['channels','chat'],[dm],prior)['scope']=='snapshot'
            fallbacks.append({'case':'reply-only-DM','scope':'snapshot','can_send_before':False,'can_send_after':True,'badge_only_would_be_wrong':True})
            room=rooms[1];target=room.players[2]
            async with factory() as db:
                r=await db.get(Room,room.id);r.chat_policy={**r.chat_policy,'slow_mode_seconds':2};await db.commit()
            prior=await snapshot(room,target);assert prior['context']['next_chat_at'] is None
            common=next(c['id'] for c in prior['channels'] if c['kind']=='common')
            await request(target,'POST',room.v2+f'/channels/{common}/messages',{'client_request_id':str(uuid4()),'text':'Start actual slowmode countdown'})
            after=await snapshot(room,target);assert after['context']['next_chat_at'] is not None
            assert classify(['channels','chat'],[common],prior)['scope']=='snapshot'
            fallbacks.append({'case':'slowmode2','scope':'snapshot','next_chat_before':None,'next_chat_after_nonnull':True,'badge_only_would_be_wrong':True})
        examples=[
            ('known-common',['channels','chat'],['common'],0,'reads',False),('known-team',['channels','chat'],['team'],0,'reads',False),
            ('DM',['channels','chat'],['dm'],0,'snapshot',False),('announcement',['channels','announcements'],['notice'],0,'snapshot',False),
            ('vote',['channels','vote'],['vote'],0,'snapshot',False),('unknown',['channels','chat'],['unknown'],0,'snapshot',False),
            ('mixedknown',['channels','chat'],['team','common'],0,'reads',False),('mixedunknown',['channels','chat'],['team','unknown'],0,'snapshot',False),
            ('roles',['channels','chat','roles'],['team'],0,'snapshot',False),('room',['channels','room'],['common'],0,'snapshot',False),
            ('mute',['channels'],[],0,'snapshot',False),('request',['channels','role_requests'],['dm'],0,'snapshot',False),
            ('slow2',['channels','chat'],['common'],2,'snapshot',False),('slow10',['channels','chat'],['team'],10,'snapshot',False),
            ('resync',[],[],0,'snapshot',True),('missingknowledge',['channels','chat'],['common'],None,'snapshot',False)]
        vectors=[]
        for label,scopes,ids,slow,expected,resync in examples:
            knowledge={'channels':[{'id':i,'kind':k} for i,k in [('common','common'),('team','team'),('dm','moderator_dm'),('notice','announcement'),('vote','vote')]],'context':{'policy':{'slow_mode_seconds':slow}}} if slow is not None else None
            result=classify(scopes,ids,knowledge,resync=resync);assert result['scope']==expected,label
            vectors.append({'case':label,'scopes':scopes,'channel_ids':ids,'knowledge':knowledge,'resync':resync,'expected':result})
        return {'result':'pass','cases':rows,'counterexamples':fallbacks,'classifier_vectors':vectors,
            'limits':['Prototype only, app/frontend/generator unchanged. Two rooms8players, existing rate limits apply; no workload shortening, extra retries or user state outside owned DB.',
                'Compare full API snapshot as truth against read-state patch, excluding only last_activity_id which frontend does not render or consume. That API field remains available and refreshes on6s full fallback.',
                'ACK rows verify existing badge patch behavior; they are excluded from new performance-benefit rows. Opposite-team unknown-channel vectors conservatively use full snapshot; real private delivery audience stays unchanged.',
                'All six alternating CPU/query/byte samples and slower cases retained. No socket/parallel/DOM/capacity claim. DM and slowmode prove mandatory full-snapshot exceptions.',
                'Production classifier, frontend UI/build/browser, canonical workload behavior and fresh matching proofs/qualification required after any adoption.']}
    finally:
        event.remove(engine.sync_engine,'before_cursor_execute',before);await engine.dispose()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    if args.report.exists():p.error('Choose a new report')
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('127.0.0.1','localhost') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':p.error('Owned55432base only')
    name='ma_soi_metadata_badges_'+uuid4().hex[:12];env={**os.environ,'DATABASE_URL':urlunsplit(parsed._replace(path='/'+name)),'APP_ENV':'local',
        'DB_POOL_SIZE':'1','DB_MAX_OVERFLOW':'0','APP_ORIGINS':'http://localhost:5173'};os.environ.update(env)
    with psycopg.connect(urlunsplit(parsed._replace(scheme='postgresql',path='/postgres')),autocommit=True) as db:
        db.execute(sql.SQL('CREATE DATABASE {} TEMPLATE template0 ENCODING \'UTF8\'').format(sql.Identifier(name)))
        try:
            subprocess.run([str(ROOT/'.venv/bin/alembic'),'-c','backend/alembic.ini','upgrade','head'],cwd=ROOT,env=env,check=True,capture_output=True)
            from check_checkpoint_sql3_plans import source_hash
            original=source_hash();result=asyncio.run(measure(args.report.with_suffix('.cases.jsonl')));assert source_hash()==original;result['backend_source_sha256']=original
        except Exception as error:result={'result':'fail','error_type':type(error).__name__,'message':str(error)[:300]}
        finally:db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    result['owned_database_dropped']=True;result['test_source_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with args.report.open('x') as f:json.dump(result,f,indent=2,default=str);f.write('\n')
    print(json.dumps({'result':result['result'],'cases':len(result.get('cases',[])),'error_type':result.get('error_type'),'message':result.get('message')}),flush=True)
    if result['result']!='pass':raise SystemExit(1)


if __name__=='__main__':main()
