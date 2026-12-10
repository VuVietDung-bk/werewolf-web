"""Test-local host/recipient split for team unread seek, before app changes."""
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


from sqlalchemy import String, and_, bindparam, case, cast, func, literal, or_, select
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from app.db.models import (ChannelRead, ChatMessage, ContentRevision, GameEvent, NoticeMessage,
                           PrivateMessage, RoleRequest, Room, RoomChannel, RoomDelivery, VoteActivity)

def _team_seek_unread_query():
    room_id = bindparam('unread_room', type_=PG_UUID(as_uuid=True))
    user_id = bindparam('unread_user', type_=PG_UUID(as_uuid=True))
    recipients = bindparam('unread_recipients', type_=JSONB)
    # Registry keys of other kinds can be arbitrary labels. Guard the UUID cast
    # on the key, leaving source UUID columns usable by their participant index.
    participant = cast(case((RoomChannel.kind == 'moderator_dm', RoomChannel.channel_key),
                            else_=None), PG_UUID(as_uuid=True))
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
    # Guard each seek by the outer kind. A single OR inside EXISTS lets
    # PostgreSQL bitmap-scan common/team/DM ranges before rejecting wrong kinds.
    chat_unread = or_(
        and_(RoomChannel.kind == 'common',
            unread_source(ChatMessage, ChatMessage.channel == 'common')),
        and_(RoomChannel.kind == 'team', or_(
            and_(Room.owner_user_id == user_id, unread_source(ChatMessage,
                and_(ChatMessage.channel == 'team', ChatMessage.team_label == RoomChannel.channel_key))),
            and_(Room.owner_user_id != user_id, unread_source(ChatMessage,
                and_(ChatMessage.channel == 'team', ChatMessage.team_label == RoomChannel.channel_key,
                    ChatMessage.recipient_ids.contains(recipients)))))),
        and_(RoomChannel.kind == 'moderator_dm', unread_source(ChatMessage,
            and_(ChatMessage.channel == 'host',
                ChatMessage.participant_user_id == participant))))
    private_match = and_(RoomChannel.kind == 'moderator_dm', PrivateMessage.user_id == participant)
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

import check_checkpoint_unread_split as probe
probe._split_unread_query = _team_seek_unread_query
measure = probe.measure

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report')
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('localhost','127.0.0.1') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':parser.error('Owned PostgreSQL test cluster only')
    nonce=uuid4().hex[:12];name='ma_soi_unread_team_seek_'+nonce
    admin=urlunsplit(parsed._replace(scheme='postgresql',path='/postgres'))
    env={**os.environ,'DATABASE_URL':urlunsplit(parsed._replace(path='/'+name)),'APP_ENV':'local'}
    os.environ.update(env)
    with psycopg.connect(admin,autocommit=True) as db:
        db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        try:
            subprocess.run([str(ROOT/'.venv/bin/alembic'),'-c','backend/alembic.ini','upgrade','head'],cwd=ROOT,env=env,check=True,capture_output=True)
            from check_checkpoint_sql3_plans import create_fixture,source_hash
            before=source_hash();state=asyncio.run(create_fixture(players=25));result=asyncio.run(measure(state)); result['limits']=['Same-transaction current sourceJ metadata versus test-local split host/recipient team seek,18cases,3alternating calls percase.','Only split host versus recipient team EXISTS outside source seek; exactdelivery/deletion/boundary/DM/source and sender predicates unchanged.','Warm-cache sequential EXPLAIN and function latency, not HTTP capacity or a new scale gate.']; result['measurement_helper_sha256']=hashlib.sha256((ROOT/'scripts/check_checkpoint_unread_split.py').read_bytes()).hexdigest();result['backend_source_sha256']=source_hash();assert source_hash()==before
        except Exception as error:
            result={'result':'fail','cases':[],'error_type':type(error).__name__,'sqlstate':getattr(getattr(error,'orig',None),'sqlstate',None),'limits':['Failed measurement preserved; no application source modified or capacity accepted.']}
        finally:db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    result['owned_database_dropped']=True
    result['test_source_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'result':result['result'],'cases':len(result['cases']),'owned_database_dropped':True}),flush=True)


if __name__=='__main__':main()
