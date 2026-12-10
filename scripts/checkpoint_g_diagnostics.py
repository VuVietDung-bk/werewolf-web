"""Local load-fixture instrumentation, never a production entrypoint.

Only route templates, table names, timings and counters are retained. No request
body, query string, SQL text, parameters, credentials or cookie is recorded.
"""
import asyncio
from collections import Counter
from contextvars import ContextVar
import hashlib
import json
import math
import os
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

MAX_RETAINED_SAMPLES = 1_000_000


class Measurements:
    def __init__(self):
        self.count = 0; self.total = 0.; self.maximum = 0.; self.samples = []

    def add(self, value):
        self.count += 1; self.total += value; self.maximum = max(self.maximum, value)
        if len(self.samples) < MAX_RETAINED_SAMPLES: self.samples.append(value)

    def report(self, unit='ms', *, include_samples=False):
        from load_checkpoint_g import stats
        summary = stats(self.samples)
        if unit == 'count': summary = {key.removesuffix('_ms'): value for key, value in summary.items()}
        return {**summary, 'n': self.count, 'sampled': len(self.samples), 'unit': unit,
                'retention_limit': MAX_RETAINED_SAMPLES, 'truncated': self.count > len(self.samples),
                'total': round(self.total, 3), 'maximum': round(self.maximum, 3),
                **({'raw_samples':self.samples} if include_samples else {})}


