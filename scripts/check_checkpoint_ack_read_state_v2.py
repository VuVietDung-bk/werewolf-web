"""Compare default204 plus GET badges against optional atomic fresh ACK badge reply over complete HTTP and durable read state."""
import argparse
import asyncio
from datetime import datetime, timezone, timedelta
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time
from urllib.parse import urlsplit,urlunsplit
from uuid import UUID,uuid4

import httpx
import psycopg
from psycopg import sql
from fastapi import FastAPI
from sqlalchemy import delete,event,func,insert,select,update

ROOT=Path(__file__).resolve().parents[1]


async def measure(journal):
    from check_checkpoint_sql3_plans import create_fixture
    from app import auth,chat_reads,channels as channels_module
    from app.db.events import append_event
    from app.db.models import (ChannelRead,ChatMessage,ContentRevision,GameEvent,NoticeMessage,PrivateMessage,
        RoleRequest,RoleSnapshot,Room,RoomChannel,RoomDelivery,RoomMember,Session,VoteActivity,VoteRound)
    from app.db.session import session_factory
    from app.http_guard import RequestGuardMiddleware
    path=ROOT/'docs/checkpoint-g/sql-7-ack-read-state-candidate-20261201.py'
    spec=importlib.util.spec_from_file_location('read_ack_candidate',path);candidate=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=candidate;spec.loader.exec_module(candidate)
    state=await create_fixture(players=8);factory=session_factory();engine=factory.kw['bind']
    rooms=[];actors=[];tokens={};special_tokens={};refs=[];targets=[];requests=[]
    async with factory() as db:
        for data in state['rooms']:
            rid=UUID(data['id']);rooms.append(rid)
            people=(await db.scalars(select(RoomMember.user_id).where(RoomMember.room_id==rid).order_by(RoomMember.seat_number))).all()
            who=[UUID(data['host']),people[0],people[-1]];actors.append(who)
            for uid in who:
                session,token=auth.new_session(uid);db.add(session);tokens[uid]=token
                for mode in ('expired','revoked'):
                    extra_session,extra_token=auth.new_session(uid)
                    if mode=='expired':extra_session.expires_at=auth.now_utc()-timedelta(days=1)
                    else:extra_session.revoked_at=auth.now_utc()
                    db.add(extra_session);special_tokens[uid,mode]=extra_token
            definitions=(await db.get(RoleSnapshot,rid)).definitions
            source=await append_event(db,rid,people[0],'role.request_submitted','host',{'request':{'user_id':str(people[0])},'phase_type':'day','round_number':0})
            collision=await db.scalar(select(ChatMessage.id).where(ChatMessage.room_id==rid).limit(1))
            request=RoleRequest(id=collision,room_id=rid,user_id=people[0],event_id=source.id,
                sequence=source.sequence,updated_sequence=source.sequence,role_id=UUID(definitions[0]['id']),
                role_name='ACK fixture',phase_type='day',round_number=0,text='Request source',created_at=source.created_at)
            db.add(request);await db.flush()
            review=await append_event(db,rid,who[0],'role.request_reviewed','host',
                {'request':{'user_id':str(people[0]),'request_id':str(request.id)}})
            request.status='accepted';request.reply_text='Reviewed';request.updated_sequence=review.sequence
            round=VoteRound(room_id=rid,day_number=0,visibility='public',status='closed');db.add(round);await db.flush()
            vote=await append_event(db,rid,who[0],'vote.opened','room',
                {'phase_type':'day','round_number':0,'day_number':0,'vote_round_id':str(round.id),'visibility':'public'})
            # append_event already created the real public vote projection.
            activity=await db.get(VoteActivity,vote.id)
            await db.commit()
            channels=(await db.scalars(select(RoomChannel).where(RoomChannel.room_id==rid))).all()
            refs.append({(c.kind,c.channel_key):c.id for c in channels})
            receipts={}
            for uid in who:
                for label,eid in [('creation',source.id),('review',review.id)]:
                    receipts[uid,label]=await db.scalar(select(RoomDelivery.id).where(RoomDelivery.room_id==rid,
                        RoomDelivery.user_id==uid,RoomDelivery.source_event_id==eid))
            requests.append({'id':request.id,'event_id':source.id,'receipts':receipts})
            entries=[]
            for label,channel,selector in [('common','common',ChatMessage.channel=='common'),
                ('team','team',ChatMessage.channel=='team'),('host','moderator_dm',ChatMessage.channel=='host')]:
                rows=(await db.scalars(select(ChatMessage).where(ChatMessage.room_id==rid,selector).order_by(ChatMessage.sequence))).all()
                for mode,row in [('first',rows[0]),('last',rows[-1])]:
                    key=row.team_label if channel=='team' else str(row.participant_user_id) if channel=='moderator_dm' else ''
                    entries.append({'name':label+':'+mode,'kind':'chat','id':row.id,'cid':refs[-1][channel,key]})
            for kind,model,channel in [('private_message',PrivateMessage,'moderator_dm'),('announcement',NoticeMessage,'announcement')]:
                rows=(await db.scalars(select(model).where(model.room_id==rid).order_by(model.sequence))).all()
                for mode,row in [('first',rows[0]),('last',rows[-1])]:
                    key=str(row.user_id) if channel=='moderator_dm' else ''
                    entries.append({'name':kind+':'+mode,'kind':kind,'id':row.id,'cid':refs[-1][channel,key]})
            entries.extend([{'name':'request','kind':'role_request','id':request.id,'cid':refs[-1]['moderator_dm',str(people[0])]},
                            {'name':'vote','kind':'vote_activity','id':activity.id,'cid':refs[-1]['vote','']}])
            targets.append(entries)
        await db.execute(__import__('sqlalchemy').text('ANALYZE'));await db.commit()

    class Quiet:
        def record(self,*args):pass
        def error(self,*args):pass
        def warning(self,*args):pass
        def debug(self,*args):pass
    apps={}
    for name,fn in [('baseline',chat_reads.acknowledge_read),('candidate',candidate.candidate_handler())]:
        app=FastAPI();app.add_middleware(RequestGuardMiddleware,origin_check=auth.origin_allowed,metrics=Quiet(),logger=Quiet())
        app.add_api_route('/api/v2/rooms/{room_id}/channels/{channel_id}/read',fn,methods=['POST'],status_code=204)
        app.add_api_route('/api/v2/rooms/{room_id}/channels/read-state',channels_module.channel_read_state,methods=['GET'],response_model=channels_module.ChannelReadState)
        apps[name]=app
    clients={name:httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') for name,app in apps.items()}
    stamp=datetime(2020,1,1,tzinfo=timezone.utc);active=False;queries=[];rows=[];plans=[];races=[]
    def capture(_c,_cu,statement,params,_ctx,_many):
        if active:queries.append((statement,params))
    event.listen(engine.sync_engine,'before_cursor_execute',capture)

    async def reset(case):
        async with factory() as db:
            await db.execute(delete(ChannelRead).where(ChannelRead.room_id.in_(rooms)))
            ri=case['ri'];cid=case['cid'];uid=case['uid']
            if case.get('ahead'):
                position=await db.scalar(select(func.max(RoomDelivery.position)).where(RoomDelivery.room_id==rooms[ri],
                    RoomDelivery.user_id==uid,RoomDelivery.channel_ids.contains([str(cid)])))
                if position is not None:
                    db.add(ChannelRead(room_id=rooms[ri],user_id=uid,channel_id=cid,position=position,updated_at=stamp))
            # An unrelated actor/room marker must never be touched by either path.
            db.add(ChannelRead(room_id=rooms[1-ri],user_id=actors[1-ri][0],channel_id=refs[1-ri]['common',''],position=1,updated_at=stamp))
            await db.commit()

    async def checkpoint_state():
        async with factory() as db:
            values=(await db.execute(select(ChannelRead.room_id,ChannelRead.user_id,ChannelRead.channel_id,
                ChannelRead.position,ChannelRead.updated_at).where(ChannelRead.room_id.in_(rooms)))).all()
            return sorted((str(rid),str(uid),str(cid),position,updated!=stamp) for rid,uid,cid,position,updated in values)

    async def execute(mode,case,*,do_reset=True):
        nonlocal active
        if do_reset:await reset(case)
        ri=case['ri'];body=case.get('body');cid=case['cid'];rid=case.get('path_room',str(rooms[ri]))
        headers={'Origin':case.get('origin','http://localhost:5173')}
        content_type=case.get('content_type','application/json')
        if content_type is not None:headers['Content-Type']=content_type
        token=case.get('token',tokens[case['uid']])
        if token is not None:headers['Cookie']=auth.COOKIE_NAME+'='+token
        payload=case.get('raw',json.dumps(body).encode())
        queries.clear();active=True;began=time.process_time()
        try:
            fused=case.get('fused',False)
            params={'include_read_state':'true'} if fused and mode=='candidate' else None
            response=await clients[mode].post(f'/api/v2/rooms/{rid}/channels/{case.get("path_channel",str(cid))}/read',content=payload,headers=headers,params=params)
            reply=response;requests=1
            if fused and response.status_code==204:
                reply=await clients[mode].get(f'/api/v2/rooms/{rid}/channels/read-state',headers=headers)
                requests+=1
            status=204 if fused and response.status_code in (200,204) and reply.status_code==200 else reply.status_code
        finally:
            elapsed=(time.process_time()-began)*1000;active=False
        output={'status':status,'body':reply.content.hex(),'headers':sorted(reply.headers.items()),
                'checkpoints':await checkpoint_state(),'wire':{'ACK_status':response.status_code,'final_status':reply.status_code,'HTTP_requests':requests,
                'ACK_body_SHA256':hashlib.sha256(response.content).hexdigest()}}
        return output,elapsed,list(queries)

    def semantic(output):return {k:v for k,v in output.items() if k!='wire'}

    async def compare(label,case,*,explain=False,_expanded=False):
        if not _expanded:
            baseline=await compare(label,{**case,'fused':False},explain=explain,_expanded=True)
            await compare('fused:'+label,{**case,'fused':True},explain=explain,_expanded=True)
            return baseline
        a,_,aq=await execute('baseline',case);b,_,bq=await execute('candidate',case)
        assert semantic(a)==semantic(b),(label,'response/protocol/checkpoint mismatch',a,b)
        saved=len(aq)-len(bq);assert saved>=0,(label,len(aq),len(bq))
        optimized=case.get('content_type','application/json') in ('application/json','application/vnd.fixture+json')
        if not case.get('fused'):
            assert saved==0,(label,'Default statement count changed',len(aq),len(bq))
            assert a['wire']==b['wire'],(label,'Default HTTP changed')
        else:
            assert saved in (0,1),(label,'Unexpected protocol query difference',len(aq),len(bq))
            if b['wire']['ACK_status']==200:
                assert a['wire']['ACK_status']==204 and a['wire']['HTTP_requests']==2 and b['wire']['HTTP_requests']==1
                assert saved==1,(label,'Expected one saved query',len(aq),len(bq))
        times={'baseline':[],'candidate':[]};counts={'baseline':[],'candidate':[]}
        for repeat in range(6):
            for mode in (('baseline','candidate') if repeat%2==0 else ('candidate','baseline')):
                value,cpu,qs=await execute(mode,case)
                assert semantic(value)==semantic(a) and len(qs)==len(aq if mode=='baseline' else bq),label
                times[mode].append(cpu);counts[mode].append(len(qs))
        row={'case':label,'status':a['status'],'default_fullHTTP_parity':not case.get('fused'),'fused_protocol_and_checkpoint_parity':bool(case.get('fused')),'wire_graph':{'baseline':a['wire'],'candidate':b['wire']},'queries_saved':saved,
            'CPU_ms_samples':times,'CPU_ms_median':{k:statistics.median(v) for k,v in times.items()},
            'SQL_counts':counts,'captured_last_SQL_bytes':{'baseline':len(aq[-1][0].encode()) if aq else None,'candidate':len(bq[-1][0].encode()) if bq else None},'output_sha256':hashlib.sha256(json.dumps(a,sort_keys=True).encode()).hexdigest()}
        rows.append(row)
        with journal.open('a') as f:json.dump(row,f);f.write('\n')
        if explain:
            work={}
            async with factory() as db:
                conn=await db.connection()
                for mode,qs in [('baseline',aq),('candidate',bq)]:
                    work[mode]=[]
                    for statement,params in qs:
                        if not statement.lstrip().upper().startswith(('SELECT','WITH')):continue
                        raw=(await conn.exec_driver_sql('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) '+statement,params)).scalar_one()[0]
                        def walk(n):return [n,*[v for child in n.get('Plans',[]) for v in walk(child)]]
                        source_nodes=[n for n in walk(raw['Plan']) if n.get('Relation Name') in ('chat_messages','private_messages','role_requests','notice_messages','vote_activity')]
                        work[mode].append({'execution_ms':raw['Execution Time'],'planning_ms':raw['Planning Time'],
                            'shared_hit_blocks':raw['Plan'].get('Shared Hit Blocks',0),'shared_read_blocks':raw['Plan'].get('Shared Read Blocks',0),
                            'source_nodes':[{'relation':n['Relation Name'],'loops':n['Actual Loops'],'rows':n['Actual Rows']} for n in source_nodes]})
            assert sum(v['shared_hit_blocks']+v['shared_read_blocks'] for v in work['candidate']) <= 2*sum(
                v['shared_hit_blocks']+v['shared_read_blocks'] for v in work['baseline'])+100,(label,'rescan')
            if case.get('denied_source'):
                assert all(n['loops']==0 for p in work['candidate'] for n in p['source_nodes']),(label,'deniedSourceLoop',work['candidate'])
            plans.append({'case':label,'work':work})
        print(json.dumps({'case':label,'status':a['status'],'queries_saved':saved,'CPU_ms':row['CPU_ms_median']}),flush=True)
        return a

    def case_for(ri,uid,target,**extra):
        body={'visible_item_id':target['kind']+':'+str(target['id'])}
        if target['kind']=='role_request':body['read_receipt']=str(requests[ri]['receipts'].get((uid,'review')) or uuid4())
        return {'ri':ri,'uid':uid,'cid':target['cid'],'body':body,**extra}

    try:
        for ri in (0,1):
            for role,uid in zip(('host','player','otherteam'),actors[ri]):
                for target in targets[ri]:
                    await compare(f'{ri}:{role}:{target["name"]}',case_for(ri,uid,target),
                        explain=ri==0 and role=='player' and target['name'] in ('common:first','private_message:first','request','vote'))
            common=targets[ri][0];uid=actors[ri][1]
            await compare(f'{ri}:monotonic-prefix',case_for(ri,uid,common,ahead=True))
            await compare(f'{ri}:missing-source',case_for(ri,uid,{**common,'id':uuid4()}))
            await compare(f'{ri}:foreign-source',case_for(ri,uid,{**common,'id':targets[1-ri][0]['id']}))
            await compare(f'{ri}:outsider',case_for(ri,actors[1-ri][1],common,denied_source=True),explain=ri==0)
            await compare(f'{ri}:wrong-channel',case_for(ri,uid,{**common,'cid':refs[ri]['vote','']}))
            await compare(f'{ri}:missing-channel',case_for(ri,uid,{**common,'cid':uuid4()}))
            for suffix,options in [('anonymous',{'token':None}),('unknown-cookie',{'token':'invalid-cookie'}),
                ('expired-cookie',{'token':special_tokens[uid,'expired']}),('revoked-cookie',{'token':special_tokens[uid,'revoked']}),
                ('malformed-room',{'path_room':'not-uuid'}),('malformed-channel',{'path_channel':'not-uuid'}),
                ('foreign-room',{'path_room':str(uuid4())}),('vendor-json',{'content_type':'application/vnd.fixture+json'}),
                ('text-body',{'content_type':'text/plain'}),('missing-contenttype',{'content_type':None}),
                ('malformed-json',{'raw':b'{broken'}),('denied-origin',{'origin':'https://attacker.invalid'})]:
                await compare(f'{ri}:{suffix}',case_for(ri,uid,common,**options))
            for suffix,body in [('missing',{}),('bad-id',{'visible_item_id':'chat:no-uuid'}),
                ('unknown-kind',{'visible_item_id':'unknown:'+str(uuid4())}),('null',None),('array',[]),
                ('extra',{'visible_item_id':'chat:'+str(common['id']),'extra':True}),
                ('wide-invalid',{'visible_item_id':'chat:'+str(common['id']),**{f'extra{i}':i for i in range(100)}}),
                ('invalid-receipt',{'visible_item_id':'chat:'+str(common['id']),'read_receipt':'not-uuid'}),
                ('receipt-on-chat',{'visible_item_id':'chat:'+str(common['id']),'read_receipt':str(uuid4())})]:
                await compare(f'{ri}:body:{suffix}',{**case_for(ri,uid,common),'body':body})
                if suffix in ('extra','bad-id'):await compare(f'{ri}:anonymous-body:{suffix}',{**case_for(ri,uid,common),'body':body,'token':None})
            request=next(t for t in targets[ri] if t['kind']=='role_request')
            for suffix,receipt in [('creation',requests[ri]['receipts'][uid,'creation']),('missing',None),('wrong',uuid4()),
                ('otheractor',requests[ri]['receipts'][actors[ri][0],'review'])]:
                body={'visible_item_id':'role_request:'+str(request['id'])}
                if receipt is not None:body['read_receipt']=str(receipt)
                await compare(f'{ri}:request-receipt:{suffix}',{**case_for(ri,uid,request),'body':body})
            async with factory() as db:
                await db.execute(update(RoomMember).where(RoomMember.room_id==rooms[ri],RoomMember.user_id==uid).values(left_at=auth.now_utc()))
                await db.commit()
            await compare(f'{ri}:left',case_for(ri,uid,common,denied_source=True),explain=ri==0)
            async with factory() as db:
                await db.execute(update(Room).where(Room.id==rooms[ri]).values(status='finished'));await db.commit()
            for target in targets[ri]:await compare(f'{ri}:finished-left:{target["name"]}',case_for(ri,uid,target))
            async with factory() as db:
                await db.execute(update(RoomMember).where(RoomMember.room_id==rooms[ri],RoomMember.user_id==uid).values(consent_version='revoked'));await db.commit()
            await compare(f'{ri}:finished-revoked',case_for(ri,uid,common,denied_source=True),explain=ri==0)
            async with factory() as db:
                await db.execute(update(RoomMember).where(RoomMember.room_id==rooms[ri],RoomMember.user_id==uid).values(left_at=None,consent_version=auth.POSTGAME_POLICY_VERSION))
                await db.execute(update(Room).where(Room.id==rooms[ri]).values(status='playing'));await db.commit()
        # Reuse warm templates after new commits; no delivery must remain NULL.
        async with factory() as db:
            source=await append_event(db,rooms[0],actors[0][0],'chat.sent','room',
                {'channel':'common','phase_type':'day','round_number':0})
            fresh=ChatMessage(room_id=rooms[0],event_id=source.id,sequence=source.sequence,
                updated_sequence=source.sequence,channel='common',recipient_ids=[],sender_user_id=actors[0][0],
                text='Fresh committed ACK source',created_at=source.created_at)
            db.add(fresh);await db.commit();fresh_id=fresh.id;fresh_event=source.id
        target={'name':'fresh-commit','kind':'chat','id':fresh_id,'cid':refs[0]['common','']}
        await compare('fresh-committed-source',case_for(0,actors[0][1],target),explain=True)
        async with factory() as db:
            await db.execute(delete(RoomDelivery).where(RoomDelivery.room_id==rooms[0],
                RoomDelivery.user_id==actors[0][2],RoomDelivery.source_event_id==fresh_event))
            await db.commit()
        empty=await compare('fresh-source-without-actor-delivery',case_for(0,actors[0][2],target))
        assert len(empty['checkpoints'])==1
        async with factory() as db:
            revision=await append_event(db,rooms[0],actors[0][0],'content.revision_decided','host',
                {'request':{'source_event_id':str(fresh_event),'action':'delete'}})
            await db.execute(update(ChatMessage).where(ChatMessage.id==fresh_id).values(updated_sequence=revision.sequence))
            db.add(ContentRevision(room_id=rooms[0],source_event_id=fresh_event,deleted_at=auth.now_utc()))
            await db.commit()
        removed=await compare('fresh-committed-tombstone',case_for(0,actors[0][1],target))
        assert removed['status']==409
        for kind,query in candidate._QUERIES.items():
            compiled=query.compile()
            for name in ('joined_access_room','joined_access_channel','auth_token_hash','auth_checked_at','ack_scope_source'):
                assert compiled.params[name] is None,(kind,name)
        assert set(candidate._QUERIES)=={'chat','private_message','role_request','announcement','vote_activity'}
        from sqlalchemy.dialects.postgresql.psycopg import dialect
        SQL_shapes={kind:{'bytes':len(str(query.compile(dialect=dialect())).encode()),'parameters':len(query.compile(dialect=dialect()).params)} for kind,query in candidate._QUERIES.items()}
        assert all(shape['bytes']<=4096 and shape['parameters']<=50 for shape in SQL_shapes.values())
        # Confirm the required temporal boundary after a real blocked upsert.
        for mode,feature in ((m,f) for m in ('baseline','candidate') for f in (False,True)):
            for revoke in ('left','consent','logout','expiry'):
                case={**case_for(0,actors[0][1],targets[0][0]),'fused':feature};await reset(case)
                async with factory() as db:
                    db.add(ChannelRead(room_id=rooms[0],user_id=case['uid'],channel_id=case['cid'],position=0,updated_at=stamp));await db.commit()
                waiting=asyncio.Event()
                def insertion(_c,_cu,statement,_p,_ctx,_many):
                    if statement.lstrip().upper().startswith('INSERT INTO CHANNEL_READS'):waiting.set()
                event.listen(engine.sync_engine,'before_cursor_execute',insertion)
                task=None
                try:
                    async with factory() as locker:
                        await locker.execute(select(ChannelRead).where(ChannelRead.room_id==rooms[0],ChannelRead.user_id==case['uid'],ChannelRead.channel_id==case['cid']).with_for_update())
                        task=asyncio.create_task(execute(mode,case,do_reset=False))
                        await asyncio.wait_for(waiting.wait(),2)
                        async with factory() as observer:
                            from sqlalchemy import text
                            for _ in range(200):
                                await observer.execute(text('SELECT pg_stat_clear_snapshot()'))
                                blocked=await observer.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock' AND query ILIKE 'INSERT INTO channel_reads%';"))
                                if blocked:break
                                await asyncio.sleep(.005)
                            assert blocked,'No actual blockedACK observed'
                            if revoke in ('left','consent'):
                                await observer.execute(update(RoomMember).where(RoomMember.room_id==rooms[0],RoomMember.user_id==case['uid']).values(**({'left_at':auth.now_utc()} if revoke=='left' else {'consent_version':'revoked'})))
                            else:
                                await observer.execute(update(Session).where(Session.token_hash==auth.token_hash(tokens[case['uid']])).values(**({'revoked_at':auth.now_utc()} if revoke=='logout' else {'expires_at':auth.now_utc()-timedelta(days=1)})))
                            await observer.commit()
                        await locker.commit()
                    result,_,_=await asyncio.wait_for(task,3)
                    expected=403 if revoke in ('left','consent') else 401 if feature else 204
                    assert result['status']==expected,(mode,feature,revoke,result)
                    async with factory() as db:
                        position=await db.scalar(select(ChannelRead.position).where(ChannelRead.room_id==rooms[0],ChannelRead.user_id==case['uid'],ChannelRead.channel_id==case['cid']))
                        rollback=revoke in ('left','consent') or feature and mode=='candidate'
                        assert (position==0) if rollback else (position>0),(mode,feature,revoke,position)
                    races.append({'mode':mode,'fused':feature,'revocation':revoke,'real_DB_lock_wait_observed':True,'status':result['status'],'wire':result['wire'],'checkpoint_position':position,'expected_rollback':rollback})
                finally:
                    if task and not task.done():task.cancel();await asyncio.gather(task,return_exceptions=True)
                    event.remove(engine.sync_engine,'before_cursor_execute',insertion)
                    async with factory() as db:
                        await db.execute(update(RoomMember).where(RoomMember.room_id==rooms[0],RoomMember.user_id==case['uid']).values(left_at=None,consent_version=auth.POSTGAME_POLICY_VERSION))
                        await db.execute(update(Session).where(Session.token_hash==auth.token_hash(tokens[case['uid']])).values(revoked_at=None,expires_at=auth.now_utc()+timedelta(days=30)));await db.commit()
        from fastapi import HTTPException
        active=True;queries.clear()
        try:
            async with factory() as db:
                try:await candidate.load_ack_read_state(db,rooms[0],tokens[actors[0][1]],actors[0][2])
                except HTTPException as error:assert error.status_code==401
                else:raise AssertionError('Mismatched expected actor returned badge state')
        finally:active=False
        assert len(queries)==1
        statement,params=queries[0]
        async with factory() as db:
            conn=await db.connection()
            mismatch=(await conn.exec_driver_sql('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) '+statement,params)).scalar_one()[0]
        assert mismatch['Plan']['Actual Rows']==0
        def walk_guard(n):return [n,*[v for child in n.get('Plans',[]) for v in walk_guard(child)]]
        source_nodes=[n for n in walk_guard(mismatch['Plan']) if n.get('Relation Name') in ('chat_messages','private_messages','role_requests','notice_messages','vote_activity')]
        assert all(n['Actual Loops']==0 for n in source_nodes),source_nodes
        return {'result':'pass','cases':rows,'EXPLAIN_work':plans,'postwait_revocation':races,'mismatched_actor_root_rows':0,'mismatched_actor_source_loops':[n['Actual Loops'] for n in source_nodes],
            'fixture':{'rooms':2,'players_each':8,'history_sources_each':20200,'counts':state['counts'],'extra_role_request_and_vote_per_room':True},
            'candidate_source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'static5shape_runtime_binds_None':True,'SQL_shape_lengths':SQL_shapes,'real_public_vote_projection':True,'cookie_expiry_and_revocation_checked':True,'fresh_commits_and_missing_delivery_checked':True,
            'limits':['Identical bareone-route FastAPI/ASGIguard with no-op logmetrics; realPG/auth/body/source/upsert/postwait recheck included. Not fullrouting/network/parallelcapacity.','Checkpoint reset outside timedinterval; all sixalternatingCPU/query samples/slowercases retained.','Default204/loader/query/HTTP preserved; fusedmode compares whole ACK+GET graph, not identical wirestatus. Valid delivered200readstate is atomic afterupsert/freshsameactorSession check. Stronger optsession-revocation rollback documented separately.']}
    finally:
        active=False;event.remove(engine.sync_engine,'before_cursor_execute',capture)
        for client in clients.values():await client.aclose()
        await engine.dispose()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report', type=Path, required=True)
    args = p.parse_args()
    if args.report.exists():
        p.error('Choose a new report')
    parsed = urlsplit(os.environ.get('DATABASE_URL', ''))
    if parsed.hostname not in ('127.0.0.1', 'localhost') or parsed.port != 55432 or parsed.path != '/ma_soi_ux2':
        p.error('Owned55432base only')
    name = 'ma_soi_read_ack_scope_' + uuid4().hex[:12]
    env = {**os.environ, 'DATABASE_URL': urlunsplit(parsed._replace(path='/' + name)), 'APP_ENV': 'local',
        'DB_POOL_SIZE': '4', 'DB_POOL_MAX_OVERFLOW': '0', 'APP_ORIGINS': 'http://localhost:5173'}
    os.environ.update(env)
    from check_checkpoint_sql3_plans import source_hash
    original = source_hash()
    with psycopg.connect(urlunsplit(parsed._replace(scheme='postgresql', path='/postgres')), autocommit=True) as db:
        db.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(name)))
        try:
            subprocess.run([str(ROOT / '.venv/bin/alembic'), '-c', 'backend/alembic.ini', 'upgrade', 'head'], cwd=ROOT, env=env, check=True, capture_output=True)
            result = asyncio.run(measure(args.report.with_suffix('.cases.jsonl')))
            assert source_hash() == original
        except Exception as error:
            import traceback
            traceback.print_exc()
            result = {'result': 'fail', 'error_type': type(error).__name__, 'message': str(error)[:500]}
        finally:
            db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    result.update(backend_source_sha256=original, backend_source_unchanged=source_hash() == original,
        owned_database_dropped=True, test_source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    with args.report.open('x') as f:
        json.dump(result, f, indent=2, default=str); f.write('\n')
    print(json.dumps({'result': result['result'], 'cases': len(result.get('cases', [])), 'error': result.get('message')}), flush=True)
    if result['result'] != 'pass':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
