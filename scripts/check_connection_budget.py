"""Read PostgreSQL limits and check configured process ceilings without changing DB settings."""
import argparse
import json
import os
from pathlib import Path
import sys

import psycopg
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from app.db.pool_config import PoolSettings, connection_budget


def inspect_limits(db):
    settings = dict(db.execute("SELECT name,setting FROM pg_settings WHERE name=ANY(%s)",
        (['max_connections','superuser_reserved_connections','reserved_connections'],)).fetchall())
    role_limit = db.execute('SELECT rolconnlimit FROM pg_roles WHERE rolname=current_user').fetchone()[0]
    database_limit = db.execute('SELECT datconnlimit FROM pg_database WHERE datname=current_database()').fetchone()[0]
    return {'max_connections':int(settings['max_connections']),
        'superuser_reserved_connections':int(settings['superuser_reserved_connections']),
        'reserved_connections':int(settings.get('reserved_connections',0)),
        'role_connection_limit':role_limit, 'database_connection_limit':database_limit}


def component(name, processes, pool):
    return {'name':name,'processes':processes,'pool_size':pool.size,'max_overflow':pool.max_overflow,
            'timeout_seconds':pool.timeout_seconds}


def plan(limits, *, api_workers=1, api_pool=None, outbox_workers=1, outbox_pool=None,
         runner_processes=0, runner_pool=None, headroom=10, other_connections=0):
    defaults = PoolSettings.from_env() if any(p is None for p in (api_pool,outbox_pool,runner_pool)) else PoolSettings()
    rows=[component('api',api_workers,api_pool or defaults),
          component('outbox',outbox_workers,outbox_pool or defaults),
          component('load-runner',runner_processes,runner_pool or defaults),
          {'name':'maintenance/migration/backup','processes':2,'pool_size':1,'max_overflow':0},
          {'name':'monitor','processes':1,'pool_size':1,'max_overflow':0},
          {'name':'admin/preflight','processes':1,'pool_size':1,'max_overflow':0}]
    return connection_budget(limits, rows, headroom=headroom, other_connections=other_connections)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-workers',type=int,default=1)
    parser.add_argument('--outbox-workers',type=int,default=1)
    parser.add_argument('--runner-processes',type=int,default=0)
    parser.add_argument('--headroom',type=int,default=10)
    parser.add_argument('--other-connections',type=int,default=0)
    parser.add_argument('--report',type=Path)
    for prefix in ('api','outbox','runner'):
        parser.add_argument('--'+prefix+'-pool-size',type=int)
        parser.add_argument('--'+prefix+'-pool-overflow',type=int)
    args=parser.parse_args()
    if args.report and args.report.exists():parser.error('Choose a new report; never overwrite evidence')
    if not 1<=args.api_workers<=16 or not 0<=args.outbox_workers<=4 or not 0<=args.runner_processes<=4 or not 1<=args.headroom<=100 or args.other_connections<0:parser.error('Invalid process counts or reservations')
    try:
        defaults=PoolSettings.from_env()
        pools={prefix:PoolSettings(getattr(args,prefix+'_pool_size') if getattr(args,prefix+'_pool_size') is not None else defaults.size,
            getattr(args,prefix+'_pool_overflow') if getattr(args,prefix+'_pool_overflow') is not None else defaults.max_overflow,
            defaults.timeout_seconds) for prefix in ('api','outbox','runner')}
        url=make_url(os.environ['DATABASE_URL']).set(drivername='postgresql').render_as_string(hide_password=False)
    except (ValueError,KeyError):parser.error('Invalid pool settings or DATABASE_URL')
    try:
        with psycopg.connect(url,connect_timeout=5) as db:
            result=plan(inspect_limits(db),api_workers=args.api_workers,api_pool=pools['api'],
                outbox_workers=args.outbox_workers,outbox_pool=pools['outbox'],
                runner_processes=args.runner_processes,runner_pool=pools['runner'],
                headroom=args.headroom,other_connections=args.other_connections)
    except psycopg.Error as error:raise SystemExit('Cannot inspect PostgreSQL limits ('+type(error).__name__+')') from None
    if args.report:
        args.report.parent.mkdir(parents=True,exist_ok=True)
        with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps(result))
    if result['result']!='pass':raise SystemExit(1)


if __name__=='__main__':main()