class PoolTrace:
    """Fixture-only instrumentation of the installed SQLAlchemy queue pool.

    Queue.get timing includes scheduling after wakeup. Hold time includes reset,
    commit/rollback and non-SQL work; its remainder is not automatically idle time.
    """
    def __init__(self, engine, current):
        from sqlalchemy import event
        self.pool=pool=engine.pool;self.current=current;self.clock=time.monotonic
        self.metrics={name:Measurements() for name in ('acquire_core','checkout_total','blocked_queue_get',
            'physical_connect','hold','hold_sql','hold_non_sql')}
        self.holds={};self.waiting=0;self.peak_waiting=0;self.peak_holds=0;self.errors=Counter()
        self.snapshots=[];self.started=self.clock();self.groups={}
        old_core,old_checkout,old_queue,old_creator=pool._do_get,pool.connect,pool._pool.get,pool._invoke_creator

        def metric(name,elapsed):
            self.metrics[name].add(elapsed)
            request=current.get()
            if request is not None:
                field={'acquire_core':'pool_ms','checkout_total':'pool_checkout_ms',
                       'blocked_queue_get':'pool_queue_ms','physical_connect':'pool_connect_ms'}.get(name)
                if field:request[field]+=elapsed

        def core():
            began=self.clock()
            try:return old_core()
            finally:metric('acquire_core',(self.clock()-began)*1000)

        def checkout(*args,**kwargs):
            began=self.clock()
            try:return old_checkout(*args,**kwargs)
            finally:metric('checkout_total',(self.clock()-began)*1000)

        def queue_get(block=True,timeout=None):
            blocked=block and pool._pool.empty();began=self.clock()
            if blocked:
                self.waiting+=1;self.peak_waiting=max(self.peak_waiting,self.waiting)
            try:return old_queue(block,timeout)
            except BaseException as error:
                if blocked:self.errors['queue:'+type(error).__name__]+=1
                raise
            finally:
                if blocked:
                    self.waiting-=1;metric('blocked_queue_get',(self.clock()-began)*1000)

        def creator(*args,**kwargs):
            began=self.clock()
            try:return old_creator(*args,**kwargs)
            except BaseException as error:
                self.errors['connect:'+type(error).__name__]+=1;raise
            finally:metric('physical_connect',(self.clock()-began)*1000)

        pool._do_get=core;pool.connect=checkout;pool._pool.get=queue_get;pool._invoke_creator=creator

        @event.listens_for(engine,'checkout')
        def checked_out(connection,record,proxy):
            hold={'began':self.clock(),'sql_ms':0.,'queries':0,'owner':current.get()}
            self.holds[id(record)]=hold;record.info['_g5_hold']=hold
            self.peak_holds=max(self.peak_holds,len(self.holds))

        @event.listens_for(engine,'checkin')
        def checked_in(connection,record):
            hold=self.holds.pop(id(record),None);record.info.pop('_g5_hold',None)
            if hold is None:return
            duration=(self.clock()-hold['began'])*1000;non_sql=max(0,duration-hold['sql_ms'])
            for name,value in (('hold',duration),('hold_sql',hold['sql_ms']),('hold_non_sql',non_sql)):
                self.metrics[name].add(value)
            owner=hold['owner']
            group=owner['group'] if owner is not None else 'background/no HTTP context'
            key=group() if callable(group) else group
            row=self.groups.setdefault(key,{name:Measurements() for name in ('hold','sql','non_sql','queries')})
            for name,value in (('hold',duration),('sql',hold['sql_ms']),('non_sql',non_sql),('queries',hold['queries'])):
                row[name].add(value)

    def add_sql(self,connection,elapsed):
        hold=connection.info.get('_g5_hold')
        if hold is not None:hold['sql_ms']+=elapsed;hold['queries']+=1

    def sample(self,phase):
        if len(self.snapshots)>=5000:return
        self.snapshots.append({'seconds':round(self.clock()-self.started,3),'phase':phase,
            'checked_out':len(self.holds),'waiting':self.waiting,'sqlalchemy_checked_out':self.pool.checkedout(),
            'queue_available':self.pool._pool.qsize(),'overflow':self.pool.overflow()})

    def report(self, *, include_samples=False):
        return {'metrics':{name:metric.report(include_samples=include_samples) for name,metric in self.metrics.items()},
            'by_route':{key:{name:metric.report('count' if name=='queries' else 'ms', include_samples=include_samples) for name,metric in row.items()}
                        for key,row in sorted(self.groups.items())},
            'peak_checked_out':self.peak_holds,'peak_waiting':self.peak_waiting,
            'checked_out_at_snapshot':len(self.holds),'waiting_at_snapshot':self.waiting,
            'errors':dict(self.errors),'samples':self.snapshots,
            'limits':['Uses private queue/creator methods of the installed SQLAlchemy; validate the fixture self-check after upgrades.',
                'Blocked queue.get includes event-loop scheduling after wakeup, not DB execution or physical connection creation.',
                'Checkout total includes acquisition, initializers/pre-ping/reconnect and checkout callbacks.',
                'Hold is checkout event to checkin event; non-SQL remainder includes commit/rollback/reset and application scheduling.',
                'Hold SQL counts successful cursor events; failed/cancelled operations may remain in the other-time remainder.',
                'Physical connect is driver connection establishment and may also occur during reconnect after acquisition.',
                'Pool samples use API profiler start as origin; phase comes from latest tagged protocol HTTP request.']}


