"""Functional regression for realistic activity planning; no capacity claim."""
import argparse
import asyncio
from collections import Counter
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from uuid import uuid4

from checkpoint_g_workload import (REALISTIC, STRESS, configure_workload,
    Action, realistic_plan, plan_manifest, execute_plan, validate_observation, validate_activity_http)

ROOT = Path(__file__).resolve().parents[1]


def arguments(**changes):
    values = dict(rooms=4,players=25,duration=180,workload_profile=None,
        chat_interval_seconds=25,rate=None,burst=None,ui_workload=False)
    return SimpleNamespace(**(values | changes))


def expect_rejected(callback):
    try: callback()
    except (AssertionError,ValueError,KeyError): return
    raise AssertionError('Invalid workload accepted')


async def executor_checks(checks):
    actions = realistic_plan(2,6,60)
    clock = SimpleNamespace(value=0.)
    async def sleep(seconds):
        clock.value += seconds
        await asyncio.sleep(0)
    seen=[]; tasks=[]
    async def call(action): seen.append(action.id)
    observed, elapsed = await execute_plan(actions,call,60,owned_tasks=tasks,
        clock=lambda:clock.value,sleep=sleep)
    manifest = plan_manifest(actions,2,6,60,25)
    workload = {'human_activity':{'manifest':manifest,'actions':observed},
        'background':{'offered':manifest['action_counts']['chat'],'schedule_seconds':60,
            'actual_seconds':elapsed,'chat_per_second_target':12/25},
        'burst_commands':0,'burst':{'executed':False}}
    validate_observation(workload,rooms=2,players=6,duration=60,chat_interval=25)
    assert set(seen)=={a.id for a in actions} and len(seen)==len(actions)
    assert all(task.done() for task in tasks)
    checks.append('actual executor offers every action once and joins all tasks without wall-clock workload compression')
    from checkpoint_g_preflight import generator_preflight
    workload.update(rooms=2,players_per_room=6,profile=REALISTIC)
    workload['background']['launch_schedule_lag']={'p99_ms':0}
    workload['human_activity']['other_action_launch_lag']={'p95_ms':0}
    data={'result':'pass','checks':[{'result':'pass'} for _ in range(12)],
        'workload':workload,'services':{'HTTP_transport_processes':0}}
    capacity={'measured_steady_burst':{'parent_mean_cores':.2,'API_mean_cores_sum':1,
        'HTTP_all_children_observed_seconds':60,'sampled_seconds':60},
        'HTTP_transport_processes':{},'HTTP_child_loop_lag':{},
        'client_pool_wait_blocked':{'n':0},'runner_event_loop_lag':{'p95_ms':5}}
    def preflight(d=data,c=capacity):return generator_preflight(d,c,next_rooms=2,next_players=6,next_rate=12/25)
    assert preflight()['ready']
    for label,mutate in [
        ('missing-human-action',lambda d:d['workload']['human_activity']['actions'].pop()),
        ('delayed-human-action',lambda d:d['workload']['human_activity']['other_action_launch_lag'].update(p95_ms=501)),
        ('late-chat-cadence',lambda d:d['workload']['background']['launch_schedule_lag'].update(p99_ms=100000))]:
        bad=copy.deepcopy(data);mutate(bad);assert not preflight(bad)['ready']
        checks.append('generator admission rejects '+label)
    bad=copy.deepcopy(capacity);bad['measured_steady_burst']['parent_mean_cores']=.81
    assert not preflight(c=bad)['ready']
    checks.append('realistic profile retains the CPU gate despite removal of artificial one-second burst')
    for label,mutate in [
        ('missing-action',lambda d:d['human_activity']['actions'].pop()),
        ('duplicate-action',lambda d:d['human_activity']['actions'].append(d['human_activity']['actions'][0])),
        ('changed-schedule',lambda d:d['human_activity']['actions'][0].update(scheduled_seconds=999)),
        ('wrong-profile-count',lambda d:d['human_activity']['manifest']['action_counts'].update(chat=1)),
        ('nonfinite-launch',lambda d:d['human_activity']['actions'][0].update(started_seconds=float('nan'))),
        ('early-launch',lambda d:d['human_activity']['actions'][0].update(started_seconds=-1)),
        ('short-window',lambda d:d['background'].update(actual_seconds=1)),
        ('injected-burst',lambda d:d['burst'].update(executed=True))]:
        bad=copy.deepcopy(workload);mutate(bad)
        expect_rejected(lambda:validate_observation(bad,rooms=2,players=6,duration=60,chat_interval=25))
        checks.append('reject '+label)
    started=asyncio.Event();joined=asyncio.Event();owned=[]
    async def failing(action):
        if action.id==actions[0].id:
            started.set()
            try: await asyncio.Event().wait()
            finally: joined.set()
        await started.wait()
        raise RuntimeError('controlled action failure')
    try:
        await execute_plan(actions[:2],failing,60,owned_tasks=owned,clock=lambda:clock.value,sleep=sleep)
    except RuntimeError: pass
    else: raise AssertionError('Action failure swallowed')
    assert joined.is_set() and all(t.done() for t in owned)
    checks.append('action failure propagates once and cancels/joins siblings instead of reducing offered traffic silently')
    entered=asyncio.Event();closed=asyncio.Event();owned=[]
    async def pending(_):
        entered.set()
        try: await asyncio.Event().wait()
        finally: closed.set()
    task=asyncio.create_task(execute_plan(actions[:1],pending,60,owned_tasks=owned,
        clock=lambda:clock.value,sleep=sleep))
    await entered.wait();task.cancel()
    try: await task
    except asyncio.CancelledError: pass
    else: raise AssertionError('Cancellation swallowed')
    assert closed.is_set() and all(t.done() for t in owned)
    checks.append('cancelling executor joins in-flight action before shared transport teardown')


