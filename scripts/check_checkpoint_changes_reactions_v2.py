"""AO: full selected page and TimelineItem parity for reaction folding."""
import argparse
import asyncio
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import statistics
import subprocess
import time
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

import psycopg
from psycopg import sql
from fastapi import HTTPException
from sqlalchemy import delete, event, select, text, update

ROOT = Path(__file__).resolve().parents[1]


async def measure(journal):
    from check_checkpoint_sql3_plans import create_fixture
    from app import chat, auth, chat_timeline
    from app.chat_access import load_chat_access
    from app.db.events import append_event
    from app.db.models import ChatMessage, ContentRevision, GameEvent, RoleRequest, RoleSnapshot, Room, RoomMember, User, MessageReaction, PrivateMessage
    from app.db.session import session_factory
    path = ROOT / 'docs/checkpoint-g/sql-7-changes-reactions-candidate-20261130.py'
    spec = importlib.util.spec_from_file_location('chat_changes_candidate', path)
    candidate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(candidate)
    reader = candidate.candidate_reader()
    render = candidate.candidate_output()
    state = await create_fixture(players=8)
    factory = session_factory()
    engine = factory.kw['bind']
    rooms, actors, bounds = [], [], []
    async with factory() as db:
        for data in state['rooms']:
            rid = UUID(data['id']); rooms.append(rid)
            members = (await db.scalars(select(RoomMember.user_id).where(RoomMember.room_id == rid)
                .order_by(RoomMember.seat_number))).all()
            host = UUID(data['host']); actors.append([host, members[0], members[-1]])
            definitions = (await db.get(RoleSnapshot, rid)).definitions
            collision = await db.scalar(select(ChatMessage.id).where(ChatMessage.room_id == rid).limit(1))
            for index in range(4):
                source = await append_event(db, rid, members[0], 'role.request_submitted', 'host',
                    {'request': {'user_id': str(members[0])}, 'participant_user_id': str(members[0]),
                     'phase_type': 'day', 'round_number': 0})
                row = RoleRequest(id=collision if index == 0 else uuid4(), room_id=rid,
                    event_id=source.id, sequence=source.sequence, updated_sequence=source.sequence,
                    user_id=members[0], role_id=definitions[0]['id'], role_name='Prototype role',
                    text='Request fixture 🙂', phase_type='day', round_number=0, created_at=source.created_at)
                db.add(row); await db.flush()
                if index % 2:
                    revision = await append_event(db, rid, host, 'role.request_reviewed', 'host',
                        {'request': {'user_id': str(members[0])}, 'phase_type': 'day', 'round_number': 0})
                    row.updated_sequence = revision.sequence; row.status = 'approved'; row.reply_text = 'Fixture reply'
            await db.commit()
            bounds.append((await db.get(Room, rid)).version)
        for rid, member_ids in zip(rooms, actors):
            for model in (ChatMessage, PrivateMessage, RoleRequest):
                early=(await db.scalars(select(model).where(model.room_id==rid).order_by(model.sequence).limit(90))).all()
                late=(await db.scalars(select(model).where(model.room_id==rid).order_by(model.sequence.desc()).limit(90))).all()
                for item in {item.id:item for item in [*early,*late]}.values():
                    for emoji,uid in [('🙂',member_ids[0]),('🙂',member_ids[1]),('👨‍👩‍👧‍👦',member_ids[2]),('❤️',member_ids[1])]:
                        db.add(MessageReaction(room_id=rid,source_event_id=item.event_id,user_id=uid,emoji=emoji))
        await db.commit()
        await db.execute(text('ANALYZE')); await db.commit()

    active = False; counts = {'queries': 0, 'checkouts': 0}; statements = []
    def capture(_conn, _cursor, statement, params, _context, _many):
        if active:
            counts['queries'] += 1; statements.append((statement, params))
    def checkout(*_args):
        if active: counts['checkouts'] += 1
    event.listen(engine.sync_engine, 'before_cursor_execute', capture)
    event.listen(engine.sync_engine, 'checkout', checkout)
    rows, plans, temporal = [], [], []

    async def baseline(db, user, rid, channel, created, updated, options, access):
        page=await chat.read_chat_page(db,user,rid,channel,None,None,updated,
            changes_after_sequence=created,include_tombstones=True,access=access,**options)
        return page,page._changes_are_arrivals

    async def execute(which, ri, uid, channel, created, updated, options):
        nonlocal active
        async with factory() as db:
            user = await db.get(User, uid)
            try:
                access = await load_chat_access(db, rooms[ri], uid)
            except HTTPException as e:
                return {'status': e.status_code, 'detail': e.detail}, 0., dict(queries=0, checkouts=0), []
            opts = {'limit': 3, 'team_label': 'Đội A' if channel == 'team' else None,
                'participant_user_id': actors[ri][1] if channel == 'host' and uid == actors[ri][0] else None,
                'include_private': True, 'include_requests': True, **options}
            counts.update(queries=0, checkouts=0); statements.clear(); active = True
            began = time.process_time()
            try:
                if which == 'baseline':
                    page, is_arrival = await baseline(db, user, rooms[ri], channel, created, updated, opts, access)
                else:
                    page, summaries = await reader(db, user, rooms[ri], channel, None, None, updated,
                        changes_after_sequence=created,
                        include_tombstones=True, access=access, **opts)
                if which=='candidate':is_arrival=page._changes_are_arrivals
                from types import SimpleNamespace
                ref=SimpleNamespace(capabilities=SimpleNamespace(react=True))
                items=(await chat_timeline.output_items(db,page.messages,access.room,user,ref) if which=='baseline' else
                       await render(db,page.messages,access.room,user,ref,summaries))
                output = {'status': 200, 'is_arrival': is_arrival, 'page': page.model_dump(mode='json'),
                    'items':[item.model_dump(mode='json') for item in items]}
            except HTTPException as e:
                output = {'status': e.status_code, 'detail': e.detail}
            finally:
                elapsed = (time.process_time() - began) * 1000; active = False
            return output, elapsed, dict(counts), list(statements)

    async def compare(label, ri, uid, channel, created, updated, options=None, explain=False):
        opts = options or {}
        a, _, ac, aq = await execute('baseline', ri, uid, channel, created, updated, opts)
        b, _, bc, bq = await execute('candidate', ri, uid, channel, created, updated, opts)
        assert a == b, (label, 'output mismatch', a, b)
        minimum_saved = 1 if a['status'] == 200 and a['page']['messages'] else 0
        saved = ac['queries'] - bc['queries']
        # Host DM validates participant existence on each legacy page read.
        # Folding the fallback also removes its duplicate validation SELECT.
        assert saved >= minimum_saved, (label, ac, bc, minimum_saved)
        if not minimum_saved:
            assert saved == 0, (label, ac, bc)
        times = {'baseline': [], 'candidate': []}; counters = {'baseline': [], 'candidate': []}
        for repeat in range(6):
            for mode in (('baseline','candidate') if repeat % 2 == 0 else ('candidate','baseline')):
                output, cpu, count, _ = await execute(mode, ri, uid, channel, created, updated, opts)
                assert output == a and count == (ac if mode == 'baseline' else bc), label
                times[mode].append(cpu); counters[mode].append(count)
        row = {'case': label, 'status': a['status'], 'complete_chosen_page_equal': True,
            'is_arrival': a.get('is_arrival'), 'output_sha256': hashlib.sha256(json.dumps(a, sort_keys=True).encode()).hexdigest(),
            'CPU_ms_samples': times, 'CPU_ms_median': {k:statistics.median(v) for k,v in times.items()},
            'actual_counters': counters, 'queries_saved': saved}
        rows.append(row)
        with journal.open('a') as f: json.dump(row, f); f.write('\n')
        if explain:
            work = {}
            async with factory() as db:
                conn = await db.connection()
                for mode, queries in (('baseline', aq), ('candidate', bq)):
                    work[mode] = []
                    for statement, params in queries:
                        result = (await conn.exec_driver_sql('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) '+statement, params)).scalar_one()[0]
                        plan = result['Plan']
                        def walk(node):
                            return [node, *(n for child in node.get('Plans', []) for n in walk(child))]
                        nodes = walk(plan)
                        work[mode].append({'execution_ms':result['Execution Time'],'planning_ms':result['Planning Time'],
                            'root_rows':plan['Actual Rows'],'shared_hit_blocks':plan.get('Shared Hit Blocks',0),
                            'shared_read_blocks':plan.get('Shared Read Blocks',0),
                            'maximum_node_rows':max(n['Actual Rows'] for n in nodes),
                            'guarded_branches':[{'node':n['Node Type'],'loops':n['Actual Loops'],'rows':n['Actual Rows'],
                                'one_time_filter':n.get('One-Time Filter')} for n in nodes if 'One-Time Filter' in n]})
            assert sum(p['shared_hit_blocks']+p['shared_read_blocks'] for p in work['candidate']) <= 2*sum(
                p['shared_hit_blocks']+p['shared_read_blocks'] for p in work['baseline'])+100, (label, 'rescan regression')
            plans.append({'case':label,'work':work})
        print(json.dumps({'case':label,'status':a['status'],'arrivals':a.get('is_arrival'),
            'CPU_ms_median':row['CPU_ms_median'],'queries_saved':saved}),flush=True)
        return a

    try:
        for ri, rid in enumerate(rooms):
            bound = bounds[ri]
            for actor_name, uid in zip(('host','player','otherteam'), actors[ri]):
                for channel in ('common','team','host'):
                    cases = [('arrivals',0,bound),('near-tail',19980,0),('revisions-only',bound,0),
                        ('late-revisions',bound,20000),('empty',bound,bound),('future-created',bound+30,0)]
                    for name, created, updated in cases:
                        await compare(f'{ri}:{actor_name}:{channel}:{name}',ri,uid,channel,created,updated,
                            explain=ri==0 and actor_name=='player' and name in ('near-tail','late-revisions'))
            for limit in (1,2,30,50):
                for channel in ('common','team','host'):
                    for name,created,updated in [('arrival',19900,0),('revision',bound,0)]:
                        await compare(f'{ri}:limit{limit}:{channel}:{name}',ri,actors[ri][1],channel,created,updated,{'limit':limit})
            for label, uid, channel, options in [
                ('wrong-team-filter',actors[ri][1],'common',{'team_label':'Đội A'}),
                ('player-foreign-participant',actors[ri][1],'host',{'participant_user_id':actors[ri][2]}),
                ('host-missing-participant',actors[ri][0],'host',{'participant_user_id':None}),
                ('host-foreign-participant',actors[ri][0],'host',{'participant_user_id':actors[1-ri][1]}),
                ('legacy-no-private',actors[ri][0],'host',{'include_private':False,'include_requests':False}),
                ('old-empty-team',actors[ri][1],'team',{'team_label':'Never sent team 🌙'}),
                ('outsider',actors[1-ri][1],'common',{})]:
                await compare(f'{ri}:{label}',ri,uid,channel,bound,0,options)
            async with factory() as db:
                await db.execute(update(Room).where(Room.id==rid).values(status='finished'))
                await db.execute(update(RoomMember).where(RoomMember.room_id==rid,RoomMember.user_id==actors[ri][1]).values(left_at=auth.now_utc()))
                await db.commit()
            for uid in actors[ri]:
                for channel in ('common','team','host'):
                    for name,created,updated in [('arrival',19980,0),('revisions',bound,0),('empty',bound,bound)]:
                        await compare(f'{ri}:finished:{uid==actors[ri][0]}:{uid==actors[ri][1]}:{channel}:{name}',ri,uid,channel,created,updated,{'limit':30})
            async with factory() as db:
                await db.execute(update(RoomMember).where(RoomMember.room_id==rid,RoomMember.user_id==actors[ri][1]).values(consent_version='revoked'))
                await db.commit()
            await compare(f'{ri}:finished-revoked-consent',ri,actors[ri][1],'common',bound,0)
        ri=1;rid=rooms[ri];uid=actors[ri][1];bound=bounds[ri]
        async with factory() as db:
            await db.execute(update(Room).where(Room.id==rid).values(status='playing'))
            await db.execute(update(RoomMember).where(RoomMember.room_id==rid,RoomMember.user_id==uid).values(left_at=None,consent_version=auth.POSTGAME_POLICY_VERSION))
            await db.commit()
        previous = await compare('fresh-before-commit-empty',ri,uid,'common',bound,bound)
        assert not previous['page']['messages']
        async with factory() as db:
            source = await append_event(db,rid,actors[ri][0],'chat.sent','room',{'channel':'common','phase_type':'day','round_number':0})
            row=ChatMessage(room_id=rid,event_id=source.id,sequence=source.sequence,updated_sequence=source.sequence,
                channel='common',sender_user_id=actors[ri][0],recipient_ids=[],text='Fresh committed source',created_at=source.created_at)
            db.add(row);await db.commit();source_id=row.id;source_sequence=row.sequence
        after=await compare('fresh-committed-arrival',ri,uid,'common',bound,bound)
        assert after['is_arrival'] and [m['id'] for m in after['page']['messages']]==[str(source_id)]
        async with factory() as db:
            added=await append_event(db,rid,uid,'chat.reaction_decided','room',{'request':{'source_event_id':str(source.id)}})
            await db.execute(update(ChatMessage).where(ChatMessage.id==source_id).values(updated_sequence=added.sequence))
            db.add_all([MessageReaction(room_id=rid,source_event_id=source.id,user_id=uid,emoji='🙂'),
                MessageReaction(room_id=rid,source_event_id=source.id,user_id=actors[ri][0],emoji='🙂'),
                MessageReaction(room_id=rid,source_event_id=source.id,user_id=actors[ri][2],emoji='👨‍👩‍👧‍👦'),
                MessageReaction(room_id=rooms[0],source_event_id=source.id,user_id=actors[0][0],emoji='👻')])
            await db.commit();added_sequence=added.sequence
        reacted=await compare('fresh-committed-reactions-ignore-wrongroom-row',ri,uid,'common',source_sequence,source_sequence)
        summary={r['emoji']:(r['count'],r['mine']) for r in reacted['items'][0]['reactions']}
        assert summary=={'🙂':(2,True),'👨‍👩‍👧‍👦':(1,False)},summary
        async with factory() as db:
            removed=await append_event(db,rid,uid,'chat.reaction_decided','room',{'request':{'source_event_id':str(source.id)}})
            await db.execute(delete(MessageReaction).where(MessageReaction.room_id==rid,MessageReaction.source_event_id==source.id))
            await db.execute(update(ChatMessage).where(ChatMessage.id==source_id).values(updated_sequence=removed.sequence))
            await db.commit()
        unreacted=await compare('fresh-committed-reaction-removal',ri,uid,'common',source_sequence,added_sequence)
        assert unreacted['items'][0]['reactions']==[]
        async with factory() as db:
            revision=await append_event(db,rid,actors[ri][0],'content.revision_decided','host',
                {'request':{'source_event_id':str(source.id),'action':'delete'}})
            await db.execute(update(ChatMessage).where(ChatMessage.id==source_id).values(updated_sequence=revision.sequence))
            db.add(ContentRevision(room_id=rid,source_event_id=source.id,deleted_at=auth.now_utc()))
            await db.commit()
        deleted=await compare('fresh-committed-deletion',ri,uid,'common',source_sequence,source_sequence)
        assert not deleted['is_arrival'] and deleted['page']['messages'][0]['deleted']
        temporal.extend(['same cached shape observes new committed source then deletion','creation-first paging and revisionfallback across rooms/actors/limits'])
        for channel in ('common','team','host'):
            for bits in range(32):
                query=candidate.page_statement(channel,bool(bits&1),True,True,bool(bits&2),bool(bits&4),bool(bits&8),'changes',False,bool(bits&16))
                assert all(v is None for k,v in query.compile().params.items() if k.startswith('page_'))
        assert all(v is None for k,v in query.compile().params.items() if k=='reaction_actor')
        info=candidate.page_statement.cache_info();assert info.maxsize==64 and info.currsize<=64
        return {'result':'pass','cases':rows,'EXPLAIN_work':plans,'temporal_checks':temporal,
            'cache_info':str(info),'candidate_source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'fixture':{'rooms':2,'players_each':8,'history_sources_each':20200,'counts':state['counts'],'extra_role_requests_per_room':4},
            'limits':['Source authorization loaded fresh outside timed page interval identically; alreadycheckedout connection. No leasewait/capacity claim.','Sixalternating CPU/query samples percase; all slower medians retained. No UI/SDK/app changes.','One coherent SQL snapshot for bounded page and reactions; source cursor is unchanged. Request status/versionreceipt still uses current extra query; no cache of results or authority.']}
    finally:
        active=False;event.remove(engine.sync_engine,'before_cursor_execute',capture);event.remove(engine.sync_engine,'checkout',checkout);await engine.dispose()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report', type=Path, required=True)
    args = p.parse_args()
    if args.report.exists():
        p.error('Choose a new report')
    parsed = urlsplit(os.environ.get('DATABASE_URL', ''))
    if parsed.hostname not in ('127.0.0.1', 'localhost') or parsed.port != 55432 or parsed.path != '/ma_soi_ux2':
        p.error('Owned55432base only')
    name = 'ma_soi_reaction_pages_' + uuid4().hex[:12]
    env = {**os.environ, 'DATABASE_URL': urlunsplit(parsed._replace(path='/' + name)), 'APP_ENV': 'local',
        'DB_POOL_SIZE': '1', 'DB_POOL_MAX_OVERFLOW': '0', 'APP_ORIGINS': 'http://localhost:5173'}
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