def profiled_app():
    token = os.environ.get('CHECKPOINT_G_LOAD_RUN_ID', '')
    parsed = urlsplit(os.environ.get('DATABASE_URL', ''))
    output = Path(os.environ.get('CHECKPOINT_G_PROFILE_OUTPUT', ''))
    if (not re.fullmatch('[0-9a-f]{12}', token) or parsed.hostname not in ('127.0.0.1', 'localhost')
            or parsed.port != 55432 or parsed.path != '/ma_soi_load_g_' + token
            or output.parent.parent != Path('/tmp') or not output.parent.name.startswith('ma-soi-g-load-')
            or output.name != 'api-profile.json'):
        raise RuntimeError('Profiler only runs in the owned checkpoint-G fixture')
    output=output.with_name('api-profile-'+str(os.getpid())+'.json')
    if output.exists():raise RuntimeError('Worker profile already exists')
    from sqlalchemy import event
    from app.db.session import session_factory
    from app.main import app

    current = ContextVar('g5_request', default=None)
    engine = session_factory().kw['bind'].sync_engine
    sql_rows = {}; routes = {}; errors = Counter(); sql_error_context=Counter(); lag = Measurements(); duplicates={};rpc_triggers=Counter()
    clock = time.monotonic
    pool_trace=PoolTrace(engine,current);latest_phase='setup'

    @event.listens_for(engine, 'before_cursor_execute')
    def before_sql(connection, cursor, statement, parameters, context, executemany):
        context._g5_start = clock()

    @event.listens_for(engine, 'after_cursor_execute')
    def after_sql(connection, cursor, statement, parameters, context, executemany):
        elapsed = (clock() - context._g5_start) * 1000
        fingerprint = hashlib.sha256(statement.encode()).hexdigest()[:16]
        if fingerprint not in sql_rows:
            sql_rows[fingerprint] = {'operation': statement.lstrip().split(None, 1)[0].upper(),
                'tables': sorted(set(re.findall(r'\b(?:FROM|JOIN|UPDATE|INTO)\s+([a-z_][a-z_0-9]*)', statement, re.I))),
                'timing': Measurements()}
        sql_rows[fingerprint]['timing'].add(elapsed)
        pool_trace.add_sql(connection,elapsed)
        request = current.get()
        if request is not None:
            request['sql_count'] += 1; request['sql_ms'] += elapsed
            request['fingerprints'][fingerprint]+=1

    @event.listens_for(engine, 'handle_error')
    def sql_error(context):
        errors['sql'] += 1
        request=current.get();owner=request['group'] if request else 'background/no HTTP context'
        owner=owner() if callable(owner) else owner
        original=context.original_exception
        state=getattr(original,'sqlstate',None)
        state=state if isinstance(state,str) and re.fullmatch('[A-Z0-9]{5}',state) else None
        # No SQL text/parameters or free-form exception message are retained.
        sql_error_context[(type(original).__name__,state,owner)]+=1

    class Profile:
        def __init__(self): self.task = None

        async def monitor(self):
            tick=0
            while True:
                began = clock()
                await asyncio.sleep(.05)
                lag.add(max(0, (clock() - began - .05) * 1000))
                tick+=1
                if tick%5==0:pool_trace.sample(latest_phase)

        def save(self):
            top = sorted(sql_rows.items(), key=lambda row: row[1]['timing'].total, reverse=True)
            with output.open('x') as sink:sink.write(json.dumps({'pid':os.getpid(),'worker':os.environ.get('CHECKPOINT_G_WORKER_LABEL','api'),
                'started_monotonic':pool_trace.started,'http': {key: {name: metric.report('count' if name == 'sql_count' else 'ms', include_samples=True) for name, metric in row.items()}
                for key, row in sorted(routes.items())}, 'sql': [{'fingerprint': fingerprint,
                'operation': row['operation'], 'tables': row['tables'], **row['timing'].report(include_samples=True)}
                for fingerprint, row in top], 'pool_acquire': pool_trace.metrics['acquire_core'].report(include_samples=True),
                'pool_trace':pool_trace.report(include_samples=True),'duplicate_sql':duplicates,'rpc_triggers':dict(rpc_triggers),
                'event_loop_lag': lag.report(include_samples=True),
                'errors': dict(errors),
                'sql_error_context':[{'exception_type':key[0],'sqlstate':key[1],'owner':key[2],'count':value}
                    for key,value in sql_error_context.items()],
                'limits': ['SQL timing includes DB round trip and event-loop resumption, not PostgreSQL CPU alone.',
                    'Pool acquisition includes creation of new connections; it is not exclusively queue wait.',
                    'Overlapping request SQL totals are not a process utilization percentage.',
                    f'At most the first {MAX_RETAINED_SAMPLES} samples per metric are retained; totals/count/max include all.']}, indent=2) + '\n')

        async def __call__(self, scope, receive, send):
            nonlocal latest_phase
            if scope['type'] == 'lifespan':
                async def lifecycle(message):
                    if message['type'] == 'lifespan.startup.complete': self.task = asyncio.create_task(self.monitor())
                    if message['type'] == 'lifespan.shutdown.complete':
                        if self.task:
                            self.task.cancel(); await asyncio.gather(self.task, return_exceptions=True)
                        self.save()
                    await send(message)
                return await app(scope, receive, lifecycle)
            if scope['type'] != 'http': return await app(scope, receive, send)
            began = clock(); headers = dict(scope.get('headers', []))
            phase = headers.get(b'x-g5-phase', b'unknown').decode('ascii', errors='replace')
            if phase not in ('setup', 'controls', 'steady_burst', 'steady', 'burst', 'drain', 'recovery', 'privacy', 'audit', 'reconcile', 'browser_report'): phase='unknown'
            if phase!='unknown':latest_phase=phase
            kind=headers.get(b'x-g5-channel-kind',b'none').decode('ascii',errors='replace')
            if kind not in ('common','team','moderator_dm','vote','announcement'):kind='none'
            request = {'sql_count': 0, 'sql_ms': 0., 'pool_ms': 0.,'pool_checkout_ms':0.,'pool_queue_ms':0.,'pool_connect_ms':0.,
                       'fingerprints':Counter(),'group':lambda:f'{phase} {scope["method"]} {getattr(scope.get("route"),"path","unmatched")} [{kind}]'}
            context_token = current.set(request)
            try: return await app(scope, receive, send)
            finally:
                elapsed = (clock() - began) * 1000; current.reset(context_token)
                route = getattr(scope.get('route'), 'path', 'unmatched')
                kind = headers.get(b'x-g5-channel-kind', b'none').decode('ascii', errors='replace')
                # Only fixture labels are accepted; never retain arbitrary input.
                if phase not in ('setup', 'controls', 'steady_burst', 'steady', 'burst', 'drain', 'recovery', 'privacy', 'audit', 'reconcile', 'browser_report'): phase = 'unknown'
                if kind not in ('common', 'team', 'moderator_dm', 'vote', 'announcement'): kind = 'none'
                key = f'{phase} {scope["method"]} {route} [{kind}]'
                request['group']=key
                row = routes.setdefault(key, {name: Measurements() for name in
                    ('service', 'dispatch', 'sql_count', 'sql_ms', 'pool_ms','pool_checkout_ms','pool_queue_ms','pool_connect_ms')})
                row['service'].add(elapsed)
                for name in ('sql_count', 'sql_ms', 'pool_ms','pool_checkout_ms','pool_queue_ms','pool_connect_ms'): row[name].add(request[name])
                for fingerprint,count in request['fingerprints'].items():
                    if count<=1:continue
                    item=duplicates.setdefault(key,{}).setdefault(fingerprint,{'requests':0,'extra_calls':0,'max_calls_per_request':0})
                    item['requests']+=1;item['extra_calls']+=count-1;item['max_calls_per_request']=max(item['max_calls_per_request'],count)
                trigger=headers.get(b'x-g5-trigger',b'untagged').decode('ascii',errors='replace')
                if not set(trigger.split('+'))<= {'ws_channels','read_ack','poll','selection','initial','unknown'}:trigger='untagged'
                rpc_triggers[f'{key} trigger={trigger}']+=1
                try:
                    sent = float(headers.get(b'x-g5-client-sent', b'nan'))
                    delay = (began - sent) * 1000
                    if math.isfinite(delay) and 0 <= delay < 60000: row['dispatch'].add(delay)
                except ValueError: pass

    return Profile()


