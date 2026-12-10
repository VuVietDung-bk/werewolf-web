"""Own a disposable PostgreSQL DB, Redis, API and worker for G.5 protocol smoke.

Requires the dedicated PostgreSQL test cluster on localhost:55432; never uses an
existing API or Redis instance. Dependencies and Redis image must already exist.
"""
import argparse
import asyncio
import base64
from datetime import datetime
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import platform
import signal
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
import psycopg
from psycopg import sql
import redis

ROOT = Path(__file__).resolve().parents[1]
PYTHON = str(ROOT / '.venv/bin/python')
IMAGE = 'redis:8.0-alpine'
API = 'http://127.0.0.1:8028'
REDIS = 'redis://127.0.0.1:56380/0'
WEB = 'http://127.0.0.1:4178'


def file_fingerprint(files):
    digest=hashlib.sha256()
    for file in sorted(files):
        digest.update(str(file.relative_to(ROOT)).encode());digest.update(file.read_bytes())
    return digest.hexdigest()


def failure_frames(error):
    """Bounded source locations only: no exception text, source or local values."""
    rows = []
    trace = error.__traceback__
    while trace is not None:
        code = trace.tb_frame.f_code
        path = Path(code.co_filename)
        label = str(path.relative_to(ROOT)) if path.is_absolute() and path.is_relative_to(ROOT) else '<external>'
        rows.append({'file': label, 'line': trace.tb_lineno, 'function': code.co_name})
        trace = trace.tb_next
    return rows[-32:]


def provenance(browser):
    limits={}
    for path in ('/sys/fs/cgroup/cpu.max','/sys/fs/cgroup/memory.max',
                 '/sys/fs/cgroup/cpu/cpu.cfs_quota_us','/sys/fs/cgroup/cpu/cpu.cfs_period_us',
                 '/sys/fs/cgroup/memory/memory.limit_in_bytes'):
        try:limits[path]=Path(path).read_text().strip()
        except OSError:pass
    scripts=[ROOT/'scripts'/name for name in ('run_checkpoint_g_load.py','load_checkpoint_g.py',
        'checkpoint_g_diagnostics.py','checkpoint_g_browser.py','checkpoint_g_runner.py',
        'checkpoint_g_http_transport.py','checkpoint_g_http_worker.py',
        'check_connection_budget.py','checkpoint_g_server.py','checkpoint_g_profiles.py','checkpoint_g_participation.py','checkpoint_g_proxy.py',
        'checkpoint_g_workload.py','checkpoint_g_shutdown.py','checkpoint_g_cost.py','checkpoint_g_policy.py')]
    scripts.append(ROOT/'frontend/src/components/chat/metadataPolicy.json')
    scripts.append(ROOT/'backend/pyproject.toml')
    dependencies={}
    for name in ('SQLAlchemy','psycopg','fastapi','uvicorn','httpx','httpcore','websockets','playwright','anyio','sniffio','uvloop'):
        try:dependencies[name]=version(name)
        except PackageNotFoundError:dependencies[name]=None
    result={'backend_source_sha256':file_fingerprint((ROOT/'backend/app').rglob('*.py')),
        'runner_source_sha256':file_fingerprint(scripts),'python':platform.python_version(),
        'dependencies':dependencies,
        'cpu_affinity_count':len(os.sched_getaffinity(0)),'configured_cgroup_limits':limits}
    if browser:
        assets=[file for file in (ROOT/'frontend/dist').rglob('*') if file.is_file()]
        result['frontend_build_sha256']=file_fingerprint(assets)
        result['frontend_asset_count']=len(assets)
        result['node_version']=subprocess.run(['node','--version'],capture_output=True,text=True,check=True).stdout.strip()
    return result


def docker(*args):
    result = subprocess.run(['docker', *args], capture_output=True, text=True, timeout=30)
    if result.returncode: raise RuntimeError(f'Docker {args[0]} failed: {result.stderr[-500:]}')
    return result.stdout.strip()


