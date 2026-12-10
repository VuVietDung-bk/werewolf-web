"""Test-local split unread EXISTS: parity and PostgreSQL plans before app changes."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlsplit,urlunsplit
from uuid import UUID,uuid4

import psycopg
from psycopg import sql

ROOT=Path(__file__).resolve().parents[1]


from sqlalchemy import String, and_, bindparam, cast, func, literal, or_, select
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from app.db.models import (ChannelRead, ChatMessage, ContentRevision, GameEvent, NoticeMessage,
                           PrivateMessage, RoleRequest, Room, RoomChannel, RoomDelivery, VoteActivity)

def _split_unread_query():
    room_id = bindparam('unread_room', type_=PG_UUID(as_uuid=True))
    user_id = bindparam('unread_user', type_=PG_UUID(as_uuid=True))
    recipients = bindparam('unread_recipients', type_=JSONB)
    # Actor delivery positions and room event sequences follow the same commit
    # order. Translate the exact acknowledged delivery into a source seek bound;
    # still require the source's own delivery/position below. Missing old delivery
    # rows fall back to zero, never to a guessed membership/current-team boundary.
    read_sequence = select(GameEvent.sequence).join(RoomDelivery,
        RoomDelivery.source_event_id == GameEvent.id).where(
            RoomDelivery.room_id == room_id, RoomDelivery.user_id == user_id,
            RoomDelivery.position == ChannelRead.position, GameEvent.room_id == room_id
        ).correlate(ChannelRead).scalar_subquery()
    boundary = func.coalesce(read_sequence, 0)
    def unread_source(model, channel_filter):
        # A scalar lookup by the full unique source/actor key prevents a bad
        # nested-loop plan from rescanning an entire room once per delivery.
        delivered_position = select(RoomDelivery.position).where(
            RoomDelivery.room_id == room_id, RoomDelivery.user_id == user_id,
            RoomDelivery.source_event_id == model.event_id).correlate(model).scalar_subquery()
        return select(literal(1)).select_from(model).outerjoin(ContentRevision,
                ContentRevision.source_event_id == model.event_id).where(
                    model.room_id == room_id, model.sequence > boundary,
                    or_(model.sender_user_id != user_id, model.sender_user_id.is_(None)),
                    ContentRevision.deleted_at.is_(None), channel_filter,
                    delivered_position > func.coalesce(ChannelRead.position, 0))\
            .correlate(RoomChannel, ChannelRead, Room).exists()
    chat_unread = or_(
        and_(RoomChannel.kind == 'common',
            unread_source(ChatMessage, ChatMessage.channel == 'common')),
        and_(RoomChannel.kind == 'team', unread_source(ChatMessage,
            and_(ChatMessage.channel == 'team', ChatMessage.team_label == RoomChannel.channel_key,
                or_(Room.owner_user_id == user_id, ChatMessage.recipient_ids.contains(recipients))))),
        and_(RoomChannel.kind == 'moderator_dm', unread_source(ChatMessage,
            and_(ChatMessage.channel == 'host',
                cast(ChatMessage.participant_user_id, String) == RoomChannel.channel_key))))
    private_match = and_(RoomChannel.kind == 'moderator_dm', cast(PrivateMessage.user_id, String) == RoomChannel.channel_key)
    request_position = select(RoomDelivery.position).where(RoomDelivery.room_id == room_id,
        RoomDelivery.user_id == user_id,RoomDelivery.source_event_id == GameEvent.id).correlate(GameEvent).scalar_subquery()
    request_unread = select(literal(1)).select_from(RoleRequest).join(GameEvent,
        (GameEvent.room_id == RoleRequest.room_id) & (GameEvent.sequence == RoleRequest.updated_sequence)).where(
            RoleRequest.room_id == room_id,RoleRequest.updated_sequence > boundary,RoomChannel.kind == 'moderator_dm',
            cast(RoleRequest.user_id,String) == RoomChannel.channel_key,GameEvent.actor_user_id != user_id,
            request_position > func.coalesce(ChannelRead.position,0)).correlate(RoomChannel,ChannelRead).exists()
    query = select(RoomChannel.id).join(Room, Room.id == RoomChannel.room_id).outerjoin(ChannelRead,
        (ChannelRead.room_id == room_id) & (ChannelRead.user_id == user_id) & (ChannelRead.channel_id == RoomChannel.id)
    ).where(RoomChannel.room_id == room_id,
        or_(RoomChannel.kind != 'moderator_dm', RoomChannel.channel_key == cast(user_id, String), Room.owner_user_id == user_id),
        or_(chat_unread, unread_source(PrivateMessage, private_match),unread_source(NoticeMessage, RoomChannel.kind == 'announcement'),unread_source(VoteActivity, RoomChannel.kind == 'vote'),request_unread))
    return query



async def measure(state):
    from sqlalchemy import String,bindparam,cast,event,or_,select,text
    from sqlalchemy.dialects.postgresql import insert
    from app.chat import read_chat_context
    from app.chat_access import load_chat_access
    from app.channels import ChannelSnapshot,channel_snapshot,visible_channels
    from app.db.models import ChannelRead,PlayerState,Room,RoomChannel,User
    from app import channel_metadata as metadata_module
    from app.db.session import session_factory
    baseline_queries=metadata_module._METADATA_QUERIES
    original_unread=metadata_module._UNREAD_QUERY
    metadata_module._UNREAD_QUERY=_split_unread_query()
    try:
        candidate_queries={key:metadata_module._metadata_query(*key) for key in baseline_queries}
    finally:metadata_module._UNREAD_QUERY=original_unread
    factory=session_factory();engine=factory.kw['bind'];label=None;captured=[];cases=[]
    def before(conn,cursor,statement,params,context,many):
        if label:captured.append((label,statement,params))
    event.listen(engine.sync_engine,'before_cursor_execute',before)
    async def case(room,who,mode):
        nonlocal label
        rid=UUID(room['id']);uid=UUID(room[who]);timings={'baseline':[],'candidate':[]};counts={};plans={};digest=None
        async with factory() as db:
            await db.connection(execution_options={'isolation_level':'REPEATABLE READ'})
            await db.execute(text("SET LOCAL statement_timeout='20000ms'"));user=await db.get(User,uid)
            for iteration in range(3):
                outputs={}
                # Alternate order; never compare two independently seeded DBs.
                for name in (('baseline','candidate') if iteration%2==0 else ('candidate','baseline')):
                    metadata_module._METADATA_QUERIES=baseline_queries if name=='baseline' else candidate_queries
                    start_index=len(captured);label=name;began=time.perf_counter()
                    try:
                        value=await channel_snapshot(rid,user,db)
                    finally:label=None
                    timings[name].append(round((time.perf_counter()-began)*1000,3))
                    outputs[name]=value.model_dump(mode='json');counts[name]=len(captured)-start_index
                    if name not in plans:
                        rows=captured[start_index:]
                        merged=[(statement,params) for _,statement,params in rows if 'metadata_activity' in statement]
                        assert len(merged)==1,'Merged read must be one SQL statement'
                        statement,params=merged[0]
                        raw=(await (await db.connection()).exec_driver_sql('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) '+statement,params)).scalar_one()[0]
                        # Plans can contain bound fixture UUIDs. Never persist SQL
                        # text/params, session tokens or unredacted UUID literals.
                        safe=json.loads(re.sub(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',
                            '<fixture-uuid>',json.dumps(raw)))
                        plans[name]={'planning_ms':raw['Planning Time'],'execution_ms':raw['Execution Time'],
                            'shared_hit_blocks':raw['Plan'].get('Shared Hit Blocks',0),'actual_rows':raw['Plan'].get('Actual Rows'),
                            'fingerprint':hashlib.sha256(statement.encode()).hexdigest()[:16],'plan':safe}
                assert outputs['baseline']==outputs['candidate'],(mode,who,'Metadata differs from reference')
                assert not outputs['candidate']['context']['activity']
                assert len({c['id'] for c in outputs['candidate']['channels']})==len(outputs['candidate']['channels'])
                digest=hashlib.sha256(json.dumps(outputs['candidate'],sort_keys=True).encode()).hexdigest()
            assert counts['baseline']==counts['candidate']
            metadata_module._METADATA_QUERIES=baseline_queries
        cases.append({'room':state['rooms'].index(room)+1,'actor':who,'mode':mode,'parity':'pass','semantic_sha256':digest,
            'function_SQL_counts_without_auth':counts,'function_wall_ms':timings,'statement_plans':plans})
        print('Metadata parity passed:',len(cases),mode,who,flush=True)
    try:
        for room in state['rooms']:
            rid=UUID(room['id'])
            for mode in ('all-unread','tail-unread','all-read'):
                async with factory() as db:
                    await db.execute(text('DELETE FROM channel_reads WHERE room_id=:rid'),{'rid':rid})
                    rows=(await db.execute(text('''SELECT d.user_id,c.id,array_agg(d.position ORDER BY d.position) positions
                        FROM room_deliveries d JOIN room_channels c ON c.room_id=d.room_id AND d.channel_ids @> jsonb_build_array(c.id::text)
                        JOIN game_events e ON e.id=d.source_event_id
                        WHERE d.room_id=:rid AND e.kind IN ('chat.sent','player.private_message_sent','event.custom_announcement')
                        GROUP BY d.user_id,c.id'''),{'rid':rid})).all()
                    if mode!='all-unread':
                        await db.execute(insert(ChannelRead),[dict(room_id=rid,user_id=uid,channel_id=cid,
                            position=positions[-1] if mode=='all-read' else positions[-5] if len(positions)>4 else 0) for uid,cid,positions in rows])
                    await db.commit()
                for who in ('actor','host'):await case(room,who,mode)
            async with factory() as db:
                player=await db.get(PlayerState,(rid,UUID(room['actor'])))
                player.team_chat_override_set=True;player.team_chat_label_override='Đội B';await db.commit()
            await case(room,'actor','changed-team')
            async with factory() as db:
                stored=await db.get(Room,rid);stored.status='finished';await db.commit()
            for who in ('actor','host'):await case(room,who,'finished')
        assert engine.sync_engine.pool.checkedout()==0
        return {'result':'pass','cases':cases,'fixture_counts':state['counts'],'fixture_limits':state['fixture_limits'],
            'limits':['Same-transaction current merged snapshot versus test-local split chat unread EXISTS,3 alternating calls per case,18 cases.',
                'Warm-cache sequential function/EXPLAIN measurements, not HTTP percentiles or500-player capacity.',
                'No long-history request/vote rows; full backend/browser/UI workload cover those source types.']}
    finally:
        metadata_module._METADATA_QUERIES=baseline_queries
        event.remove(engine.sync_engine,'before_cursor_execute',before);await engine.dispose()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report')
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('localhost','127.0.0.1') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':parser.error('Owned PostgreSQL test cluster only')
    nonce=uuid4().hex[:12];name='ma_soi_unread_split_'+nonce
    admin=urlunsplit(parsed._replace(scheme='postgresql',path='/postgres'))
    env={**os.environ,'DATABASE_URL':urlunsplit(parsed._replace(path='/'+name)),'APP_ENV':'local'}
    os.environ.update(env)
    with psycopg.connect(admin,autocommit=True) as db:
        db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        try:
            subprocess.run([str(ROOT/'.venv/bin/alembic'),'-c','backend/alembic.ini','upgrade','head'],cwd=ROOT,env=env,check=True,capture_output=True)
            from check_checkpoint_sql3_plans import create_fixture,source_hash
            before=source_hash();state=asyncio.run(create_fixture(players=25));result=asyncio.run(measure(state));result['backend_source_sha256']=source_hash();assert source_hash()==before
        except Exception as error:
            result={'result':'fail','cases':[],'error_type':type(error).__name__,'sqlstate':getattr(getattr(error,'orig',None),'sqlstate',None),'limits':['Failed measurement preserved; no application source modified or capacity accepted.']}
        finally:db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    result['owned_database_dropped']=True
    result['test_source_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'result':result['result'],'cases':len(result['cases']),'owned_database_dropped':True}),flush=True)


if __name__=='__main__':main()
