"""Read-query plans on an owned multi-room history fixture; no existing app DB.

--create creates/tag a fresh DB and state file; subsequent runs verify that tag.
--drop removes only that owned DB. Reports are never overwritten. EXPLAIN params
are kept in memory; persisted plans redact fixture UUIDs and contain no raw SQL.
"""
import argparse
import asyncio
from collections import defaultdict
from datetime import timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit,urlunsplit
from uuid import UUID,uuid4

import psycopg
from psycopg import sql

ROOT=Path(__file__).resolve().parents[1]

def source_hash():
    h=hashlib.sha256()
    for p in sorted((ROOT/'backend/app').rglob('*.py')):h.update(str(p.relative_to(ROOT)).encode());h.update(p.read_bytes())
    return h.hexdigest()

def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,default=str).encode()).hexdigest()

def chunks(rows,size=1000):
    for start in range(0,len(rows),size):yield rows[start:start+size]

async def create_fixture(*, players=12):
    from sqlalchemy import insert,select,text
    from load_checkpoint_g import seed
    from app.auth import now_utc
    from app.db.models import (ChatMessage,PrivateMessage,NoticeMessage,GameEvent,Room,RoomChannel,
                               RoomDeliveryStream,RoomDelivery,Outbox,ContentRevision)
    from app.db.session import session_factory
    if type(players) is not int or not 4 <= players <= 25:
        raise ValueError('Bounded history fixture:4–25 players per room')
    rooms=await seed(2,players);stamp=now_utc();counts=defaultdict(int)
    async with session_factory()() as db:
        for room in rooms:
            refs={(c.kind,c.channel_key):c.id for c in (await db.scalars(select(RoomChannel).where(RoomChannel.room_id==room.id))).all()}
            events=[];models=defaultdict(list);deliveries=[];streams=defaultdict(int);positions=defaultdict(list);source_records=[]
            actors=[room.host,*room.players]
            def record(eid,seq,kind,sender,payload,audience,identity,creation=True):
                events.append(dict(id=eid,room_id=room.id,sequence=seq,actor_user_id=sender,kind=kind,
                    visibility='room' if identity[0] in ('common','announcement') else 'host',payload=payload))
                for uid in audience:
                    streams[uid]+=1;cid=refs[identity]
                    deliveries.append(dict(id=uuid4(),room_id=room.id,user_id=uid,position=streams[uid],
                        source_event_id=eid,scopes=['channels','chat'],channel_ids=[str(cid)]))
                    if creation:positions[(uid,cid)].append(streams[uid])
            for i in range(1,20001):
                slot=i%10;participant=room.players[(i//10)%players];sender=room.host if i%7==0 else participant
                eid=uuid4();sid=uuid4();identity=None
                row=dict(id=sid,event_id=eid,room_id=room.id,sequence=i,updated_sequence=i,
                    sender_user_id=sender.id,text='History fixture '+str(i)+' · '+'nội dung '*30,created_at=stamp+timedelta(seconds=i))
                if slot<4:
                    identity=('common','');audience=[a.id for a in actors]
                    row.update(channel='common',team_label=None,participant_user_id=None,recipient_ids=[]);model=ChatMessage;kind='chat.sent'
                elif slot<7:
                    label='Đội A' if i%2 else 'Đội B';team=[p for p in room.players if p.team==label]
                    sender=room.host if i%7==0 else team[(i//10)%len(team)];row['sender_user_id']=sender.id
                    identity=('team',label);audience=[room.host.id,*(p.id for p in team)]
                    row.update(channel='team',team_label=label,participant_user_id=None,recipient_ids=[str(p.id) for p in team]);model=ChatMessage;kind='chat.sent'
                else:
                    identity=('moderator_dm',str(participant.id));audience=[room.host.id,participant.id]
                    if slot==9:
                        sender=room.host;row['sender_user_id']=sender.id;row.update(user_id=participant.id);model=PrivateMessage;kind='player.private_message_sent'
                    else:
                        row.update(channel='host',team_label=None,participant_user_id=participant.id,recipient_ids=[]);model=ChatMessage;kind='chat.sent'
                payload={'phase_type':'day','round_number':0}
                record(eid,i,kind,sender.id,payload,audience,identity)
                models[model].append(row);source_records.append((row,model,audience,identity))
            sequence=20000
            for i in range(200):
                sequence+=1;eid=uuid4()
                row=dict(id=eid,event_id=eid,room_id=room.id,sequence=sequence,updated_sequence=sequence,
                    sender_user_id=room.host.id,text='Notice '+str(i),current_text='Notice '+str(i),created_at=stamp)
                audience=[a.id for a in actors];identity=('announcement','')
                record(eid,sequence,'event.custom_announcement',room.host.id,{'public_text':row['text']},audience,identity)
                models[NoticeMessage].append(row);source_records.append((row,NoticeMessage,audience,identity))
            revisions=[]
            candidates=[r for i,r in enumerate(source_records) if i%700==0]
            deleted=[r for model in (ChatMessage,PrivateMessage,NoticeMessage) for r in [v for v in source_records if v[1] is model][-3:]]
            for entry in [*candidates,*deleted]:
                row,model,audience,identity=entry;sequence+=1;eid=uuid4();delete=entry in deleted
                action='delete' if delete else 'edit';row['updated_sequence']=sequence
                revisions.append(dict(room_id=room.id,source_event_id=row['event_id'],
                    current_text=None if delete else 'Edited fixture',edited_at=None if delete else stamp,deleted_at=stamp if delete else None))
                record(eid,sequence,'content.revision_decided',room.host.id,
                    {'request':{'source_event_id':str(row['event_id']),'action':action},'new_text':None if delete else 'Edited fixture'},audience,identity,False)
            # Deliberate source UUID collision across tables; event identities differ.
            models[PrivateMessage][0]['id']=models[ChatMessage][0]['id']
            for batch in chunks(events):await db.execute(insert(GameEvent),batch)
            for model,rows in models.items():
                for batch in chunks(rows):await db.execute(insert(model),batch)
                counts[model.__tablename__]+=len(rows)
            await db.execute(insert(ContentRevision),revisions)
            await db.execute(insert(RoomDeliveryStream),[dict(room_id=room.id,user_id=uid,position=position) for uid,position in streams.items()])
            for batch in chunks(deliveries):await db.execute(insert(RoomDelivery),batch)
            for batch in chunks([dict(event_id=e['id'],created_at=stamp,published_at=stamp) for e in events]):await db.execute(insert(Outbox),batch)
            stored=await db.get(Room,room.id);stored.version=sequence
            counts['game_events']+=len(events);counts['room_deliveries']+=len(deliveries)
            await db.commit();print('SQL.3 history seeded: one room, 20,200 sources',flush=True)
        await db.execute(text('ANALYZE'));await db.commit()
    factory=session_factory();await factory.kw['bind'].dispose()
    return {'rooms':[{'id':str(r.id),'host':str(r.host.id),'actor':str(r.players[0].id)} for r in rooms],
            'counts':dict(counts),'fixture_limits':[f'Synthetic two rooms x{players} players +host, 20,200 sources/room; not a 500-player run.',
                'Common/team/DM/private/notice, deleted and edited sources, cross-table source UUID collision.',
                'No long-history role-request or vote rows; those semantics are covered by backend/browser suites and the UI workload.']}

async def measure(state, uncached=False):
    from sqlalchemy import event,select,text,func
    from sqlalchemy.dialects.postgresql import insert
    from app.chat import read_chat_context,read_chat_page
    from app.chat_reads import unread_channels
    from app.channels import visible_channels
    from app.db.models import User,RoomChannel,RoomDelivery,ChannelRead
    from app.db.session import session_factory
    if uncached:
        # Same SQL/parameters as production, deliberately rebuild expression
        # graphs each call to verify that structural memoization changes no data.
        import app.chat_reads as reads_module
        import app.chat_activity as activity_module
        import app.chat as chat_module
        import app.channels as channels_module
        async def reference_unread(db,rid,uid):
            return set((await db.scalars(reads_module._unread_query(),{'unread_room':rid,
                'unread_user':uid,'unread_recipients':[str(uid)]})).all())
        async def reference_activity(db,room,uid,*,team_labels):
            expanded=room.owner_user_id==uid or room.status=='finished'
            return (await db.execute(activity_module._activity_query(expanded),{'activity_room':room.id,
                'activity_user':uid,'activity_recipients':[str(uid)],'activity_teams':sorted(label for label in team_labels if label)})).all()
        reads_module.unread_channels=reference_unread;channels_module.unread_channels=reference_unread
        chat_module.channel_activity=reference_activity;unread_channels=reference_unread
    factory=session_factory();engine=factory.kw['bind'];captured=[];current=None
    def before(conn,cursor,statement,parameters,context,many):
        if current and statement.lstrip().upper().startswith(('SELECT','WITH')):captured.append((current,statement,parameters))
    event.listen(engine.sync_engine,'before_cursor_execute',before)
    results={};plans=[]
    room=state['rooms'][0];rid=UUID(room['id']);actor=UUID(room['actor'])
    seen=set()
    async def explain_records(conn,records):
        for label,statement,params in records:
            fingerprint=hashlib.sha256(statement.encode()).hexdigest()[:16]
            key=(label,fingerprint)
            if key in seen:continue
            seen.add(key)
            raw=(await conn.exec_driver_sql('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) '+statement,params)).scalar_one()[0]
            serialized=re.sub(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}','<fixture-uuid>',json.dumps(raw))
            plan=json.loads(serialized)
            plans.append({'label':label,'fingerprint':fingerprint,'planning_ms':raw['Planning Time'],'execution_ms':raw['Execution Time'],
                'shared_hit_blocks':raw['Plan'].get('Shared Hit Blocks',0),'shared_read_blocks':raw['Plan'].get('Shared Read Blocks',0),'plan':plan})
    try:
        for mode in ('all-unread','tail-unread','all-read'):
            async with factory() as db:
                await db.execute(text('DELETE FROM channel_reads'))
                # Real creation checkpoints: revisions are deliberately not ACKable as creations.
                rows=(await db.execute(text('''SELECT d.user_id,c.id,array_agg(d.position ORDER BY d.position) positions
                    FROM room_deliveries d JOIN room_channels c ON c.room_id=d.room_id AND d.channel_ids @> jsonb_build_array(c.id::text)
                    JOIN game_events e ON e.id=d.source_event_id
                    WHERE d.room_id=:rid AND e.kind IN ('chat.sent','player.private_message_sent','event.custom_announcement')
                    GROUP BY d.user_id,c.id'''),{'rid':rid})).all()
                if mode!='all-unread':
                    await db.execute(insert(ChannelRead),[dict(room_id=rid,user_id=uid,channel_id=cid,
                        position=positions[-1] if mode=='all-read' else positions[-5] if len(positions)>4 else 0) for uid,cid,positions in rows])
                await db.commit()
            for actor_kind,uid in [('player',actor),('host',UUID(room['host']))]:
                batch_start=len(captured)
                async with factory() as db:
                    await db.execute(text("SET LOCAL statement_timeout='20000ms'"))
                    user=await db.get(User,uid);label=f'{mode}:{actor_kind}'
                    current=label+':unread';unread=await unread_channels(db,rid,uid)
                    current=label+':context';context=await read_chat_context(rid,user,db)
                    current=label+':catalog';catalog=await visible_channels(db,rid,user)
                    current=label+':common-tail';page=await read_chat_page(db,user,rid,'common',None,19900,None,30,None,None,include_private=True)
                    current=label+':dm-tail';dm=await read_chat_page(db,user,rid,'host',None,19900,None,30,None,actor if actor_kind=='host' else None,include_private=True,include_requests=True)
                    current=label+':delivery';delivery=(await db.scalars(select(RoomDelivery).where(RoomDelivery.room_id==rid,
                        RoomDelivery.user_id==uid,RoomDelivery.position>5000).order_by(RoomDelivery.position).limit(51))).all()
                    current=None
                    ctx=context.model_dump(mode='json');ctx['activity']=sorted(ctx['activity'],key=lambda x:json.dumps(x,sort_keys=True))
                    value={'unread':sorted(map(str,unread)),'context':ctx,'catalog':[c.model_dump(mode='json') for c in catalog],
                        'common':page.model_dump(mode='json'),'dm':dm.model_dump(mode='json'),'delivery':[str(d.id) for d in delivery]}
                    results[label]={'semantic_hash':digest(value),'unread_count':len(unread),'catalog_count':len(catalog)}
                    # Explain before moving to another checkpoint state.
                    await explain_records(await db.connection(),captured[batch_start:])
                print('SQL.3 captured '+label,flush=True)
        return {'result':'pass','measurement_revision':2,'sql_build_mode':'uncached-equivalent' if uncached else 'prepared-expression','cases':results,'plans':plans,'statement_count':len(captured),
                'limits':['Warm-cache EXPLAIN ANALYZE, sequential cases, not percentiles or API/CPU utilization.',
                          'Fresh ANALYZE fixture. UUID values redacted; raw SQL/params not persisted.']}
    finally:
        event.remove(engine.sync_engine,'before_cursor_execute',before);await engine.dispose()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state',type=Path,required=True);parser.add_argument('--report',type=Path)
    parser.add_argument('--create',action='store_true');parser.add_argument('--drop',action='store_true')
    parser.add_argument('--uncached',action='store_true',help='Equivalent current SQL rebuilt per call; a structural-cache semantic reference, not the SQL.2 baseline')
    args=parser.parse_args()
    if not args.drop and (not args.report or args.report.exists()):parser.error('Choose a new --report')
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('localhost','127.0.0.1') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':parser.error('Disposable ma_soi_ux2 at localhost:55432 only')
    admin_url=urlunsplit(parsed._replace(scheme='postgresql',path='/postgres'))
    with psycopg.connect(admin_url,autocommit=True) as admin:
        if args.create:
            if args.state.exists():parser.error('State already exists')
            nonce=uuid4().hex[:12];name='ma_soi_sql3_plan_'+nonce
            admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
            admin.execute(sql.SQL('COMMENT ON DATABASE {} IS {}').format(sql.Identifier(name),sql.Literal('SQL3 owned fixture '+nonce)))
            state={'database':name,'nonce':nonce}
            args.state.write_text(json.dumps(state))
        else:state=json.loads(args.state.read_text());name=state['database'];nonce=state['nonce']
        if name!='ma_soi_sql3_plan_'+nonce or not re.fullmatch('[0-9a-f]{12}',nonce):raise SystemExit('Invalid owned fixture identity')
        tag=admin.execute('SELECT shobj_description(oid,\'pg_database\') FROM pg_database WHERE datname=%s',(name,)).fetchone()
        if tag!=('SQL3 owned fixture '+nonce,):raise SystemExit('Owned fixture tag mismatch')
        if args.drop:
            admin.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)));args.state.unlink();print('Owned SQL.3 plan database dropped');return
        url=urlunsplit(parsed._replace(path='/'+name));os.environ['DATABASE_URL']=url
        if args.create:
            subprocess.run([str(ROOT/'.venv/bin/alembic'),'-c','backend/alembic.ini','upgrade','head'],cwd=ROOT,check=True,capture_output=True)
            state.update(asyncio.run(create_fixture()));args.state.write_text(json.dumps(state,indent=2))
        result=asyncio.run(measure(state,args.uncached));result.update(backend_source_sha256=source_hash(),fixture_counts=state['counts'],fixture_limits=state['fixture_limits'],fixture_nonce=nonce)
        args.report.parent.mkdir(parents=True,exist_ok=True);args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({'result':result['result'],'plans':len(result['plans']),'report':str(args.report)}),flush=True)

if __name__=='__main__':main()