class Services:
    def __init__(self, env, run_id, *, api_pool=None, outbox_pool=None, api_workers=1, api_routing="shared", nginx_bin=None, websocket_routing="round-robin"):
        sys.path.insert(0,str(ROOT/'backend'))
        from app.db.pool_config import PoolSettings
        from checkpoint_g_policy import WS_ROUTING
        if websocket_routing not in WS_ROUTING or (websocket_routing=='room-hash' and api_routing!='nginx'):
            raise ValueError('Invalid owned WebSocket routing policy')
        self.websocket_routing=websocket_routing
        self.api_pool = api_pool or PoolSettings.from_env(env)
        self.outbox_pool = outbox_pool or PoolSettings.from_env(env)
        if api_workers not in (1,2,4,8,10,16):raise ValueError("Only one/two/four/eight/ten/sixteen owned API workers are supported")
        self.api_workers = api_workers; self.control_urls = []; self.shared_listener = None; self.launch_counts = {}
        self.env = env; self.name = 'ma-soi-g-load-' + run_id
        self.logs = Path(tempfile.mkdtemp(prefix='ma-soi-g-load-'))
        self.env.update(CHECKPOINT_G_LOAD_RUN_ID=run_id,CHECKPOINT_G_OWNED_DIR=str(self.logs))
        self.processes = {}; self.files = []; self.redis_created = False
        self.shutdown_report = {}; self.api_shutdown_markers = {}
        self.image_id = None
        self.api_routing=api_routing;self.proxy=None
        if api_routing=='nginx':
            from checkpoint_g_proxy import OwnedProxy
            self.proxy=OwnedProxy(nginx_bin,api_workers,websocket_routing=websocket_routing)
        elif api_routing!='shared':raise ValueError('Unknown API routing')
        self.api_url='http://127.0.0.1:8029' if self.proxy else API

    def launch(self, name, argv, *, pool=None, pass_fds=(), extra_env=None):
        if name in self.processes and self.processes[name].poll() is None:raise RuntimeError('Owned process is already running')
        self.launch_counts[name]=self.launch_counts.get(name,0)+1
        suffix='' if self.launch_counts[name]==1 else '-'+str(self.launch_counts[name])
        log = (self.logs / (name + suffix + '.log')).open('x'); self.files.append(log)
        launch_env = {**self.env, **(pool.environment() if pool else {}), **(extra_env or {})}
        if name == 'api' or name.startswith('api_'):
            # This launcher budgets and samples one server PID. Ambient Uvicorn
            # worker/reload settings must not silently start unsampled children.
            launch_env.update(WEB_CONCURRENCY='1', UVICORN_WORKERS='1', UVICORN_RELOAD='false')
        self.processes[name] = subprocess.Popen(argv, cwd=ROOT, env=launch_env, pass_fds=pass_fds,
            stdout=log, stderr=log, start_new_session=True)

    def start(self):
        self.image_id = docker('image', 'inspect', '--format', '{{.Id}}', IMAGE)
        docker('create', '--pull=never', '--name', self.name, '--label', 'ma-soi-test=checkpoint-g-load',
            '-p', '127.0.0.1:56380:6379', IMAGE, 'redis-server', '--save', '', '--appendonly', 'no')
        self.redis_created = True; docker('start', self.name)
        self.shared_listener=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        self.shared_listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        self.shared_listener.bind(('127.0.0.1',8028));self.shared_listener.listen(2048)
        self.shared_listener.setblocking(False)
        for index in range(1,self.api_workers+1):
            self.control_urls.append('http://127.0.0.1:'+str(8030+index))
            self.launch_api(index)
        self.launch('worker', [PYTHON, '-m', 'app.outbox_worker'], pool=self.outbox_pool)
        if self.proxy:
            log=(self.logs/'edge.log').open('x');self.files.append(log)
            self.processes['edge']=subprocess.Popen(self.proxy.argv(),stdout=log,stderr=log,**self.proxy.launch_kwargs())
        if self.env.get('CHECKPOINT_G_BROWSER') == '1':
            self.launch('preview', ['npm','run','preview','--prefix','frontend','--','--host','127.0.0.1',
                                    '--port','4178','--strictPort'])
        with redis.Redis.from_url(REDIS, socket_connect_timeout=1, socket_timeout=1) as cache:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if any(process.poll() is not None for process in self.processes.values()):
                    raise RuntimeError('Owned service exited during startup; inspect its local log')
                try:
                    ready = all(httpx.get(url + '/api/health/live', timeout=1, trust_env=False).status_code == 200
                                for url in self.control_urls)
                    web_ready = self.env.get('CHECKPOINT_G_BROWSER') != '1' or httpx.get(WEB, timeout=1, trust_env=False).status_code == 200
                    edge_ready=not self.proxy or httpx.get(self.api_url+'/api/health/live',timeout=1,trust_env=False).status_code==200
                    if ready and edge_ready and web_ready and cache.get('ma-soi:outbox-worker-heartbeat'):
                        if self.proxy:self.proxy.verify_process(self.processes['edge'].pid)
                        return
                except (httpx.HTTPError, redis.RedisError): pass
                time.sleep(.1)
        raise RuntimeError('Owned services did not become ready')

    def launch_api(self,index):
        if not 1<=index<=self.api_workers or self.shared_listener is None:
            raise ValueError('Unexpected owned worker')
        control=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        try:
            control.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            control.bind(('127.0.0.1',8030+index));control.listen(2048);control.setblocking(False)
            name='api' if index==1 else 'api_'+str(index)
            self.launch(name,[PYTHON,'scripts/checkpoint_g_server.py','--shared-fd',str(self.shared_listener.fileno()),
                '--control-fd',str(control.fileno()),'--index',str(index)],pool=self.api_pool,
                pass_fds=(self.shared_listener.fileno(),control.fileno()),extra_env={'CHECKPOINT_G_WORKER_LABEL':name})
        finally:control.close()

    def stop_api(self,index,*,hard=False):
        name='api' if index==1 else 'api_'+str(index);process=self.processes[name]
        if process.poll() is None:
            os.killpg(process.pid,signal.SIGKILL if hard else signal.SIGTERM)
            process.wait(timeout=6)

    def close(self):
        from checkpoint_g_shutdown import API_GRACE_SECONDS, OTHER_GRACE_SECONDS, read_api_shutdown, stop_processes
        apis = {name: process for name, process in self.processes.items() if name == 'api' or name.startswith('api_')}
        others = {name: process for name, process in self.processes.items() if name not in apis}
        # Leave Redis/outbox available while API WebSocket/background tasks drain.
        try:
            self.shutdown_report['api'] = stop_processes(apis, API_GRACE_SECONDS)
            self.api_shutdown_markers = read_api_shutdown(self.logs, apis)
        finally:
            try:
                self.shutdown_report['other'] = stop_processes(others, OTHER_GRACE_SECONDS)
            finally:
                if self.shared_listener is not None:
                    self.shared_listener.close();self.shared_listener=None
                try:
                    if self.redis_created: docker('rm', '-f', self.name)
                finally:
                    for file in self.files: file.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rooms', type=int, default=2)
    parser.add_argument('--players', type=int, default=6)
    parser.add_argument('--duration', type=float, default=12)
    parser.add_argument('--workload-profile', choices=('realistic-v1','stress-v1'), default=None,
                        help='Default realistic-v1; legacy explicit --rate/--burst select stress-v1')
    parser.add_argument('--chat-interval-seconds', type=int, choices=(20,25,30), default=25,
                        help='One message per player per interval, staggered across rooms; realistic-v1 only')
    parser.add_argument('--rate', type=float, default=None, help='Explicit aggregate chat/s for stress-v1 only')
    parser.add_argument('--burst', type=int, default=None, help='Explicit injected host burst for stress-v1 only')
    parser.add_argument('--describe-workload', action='store_true', help='Print the derived activity contract without starting services')
    parser.add_argument('--page-size', type=int, choices=(2, 30, 50), default=None,
                        help='Timeline changes page size; recovery stays at 2 to test pagination')
    parser.add_argument('--diagnostics', action='store_true', help='Fixture-only HTTP/SQL/pool/loop and resource measurements')
    parser.add_argument('--resource-sampling', action='store_true', help='Parent CPU/RSS/DB sampler without installing the API profiler')
    parser.add_argument('--ui-workload', action='store_true', help='Selected channel, sidebar refresh/read ACK and separate phases')
    parser.add_argument('--metadata-mode', choices=('paired','snapshot'), default='snapshot',
                        help='UI metadata model: historical paired calls or SQL.2 snapshot/read-state coalescing')
    parser.add_argument('--browser-samples', type=int, choices=(0,2), default=0,
                        help='Extra desktop/mobile Chromium samples, requires --ui-workload')
    parser.add_argument('--report', type=Path, default=ROOT / 'docs/checkpoint-g/load-smoke-results.json')
    for prefix in ('api','outbox','runner'):
        parser.add_argument('--'+prefix+'-pool-size',type=int,default=10)
        parser.add_argument('--'+prefix+'-pool-overflow',type=int,default=10)
    parser.add_argument('--api-workers',type=int,choices=(1,2,4,8,10,16),default=1)
    parser.add_argument('--http-client-pools',type=int,choices=(1,4,20),default=1,
                        help='Actor-stable runner HTTP pools sharing the explicitly declared aggregate HTTP budget')
    parser.add_argument('--http-max-connections',type=int,default=200,
                        help='Runner HTTP ceiling, not DB connections; default200, <=4000 and divisible by pool count')
    parser.add_argument('--http-max-keepalive-connections',type=int,default=100,
                        help='Runner idle HTTP ceiling; default100, <=maximum and divisible by pool count')
    parser.add_argument('--http-transport-processes',type=int,choices=(0,1,2,4,8),default=0,
                        help='HTTP-only child processes;0 keeps native transport, no additional DB engine')
    parser.add_argument('--http-actor-routing',choices=('uuid-modulo','balanced'),default='uuid-modulo',
                        help='Fixture-only fixed actor-to-shard map; balanced sorts UUIDs once, no seed reroll')
    parser.add_argument('--worker-ws-policy',choices=('all','observed'),default='all')
    parser.add_argument('--worker-ws-proof',type=Path,help='Matching pinned all-PID fault report required for observed WS allocation')
    parser.add_argument('--pool-timeout',type=float,default=30)
    from checkpoint_g_proxy import add_proxy_arguments,validate_proxy_arguments
    add_proxy_arguments(parser)
    from checkpoint_g_policy import add_runner_loop_argument,validate_runner_loop_argument,run_parent
    add_runner_loop_argument(parser)
    args = parser.parse_args()
    validate_runner_loop_argument(parser,args)
    from checkpoint_g_workload import configure_workload
    try: configure_workload(args)
    except ValueError as error: parser.error(str(error))
    if args.http_transport_processes>args.http_client_pools:
        parser.error('HTTP transport processes cannot exceed the global HTTP pool count')
    from checkpoint_g_runner import http_pool_budget
    try:
        http_pool_budget(args.http_client_pools,args.http_max_connections,args.http_max_keepalive_connections)
        if args.http_max_connections>4000:
            raise ValueError('Runner HTTP connection ceiling must not exceed4000')
    except ValueError as error:parser.error(str(error))
    validate_proxy_arguments(parser,args)
    args.api_url='http://127.0.0.1:8029' if args.api_routing=='nginx' else API
    if args.worker_ws_policy=='observed' and (args.api_workers not in (4,8,10,16) or args.browser_samples!=2 or args.worker_ws_proof is None):
        parser.error('Observed WebSocket allocation requires four/eight/ten/sixteen workers, two browser samples and pinned proof')
    if args.worker_ws_policy=='all' and args.worker_ws_proof is not None:
        parser.error('Pinned proof is only used with observed WebSocket allocation')
    sys.path.insert(0,str(ROOT/'backend'))
    from app.db.pool_config import PoolSettings
    from check_connection_budget import inspect_limits,plan
    try:
        pools={prefix:PoolSettings(getattr(args,prefix+'_pool_size'),getattr(args,prefix+'_pool_overflow'),args.pool_timeout)
            for prefix in ('api','outbox','runner')}
    except ValueError as error:parser.error(str(error))
    max_players = 30 if args.workload_profile == 'realistic-v1' else 25
    if not (2 <= args.rooms <= 20 and 4 <= args.players <= max_players and args.rooms*args.players <= 500 and 2 <= args.duration <= 600
            and 0 < args.rate <= min(25, args.rooms * args.players / 4) and 0 <= args.burst <= 50):
        parser.error('Bounded workload: 2–20 rooms, <=500 players (4–30/room realistic,4–25 stress), 2–600s, rate <=25 and <=actors/4, stress burst <=50')
    if args.browser_samples and not args.ui_workload: parser.error('--browser-samples requires --ui-workload')
    if args.ui_workload and (args.duration < 6 or round(args.duration*args.rate) < args.rooms*2):
        parser.error('UI workload needs >=6 seconds and >=2 background messages per room')
    if args.describe_workload:
        print(json.dumps({'workload':args.activity_manifest,
            'rate':args.rate,'burst':args.burst,'selected_channel_mode':args.ui_workload,
            'api_workers':args.api_workers,'api_pool':pools['api'].report(),
            'api_routing':args.api_routing,'websocket_routing':args.websocket_routing,
            'runner_event_loop':args.runner_event_loop,
            'http_pool':{'count':args.http_client_pools,'max_connections':args.http_max_connections,
                'max_keepalive_connections':args.http_max_keepalive_connections,
                'max_connections_each':args.http_max_connections//args.http_client_pools,
                'max_keepalive_connections_each':args.http_max_keepalive_connections//args.http_client_pools},
            'limits':['Description only; no service/DB/load started and no capacity claim.']},indent=2))
        return
    if args.report.exists():parser.error('Report already exists; choose a new --report path to preserve baseline evidence')
    parsed = urlsplit(os.environ.get('DATABASE_URL', ''))
    if (parsed.scheme != 'postgresql+psycopg' or parsed.hostname not in ('127.0.0.1', 'localhost')
            or parsed.port != 55432 or parsed.path != '/ma_soi_ux2' or parsed.query or parsed.fragment):
        parser.error('Use only disposable ma_soi_ux2 at localhost:55432 with postgresql+psycopg')
    for port in (8028,*([8029] if args.api_routing=='nginx' else []),56380,*(8031+i for i in range(args.api_workers)),*([4178] if args.browser_samples else [])):
        with socket.socket() as probe:
            probe.settimeout(.3)
            if probe.connect_ex(('127.0.0.1', port)) == 0:
                parser.error(f'Port {port} in use; refusing to reuse an existing service')
    run_id = uuid4().hex[:12]; name = 'ma_soi_load_g_' + run_id
    admin_url = urlunsplit(parsed._replace(scheme='postgresql', path='/postgres'))
    db_url = urlunsplit(parsed._replace(path='/' + name))
    # Keep the load generator and server on the same cursor key across reconnects.
    env = {**os.environ, 'APP_ENV': 'local', 'APP_ORIGINS': 'http://localhost:5173',
        'DATABASE_URL': db_url, 'REDIS_URL': REDIS, 'PYTHONPATH': str(ROOT / 'backend'),
        'ENABLE_DEMO_MODE': '0', 'CHECKPOINT_G_LOAD_RUN_ID': run_id,
        'CHAT_CURSOR_KEYS': json.dumps({'gload001': base64.b64encode(os.urandom(32)).decode()}),
        'CHAT_CURSOR_ACTIVE_KEY': 'gload001'}
    services = Services(env, run_id, api_pool=pools['api'], outbox_pool=pools['outbox'],api_workers=args.api_workers,api_routing=args.api_routing,nginx_bin=args.nginx_bin,websocket_routing=args.websocket_routing); database_created = False; workload = None; pg_version = None; run_provenance=None; pg_settings=None; budget=None; ws_proof=None;resource_identities={}
    if args.browser_samples:
        env.update(CHECKPOINT_G_BROWSER='1', API_PROXY_TARGET=args.api_url, APP_ORIGINS=env['APP_ORIGINS']+','+WEB)
    if args.diagnostics: env['CHECKPOINT_G_PROFILE_OUTPUT'] = str(services.logs / 'api-profile.json')
    result = {'result': 'fail', 'checks': [], 'g5_full_acceptance': False}
    try:
        if args.browser_samples:
            subprocess.run(['npm','run','build','--prefix','frontend'],cwd=ROOT,check=True,timeout=90,
                           stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        run_provenance=provenance(bool(args.browser_samples))
        if args.worker_ws_policy=='observed':
            from checkpoint_g_participation import pinned_ws_proof
            ws_proof=pinned_ws_proof(args.worker_ws_proof,workers=args.api_workers,pool=pools['api'],provenance=run_provenance,outbox_pool=pools['outbox'],routing=args.api_routing,websocket_routing=args.websocket_routing,proxy_binary_sha256=hashlib.sha256(Path(args.nginx_bin).read_bytes()).hexdigest() if args.nginx_bin else None)
        if args.api_workers>1:
            available=run_provenance['cpu_affinity_count']
            raw=run_provenance['configured_cgroup_limits']
            quota=raw.get('/sys/fs/cgroup/cpu/cpu.cfs_quota_us')
            period=raw.get('/sys/fs/cgroup/cpu/cpu.cfs_period_us')
            if quota and period and int(quota)>0:available=min(available,int(quota)/int(period))
            v2=raw.get('/sys/fs/cgroup/cpu.max','').split()
            if len(v2)==2 and v2[0]!='max':available=min(available,int(v2[0])/int(v2[1]))
            if available<args.api_workers:raise RuntimeError('Insufficient CPU allocation for the declared worker count')
        with psycopg.connect(admin_url, autocommit=True) as db:
            pg_version = db.execute('SHOW server_version').fetchone()[0]
            if args.diagnostics or args.resource_sampling:
                from checkpoint_g_cost import owned_postmaster
                from checkpoint_g_diagnostics import process_sample
                resource_identities['postgres']=owned_postmaster(db,process_sample)
            db.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(name)))
        database_created = True
        with psycopg.connect(db_url.replace('postgresql+psycopg://','postgresql://',1)) as db:
            pg_settings={name:{'setting':setting,'unit':unit} for name,setting,unit in db.execute(
                'SELECT name,setting,unit FROM pg_settings WHERE name=ANY(%s)',
                (['max_connections','superuser_reserved_connections','shared_buffers','work_mem','effective_cache_size',
                  'jit','fsync','synchronous_commit','max_parallel_workers_per_gather'],)).fetchall()}
        with psycopg.connect(db_url.replace('postgresql+psycopg://','postgresql://',1)) as db:
            budget=plan(inspect_limits(db),api_workers=args.api_workers,api_pool=pools['api'],outbox_pool=pools['outbox'],
                        runner_processes=1,runner_pool=pools['runner'])
            if budget['result']!='pass':raise RuntimeError('Configured connection ceilings exceed PostgreSQL budget')
        migrated = subprocess.run([PYTHON, '-m', 'alembic', '-c', 'backend/alembic.ini', 'upgrade', 'head'],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)
        if migrated.returncode: raise RuntimeError('Migration failed: ' + migrated.stderr[-800:])
        services.start()
        if args.diagnostics or args.resource_sampling:
            from checkpoint_g_cost import owned_redis
            from checkpoint_g_diagnostics import process_sample
            resource_identities['redis']=owned_redis(json.loads(docker('inspect',services.name))[0],
                services.name,services.image_id,process_sample)
        for key in ('APP_ENV', 'APP_ORIGINS', 'DATABASE_URL', 'REDIS_URL', 'CHECKPOINT_G_LOAD_RUN_ID',
                    'CHAT_CURSOR_KEYS', 'CHAT_CURSOR_ACTIVE_KEY'): os.environ[key] = env[key]
        os.environ.update(pools['runner'].environment())
        sys.path.insert(0, str(ROOT / 'backend'))
        from load_checkpoint_g import Workload
        workload = Workload(args)
        async def bounded():
            stop = asyncio.Event(); monitor = None
            workload.resource_processes={**{name:process.pid for name,process in services.processes.items()},
                                         'runner':os.getpid(),**{name:row['pid'] for name,row in resource_identities.items()}}
            if args.diagnostics or args.resource_sampling:
                from checkpoint_g_diagnostics import sample_resources
                monitor = asyncio.create_task(sample_resources(db_url,
                    workload.resource_processes,
                    lambda: workload.phase, stop, reference_start=workload.began))
            try: return await asyncio.wait_for(workload.run(), timeout=args.duration + 180)
            finally:
                stop.set()
                if monitor: workload.resource_samples = await monitor
        result = run_parent(bounded,args.runner_event_loop)
    except Exception as error:
        result.update(result='fail', error={'type': type(error).__name__, 'message': str(error),
            'frames': failure_frames(error)},
            checks=workload.checks if workload else [],
            http_statuses=dict(workload.http_statuses) if workload else {},
            feed_errors=dict(workload.feed_errors) if workload else {})
        if workload:
            from load_checkpoint_g import stats,HTTP_KEEPALIVE_EXPIRY_SECONDS
            result['failed_phase']=workload.phase
            result['human_activity']=getattr(workload,'human_activity',None)
            result['phase_http_latency']={key:stats(values) for key,values in workload.phase_latencies.items()}
            if workload.runner_probe:
                result['runner_diagnostics']={**workload.runner_probe.report(),
                    'snapshot':'failed workload after transport/feed teardown; not the success-window snapshot',
                    'http_transport_exceptions':dict(workload.http_transport_exceptions),
                    'http_transport_failures':workload.http_transport_failures,
                    'http_pool_max_connections':args.http_max_connections,'http_pool_keepalive_connections':args.http_max_keepalive_connections,
                    'http_client_pool_count':args.http_client_pools,
                    'http_pool_max_connections_each':args.http_max_connections//args.http_client_pools,
                    'http_pool_keepalive_connections_each':args.http_max_keepalive_connections//args.http_client_pools,
                    'http_keepalive_expiry_seconds':HTTP_KEEPALIVE_EXPIRY_SECONDS,
                    'http_inflight_at_report':workload.http_inflight}
                transport=getattr(workload.runner_probe,'transport_owner',None)
                result['_runner_http_profiles']=transport.current_profiles if transport else []
        print('G load failed: ' + type(error).__name__ + ': ' + str(error), flush=True)
    finally:
        cleanup_errors = []; services_stopped = False; database_dropped = False
        before_cleanup={name:process.poll() for name,process in services.processes.items()}
        result['process_exit_codes_before_cleanup']=before_cleanup
        if result.get('result')=='pass' and any(code is not None for code in before_cleanup.values()):
            result.update(result='fail',worker_error='An owned service exited before measurement finished')
        if result.get('result')=='pass':
            from checkpoint_g_participation import participation_error
            expected={str(process.pid) for name,process in services.processes.items() if name=='api' or name.startswith('api_')}
            error=participation_error(expected,result.get('actual_worker_requests',{}),result.get('actual_worker_websocket_handshakes',{}),
                minimum_sockets=args.rooms*(args.players+1),policy=args.worker_ws_policy,proof=ws_proof)
            if error:result.update(result='fail',worker_error=error)
        try:
            services.close(); services_stopped = True
        except Exception as error:
            cleanup_errors.append('services:' + type(error).__name__)
        try:
            if database_created:
                with psycopg.connect(admin_url, autocommit=True) as db:
                    db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
                database_dropped = True
        except Exception as error:
            cleanup_errors.append('database:' + type(error).__name__)
        if cleanup_errors:
            result.update(result='fail', cleanup_errors=cleanup_errors)
        result['cleanup'] = {'owned_database_dropped': database_dropped,
            'owned_services_stopped': services_stopped, 'existing_services_reused': False}
        from checkpoint_g_shutdown import POLICY, validate_api_shutdown
        result['cleanup']['owned_process_shutdown'] = services.shutdown_report
        result['cleanup']['owned_api_shutdown_markers'] = services.api_shutdown_markers
        result['cleanup']['owned_api_processes_graceful'] = True
        try:
            validate_api_shutdown(result['cleanup'], {name: process.pid for name, process in services.processes.items()
                if name == 'api' or name.startswith('api_')})
        except (AssertionError, KeyError, TypeError):
            result['cleanup']['owned_api_processes_graceful'] = False
            result.update(result='fail', api_shutdown_error='Incomplete or forced API shutdown; final profiles cannot qualify')
        transport=getattr(getattr(workload,'runner_probe',None),'transport_owner',None)
        if transport:
            result['cleanup']['owned_HTTP_transport_processes_stopped']=transport.cleanup['all_children_exited']
            result['cleanup']['owned_HTTP_transport_processes_graceful']=transport.cleanup['all_children_graceful']
            result['cleanup']['HTTP_transport_directory_removed']=transport.cleanup['temporary_directory_removed']
            result['cleanup']['owned_services_stopped'] &= transport.cleanup['all_children_exited']
            if transport.fatal or transport.profile_error or not all((transport.closed,
                    transport.cleanup['all_children_exited'],transport.cleanup['all_children_graceful'],
                    transport.cleanup['temporary_directory_removed'])):
                result.update(result='fail',HTTP_transport_error=transport.fatal or transport.profile_error or 'Incomplete transport cleanup')
            if result.get('runner_diagnostics') is not None:
                result['runner_diagnostics']['http_transport_cleanup']=dict(transport.cleanup)
        result['services'] = {'api_bind': '127.0.0.1:8028', 'api_workers': args.api_workers,
            'api_processes':{name:process.pid for name,process in services.processes.items() if name=='api' or name.startswith('api_')},
            'api_control_urls':services.control_urls,'aggregate_api_pool_ceiling':args.api_workers*pools['api'].ceiling,'worker_topology':'independent Uvicorn processes sharing one inherited accept socket; no API master',
            'api_db_pool_size': pools['api'].size, 'api_db_max_overflow': pools['api'].max_overflow, 'worker_processes': 1,
            'redis_image': IMAGE, 'redis_image_id': services.image_id,
            'database': 'fresh disposable database at localhost:55432', 'postgresql_version': pg_version,
            'log_directory': str(services.logs)}
        result['services']['postgresql_settings']=pg_settings
        result['services']['pool_settings']={name:value.report() for name,value in pools.items()}
        result['connection_budget']=budget
        result['services']['api_profiler_enabled']=args.diagnostics
        result['services']['shutdown_policy']=POLICY
        result['services']['api_routing']=args.api_routing
        result['services']['websocket_routing']=args.websocket_routing
        result['services']['runner_event_loop']=args.runner_event_loop
        result['services']['front_url']=services.api_url
        if services.proxy:
            result['services']['edge']=services.proxy.report()
            if result['services']['edge']['mutation_requests_with_retry']:
                result.update(result='fail',proxy_error='Mutation retried at edge')
        result['services']['worker_ws_policy']=args.worker_ws_policy
        result['services']['worker_ws_proof']=ws_proof
        result['services']['parent_resource_sampler_enabled']=args.diagnostics or args.resource_sampling
        result['services']['HTTP_transport_processes']=args.http_transport_processes
        result['services']['HTTP_transport_DB_engines']=0
        result['services']['resource_process_map']=getattr(workload,'resource_processes',{})
        if args.browser_samples: result['services']['preview_bind']='127.0.0.1:4178'
        if args.diagnostics:
            from checkpoint_g_profiles import combine_profiles
            profiles=[]
            for name,process in services.processes.items():
                if name!='api' and not name.startswith('api_'):continue
                path=services.logs/('api-profile-'+str(process.pid)+'.json')
                if not path.exists():
                    result.update(result='fail',diagnostic_error='Missing per-PID worker profile')
                    continue
                profile=json.loads(path.read_text())
                if profile['pid']!=process.pid or profile['worker']!=name:
                    result.update(result='fail',diagnostic_error='Worker profile identity mismatch')
                profiles.append(profile)
            result['api_profiles']=profiles
            if len(profiles)==args.api_workers:
                try:result['api_profile']=combine_profiles(profiles)
                except ValueError as error:result.update(result='fail',diagnostic_error=str(error))
            else:result.update(result='fail',diagnostic_error='Incomplete worker profiles')
        if args.diagnostics or args.resource_sampling:
            result['resource_samples'] = getattr(workload, 'resource_samples', None)
            from checkpoint_g_cost import POLICY as COST_POLICY, validate_and_summarize
            result['services']['resource_sampling_policy']=COST_POLICY
            result['services']['owned_resource_identities']=resource_identities
            if result.get('result')=='pass':
                try:validate_and_summarize(result,{'resource_sampling_policy':COST_POLICY})
                except (AssertionError,KeyError,TypeError,ValueError):
                    result.update(result='fail',resource_error='Incomplete or inconsistent owned PG/Redis cost evidence')
        digest = hashlib.sha256()
        for file in sorted((ROOT / 'backend/app').rglob('*.py')):
            digest.update(str(file.relative_to(ROOT)).encode()); digest.update(file.read_bytes())
        result['backend_source_sha256'] = digest.hexdigest()
        result['provenance']=run_provenance
        if run_provenance and result['backend_source_sha256']!=run_provenance['backend_source_sha256']:
            result.update(result='fail',provenance_error='Product source changed during the workload')
        result['date'] = datetime.now(ZoneInfo('Asia/Bangkok')).date().isoformat()
        args.report.parent.mkdir(parents=True, exist_ok=True)
        raw_transport=result.pop('_runner_http_profiles',[])
        references=[]
        for profile in raw_transport:
            path=args.report.with_name(args.report.stem+'-http-'+str(profile['pid'])+'.json')
            raw=json.dumps({'provenance':run_provenance,'profile':profile},ensure_ascii=False,indent=2).encode()+b'\n'
            with path.open('xb') as output:output.write(raw)
            references.append({'file':path.name,'pid':profile['pid'],'index':profile['index'],
                'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()})
        if transport and result.get('runner_diagnostics') is not None:
            result['runner_diagnostics']['http_transport_profiles']=references
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps({'result': result['result'], 'checks': len(result['checks']),
                          'report': str(args.report), 'cleanup': result['cleanup']}), flush=True)
    if result['result'] != 'pass': raise SystemExit(1)


if __name__ == '__main__': main()