def owned_app():
    token=os.environ.get('CHECKPOINT_G_LOAD_RUN_ID','');parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    directory=Path(os.environ.get('CHECKPOINT_G_OWNED_DIR',''))
    if (not re.fullmatch('[0-9a-f]{12}',token) or parsed.hostname not in ('localhost','127.0.0.1')
        or parsed.port!=55432 or parsed.path!='/ma_soi_load_g_'+token
        or directory.parent!=Path('/tmp') or not directory.name.startswith('ma-soi-g-load-')):
        raise RuntimeError('Worker identity is restricted to an owned local fixture')
    if os.environ.get('CHECKPOINT_G_PROFILE_OUTPUT'):
        target=profiled_app()
    else:
        from app.main import app
        target=app
    async def tagged(scope,receive,send):
        async def output(message):
            if message['type'] in ('http.response.start','websocket.accept'):
                message={**message,'headers':[*message.get('headers',[]),
                    (b'x-checkpoint-worker-pid',str(os.getpid()).encode('ascii'))]}
            await send(message)
        await target(scope,receive,output)
    return tagged


def process_sample(pid):
    try:
        parts = Path(f'/proc/{pid}/stat').read_text().rpartition(')')[2].split()
        return {'cpu_seconds': (int(parts[11]) + int(parts[12])) / os.sysconf('SC_CLK_TCK'),
                'rss_bytes': int(parts[21]) * os.sysconf('SC_PAGE_SIZE'),
                'open_fds': len(os.listdir(f'/proc/{pid}/fd')),
                'parent_pid':int(parts[1]),'start_time_ticks':int(parts[19])}
    except (OSError, ValueError, IndexError): return None