async def deadline_checks(checks):
    actions = tuple(Action(f'deadline:{i}', .005 + i * .007, 'chat', 0) for i in range(4))
    for mode in ('early', 'late'):
        now = 0.
        sleeps = 0
        seen = []
        owned = []
        async def sleep(seconds):
            nonlocal now, sleeps
            sleeps += 1
            # Model both an early loop timer and a delayed scheduler. The
            # callback clock remains real to this model; never round it up.
            now += seconds * .5 if mode == 'early' else seconds + .020
            await asyncio.sleep(0)
        async def call(action):
            seen.append((action.id, now))
        observed, elapsed = await execute_plan(actions, call, .050, owned_tasks=owned,
            clock=lambda: now, sleep=sleep)
        assert len(seen) == len(set(identity for identity, _ in seen)) == len(actions)
        assert all(row['started_seconds'] >= row['scheduled_seconds'] for row in observed)
        assert elapsed >= .050 and all(task.done() for task in owned)
        if mode == 'early':
            assert sleeps > len(actions) + 1
        else:
            assert any(row['started_seconds'] > row['scheduled_seconds'] + .010 for row in observed)
        checks.append(mode + ' timer preserves absolute action/window deadlines and every callback once')


def failure_frame_checks(checks):
    from run_checkpoint_g_load import failure_frames
    secret = 'private-sentinel-do-not-log'
    namespace = {}
    exec(compile('def bad():\n    raise AssertionError(' + repr(secret) + ')',
        '/outside/' + secret + '.py', 'exec'), namespace)
    try:
        namespace['bad']()
    except AssertionError as error:
        frames = failure_frames(error)
    assert frames[-1]['file'] == '<external>' and frames[-1]['function'] == 'bad'
    assert all(set(row) == {'file', 'line', 'function'} for row in frames)
    assert secret not in json.dumps(frames)
    assert failure_frames(AssertionError(secret)) == []
    checks.append('failure locations retain assertion frame without private exception/local/external-path values')
    def recurse(n):
        if n: return recurse(n - 1)
        raise AssertionError(secret)
    try:
        recurse(64)
    except AssertionError as error:
        assert len(failure_frames(error)) == 32
    checks.append('failure source-location retention is capped at32frames')


async def feed_retention_checks(checks):
    from load_checkpoint_g import Feed as ProtocolFeed
    feed = ProtocolFeed(SimpleNamespace(ui_mode=True, page_size=30), SimpleNamespace(v2='/api/v2/rooms/fixture'), None)
    feed.selected = 'selected'
    item = {'id': 'chat:' + str(uuid4()), 'text': 'Full wire text 🌙',
        'author': {'name': 'Fixture'}, 'reactions': [{'emoji': '🐺', 'count': 3, 'mine': True}],
        'read_receipt': str(uuid4())}
    before = copy.deepcopy(item)
    feed.remember(item, 'selected')
    assert item == before and list(feed.items[item['id']]['reactions']) == item['reactions']
    assert set(feed.items[item['id']]) == {'reactions'}
    seen, live = feed.seen[item['id']], feed.live_seen[item['id']]
    revised = {**item, 'text': 'Edited', 'reactions': []}
    feed.remember(revised, 'selected')
    assert not feed.items[item['id']]['reactions'] and len(feed.items) == 1
    assert feed.seen[item['id']] == seen and feed.live_seen[item['id']] == live
    checks.append('compact protocol audit preserves complete reaction counts/mine/removal and first-seen times without mutating parsed input')
    for cid, is_live in (('inactive', True), ('selected', False)):
        row = {**item, 'id': 'chat:' + str(uuid4())}
        feed.remember(row, cid, is_live)
        assert row['id'] in feed.items and row['id'] in feed.seen and row['id'] not in feed.live_seen
    checks.append('inactive/history sources remain auditable without entering measured live visibility')
    feed.run.ui_mode = False
    row = {**item, 'id': 'chat:' + str(uuid4())}
    feed.remember(row, 'inactive')
    assert row['id'] in feed.live_seen
    checks.append('legacy all-channel protocol mode retains its original live visibility')
    feed.run.ui_mode = True
    feed.changes['selected'] = 'opaque-before'
    async def get(*args, **kwargs):
        return {'changes': [{'item': item, 'insert': True}], 'next_changes': 'opaque-after', 'has_more': False}
    feed.get = get
    queued = []
    feed.queue_read = lambda cid, full: queued.append((cid, full))
    await feed.selected_refresh()
    assert feed.last_visible['selected'] is item and queued == [('selected', item)]
    assert queued[0][1]['read_receipt'] == item['read_receipt'] and queued[0][1]['text'] == item['text']
    assert feed.changes['selected'] == 'opaque-after' and item == before
    checks.append('actual selected refresh keeps the full latest item/receipt for ACK after compact audit retention')