async def sample_resources(database_url, processes, phase, stop, reference_start=None):
    """Sample only the owned DB's backends and explicit API/worker/runner PIDs."""
    import psycopg
    began = time.monotonic() if reference_start is None else reference_start; samples = [];cost_errors=[]
    started_boottime = time.clock_gettime(time.CLOCK_BOOTTIME)
    url = database_url.replace('postgresql+psycopg://', 'postgresql://', 1)
    async with await psycopg.AsyncConnection.connect(url, autocommit=True) as db:
        async def db_stats():
            result = await db.execute('SELECT xact_commit,xact_rollback,blks_read,blks_hit,tup_returned,tup_fetched '
                'FROM pg_stat_database WHERE datname=current_database()')
            return list(await result.fetchone())
        before = await db_stats()
        while not stop.is_set():
            result = await db.execute("SELECT pid,state,wait_event_type,wait_event FROM pg_stat_activity "
                "WHERE datname=current_database() AND pid<>pg_backend_pid()")
            rows = await result.fetchall(); waits = Counter()
            for _, state, wait_type, wait in rows:
                waits[f'{state or "unknown"}:{wait_type or "none"}:{wait or "none"}'] += 1
            pending = await db.execute('SELECT count(*) FROM outbox WHERE published_at IS NULL')
            from checkpoint_g_cost import postgres_family
            points = {name: process_sample(pid) for name, pid in processes.items()}
            try:
                family = postgres_family(processes['postgres'],points['postgres'],process_sample) if 'postgres' in processes else {}
            except (OSError,ValueError,AssertionError) as error:
                cost_errors.append({'type':type(error).__name__,'phase':phase()})
                family = {str(processes['postgres']):points['postgres']} if 'postgres' in processes else {}
            backend_points = {str(pid):family.get(str(pid)) for pid,*_ in rows} if family else {str(pid):process_sample(pid) for pid,*_ in rows}
            samples.append({'seconds': round(time.monotonic() - began, 3), 'phase': phase(),
                'processes': points,'postgres_processes':family,
                'database_backends': len(rows), 'wait_states': dict(waits),
                'postgres_backend_processes':backend_points,
                'postgres_backend_rss_sum_bytes': sum((p or {}).get('rss_bytes', 0) for p in backend_points.values()),
                'pending_outbox': (await pending.fetchone())[0]})
            try: await asyncio.wait_for(stop.wait(), .5)
            except asyncio.TimeoutError: pass
        after = await db_stats()
    from checkpoint_g_cost import POLICY
    return {'interval_seconds': .5, 'samples': samples,'cost_policy':POLICY,'cost_errors':cost_errors,
        'sampler_started_boottime':started_boottime,
        'clock_reference':'runner phase origin' if reference_start is not None else 'sampler start',
        'pg_stat_database_delta': dict(zip(('xact_commit', 'xact_rollback', 'blks_read', 'blks_hit', 'tup_returned', 'tup_fetched'),
                                        [right - left for left, right in zip(before, after)])),
        'limits': ['PG statistics include fixture setup and the monitor itself; collector updates can lag.',
                   'Backend RSS sum double-counts shared pages; it is not unique PostgreSQL RAM.',
                   'Wait-state sampling can miss short lock/IO waits. CPU fields are cumulative per process.']}