async def model_checks(checks):
    """Exercise actual Workload dispatch and HTTP accounting with fake transport."""
    import checkpoint_g_workload as policy
    from load_checkpoint_g import Workload, Actor, FixtureRoom
    args=arguments(rooms=2,players=6,duration=70,metadata_mode='snapshot',page_size=30)
    configure_workload(args)
    run=Workload(args);run.phase='steady';run.rooms=[]
    class Feed:
        def __init__(self,room,actor,team):
            self.online=True;self.seen={};self.items={}
            self.refs={k:{'id':str(uuid4()),'kind':k} for k in ('common','team')}
            # Share common channel addresses across actors, as real registry does.
            self.refs['common']['id']=str(room.id)
            self.selected=self.refs['team' if team else 'common']['id']
            self.channels={v['id']:v for v in self.refs.values()}
        def channel(self,kind):return self.refs[kind]
    for index in range(2):
        room=FixtureRoom(uuid4(),Actor(uuid4(),'fake-host'),
            [Actor(uuid4(),'fake-player','A' if seat<3 else 'B') for seat in range(6)])
        run.rooms.append(room)
        for seat,actor in enumerate((room.host,*room.players)):
            run.feeds[actor.id]=Feed(room,actor,seat%4==1)
    explicitly_read=set()
    async def call(method,actor,path,*,body=None,params=None,category='command',**kwargs):
        run.phase_statuses[f'{run.phase}:{category}:200']+=1
        if category=='read_ack':explicitly_read.add((actor.id,body['visible_item_id']))
        if category=='reaction':
            kind,source_id,*_=path.split('/items/')[1].split('/')
            assert (actor.id,kind+':'+source_id) in explicitly_read,'Reaction sent before explicit UI read ACK'
            for feed in run.feeds.values():
                for item in feed.items.values():item['reactions']=[{'emoji':'🐺'}]
            return {'present':True,'event_id':str(uuid4())}
        return {'id':str(uuid4()),'event_id':str(uuid4()),'vote_round_id':str(uuid4())}
    run.call=call
    real_chat=run.chat
    async def chat(*args):
        result=await real_chat(*args)
        source='chat:'+result['id']
        for feed in run.feeds.values():
            feed.seen[source]=0;feed.items[source]={'reactions':[]}
        return result
    run.chat=chat
    async def wait_source(*args):return
    run.wait_source=wait_source
    original=policy.execute_plan
    async def accelerated(actions,callback,duration,*,owned_tasks):
        seen=[]
        for action in actions:
            await callback(action)
            seen.append({'id':action.id,'kind':action.kind,'scheduled_seconds':action.at,
                'started_seconds':action.at,'completed_seconds':action.at})
        return seen,duration
    policy.execute_plan=accelerated
    try:background,burst=await run.realistic_activity()
    finally:policy.execute_plan=original
    assert run.human_activity['manifest']==args.activity_manifest and not burst['executed']
    assert background['offered']==len([a for a in realistic_plan(2,6,70) if a.kind=='chat'])
    counts=args.activity_manifest['action_counts']
    observed=validate_activity_http({'phase_http_statuses':dict(run.phase_statuses)},counts)
    assert observed['vote']>0 and observed['host_action']>0 and observed['reaction']>0
    assert run.phase_statuses['steady:read_ack:200']==counts['reaction']
    assert not any('host_burst' in key for key in run.phase_statuses)
    assert all(op.get('public_ballot') for op in run.operations if op['category']=='vote')
    for op in run.operations:
        if op['category']=='chat':
            room=next(r for r in run.rooms if r.id==op['room'])
            actor=next(a for a in room.players if a.id==op['actor'])
            kind=run.feed(actor).channels[op['channel_id']]['kind']
            assert op['recipients']=={room.host.id,*(p.id for p in room.players if kind=='common' or p.team==actor.team)}
    checks.append('actual Workload dispatcher emits paced chat/notes/public-votes/add-only-reactions with exact HTTP counts and room/team audiences')
    checks.append('every reaction preserves actual ChatPanel explicit read-before-write ordering, independently of queued250ms ACK')
    assert not run.realistic_votes
    checks.append('vote windows open before their ballots and close cleanly; no repeated target/change/skip/withdraw burst in steady phase')
    bad={'phase_http_statuses':dict(run.phase_statuses)}
    bad['phase_http_statuses']['steady:chat:200']-=1
    expect_rejected(lambda:validate_activity_http(bad,counts))
    checks.append('scheduler records alone cannot hide a missing actual HTTP chat action')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    assert not args.report.exists();checks=[]
    defaults=arguments();configure_workload(defaults)
    assert defaults.workload_profile==REALISTIC and defaults.rate==4 and defaults.burst==0 and defaults.ui_workload
    checks.append('default100-player baseline is4aggregatechat/s and no injected host burst')
    legacy=arguments(rate=5,burst=20);configure_workload(legacy)
    assert legacy.workload_profile==STRESS and legacy.rate==5 and legacy.burst==20
    checks.append('explicit historical rate/burst preserve stress behavior and cannot be mislabeled realistic')
    expect_rejected(lambda:configure_workload(arguments(workload_profile=REALISTIC,rate=5)))
    expect_rejected(lambda:configure_workload(arguments(workload_profile=STRESS,chat_interval_seconds=20)))
    checks.append('reject mixed realistic/stress arguments')
    stages=[]
    for rooms,players,seconds,expected in [(2,25,120,240),(4,25,180,720),(10,25,300,3000),(20,25,600,12000)]:
        actions=realistic_plan(rooms,players,seconds)
        assert actions==realistic_plan(rooms,players,seconds) and len({a.id for a in actions})==len(actions)
        chats=[a for a in actions if a.kind=='chat'];assert len(chats)==expected
        for room in range(rooms):
            for seat in range(players):
                rows=[a.at for a in chats if a.room==room and a.seat==seat]
                assert all(abs(b-a-25)<.00001 for a,b in zip(rows,rows[1:]))
        manifest=plan_manifest(actions,rooms,players,seconds,25)
        stages.append(manifest)
    checks.append('all four stages derive per-actor25s cadence with staggered phases and complete deterministic counts')
    for players in (20,25,30):
        for interval in (20,25,30):
            actions=realistic_plan(2,players,120,interval)
            for room in range(2):
                notes=[a.at for a in actions if a.room==room and a.kind=='host_note']
                assert all(abs(b-a-15)<.00001 for a,b in zip(notes,notes[1:]))
            for a in actions:
                if a.kind in ('vote','vote_change'):assert a.seat%5!=4
    checks.append('20/25/30-player rooms and20/25/30s message intervals keep host cadence and optional vote participation')
    for inputs in [(20,30,600,25),(2,31,60,25),(2,25,float('nan'),25),(2,25,60,0)]:
        expect_rejected(lambda:realistic_plan(*inputs))
    checks.append('reject nonfinite/out-of-bound plans before any DB/service creation')
    asyncio.run(executor_checks(checks));asyncio.run(model_checks(checks))
    asyncio.run(deadline_checks(checks));failure_frame_checks(checks)
    asyncio.run(feed_retention_checks(checks))
    command=[sys.executable,str(ROOT/'scripts/run_checkpoint_g_load.py'),'--rooms','4','--players','25',
        '--duration','180','--workload-profile',REALISTIC,'--describe-workload']
    result=subprocess.run(command,cwd=ROOT,capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    cli=json.loads(result.stdout);assert cli['rate']==4 and cli['burst']==0 and cli['workload']['profile']==REALISTIC
    checks.append('actual CLI describes derived workload without DB environment or service startup')
    bad=subprocess.run(command+['--rate','5'],cwd=ROOT,capture_output=True,text=True)
    assert bad.returncode==2 and 'not --rate/--burst' in bad.stderr
    checks.append('actual CLI rejects an explicitly mislabeled realistic rate before starting services')
    from run_checkpoint_g_load import provenance
    report={'result':'pass','checks':checks,'stage_manifests':stages,'provenance':provenance(True),
        'test_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'limits':['Planner/executor and actual Workload dispatch tested with controlled transport; no DB/browser/load capacity claim.',
            'Live proof/smoke and generator admission must renew before a realistic capacity cohort. Historical stress reports remain unchanged.']}
    with args.report.open('x') as f:json.dump(report,f,indent=2);f.write('\n')
    print(json.dumps({'result':'pass','checks':len(checks)}))


if __name__=='__main__':main()
