"""Verify retained PG/Redis resources on owned DB/Redis, with negative guards.

No API/browser/load benchmark. Creates one DB and one labeled Redis only.
"""
import argparse
import asyncio
import copy
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from uuid import uuid4

import psycopg
from psycopg import sql
import redis

from checkpoint_g_cost import POLICY, owned_postmaster, owned_redis, spans, validate_and_summarize
from checkpoint_g_diagnostics import process_sample, sample_resources

ROOT = Path(__file__).resolve().parents[1]


def docker(*args):
    return subprocess.check_output(['docker',*args],text=True,stderr=subprocess.PIPE).strip()


def rejected(call):
    try:
        call()
    except (AssertionError,KeyError,TypeError,ValueError):
        return
    raise AssertionError('Incomplete/mismatched cost evidence accepted')


async def collect(url, processes):
    stop = asyncio.Event()
    phase = 'controls'
    sampler = asyncio.create_task(sample_resources(url,processes,lambda:phase,stop))
    try:
        await asyncio.sleep(.65)
        phase = 'steady'
        async with await psycopg.AsyncConnection.connect(url.replace('postgresql+psycopg://','postgresql://'),autocommit=True) as db:
            await db.execute('SELECT sum(x::double precision*x) FROM generate_series(1,750000) x')
            with redis.Redis(host='127.0.0.1',port=56380) as cache:
                for _ in range(200):
                    cache.ping()
            await asyncio.sleep(1.1)
        phase = 'drain'
        await asyncio.sleep(.6)
    finally:
        stop.set()
    return await sampler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    args = parser.parse_args()
    assert not args.report.exists()
    for port in (56380,8028,8029):
        with socket.socket() as probe:
            assert probe.connect_ex(('127.0.0.1',port)) != 0
    token = uuid4().hex[:12]
    name, container = 'ma_soi_load_g_'+token, 'ma-soi-g-load-'+token
    url = 'postgresql+psycopg://nobody@127.0.0.1:55432/'+name
    image = docker('image','inspect','redis:8.0-alpine','--format','{{.Id}}')
    assert image == 'sha256:24268b5adfa9a5faf13e04d872b984beb4cbbbf53322d2e105790684a3ba745f'
    created = redis_created = False
    checks = []
    point = {'cpu_seconds':2.0,'rss_bytes':1024,'open_fds':3}
    assert spans([(0,point)])['observed_cpu_delta_seconds'] is None
    assert spans([(0,point)],born_inside_window=True)['observed_cpu_delta_seconds'] == 2.0
    later = {**point,'cpu_seconds':2.25}
    assert spans([(0,point),(1,later)])['observed_cpu_delta_seconds'] == .25
    assert spans([(0,point),(1,later)],born_inside_window=True)['observed_cpu_delta_seconds'] == 2.25
    checks.append('preexisting single-point CPU unknown, observed spans and proven-newborn cumulative CPU remain distinct')
    result = None
    try:
        with psycopg.connect('postgresql://nobody@127.0.0.1:55432/postgres',autocommit=True) as db:
            pg = owned_postmaster(db,process_sample)
            db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
            created = True
        with psycopg.connect(url.replace('postgresql+psycopg://','postgresql://'),autocommit=True) as db:
            db.execute('CREATE TABLE outbox(id integer PRIMARY KEY,published_at timestamptz)')
        docker('create','--pull=never','--name',container,'--label','ma-soi-test=checkpoint-g-load',
               '-p','127.0.0.1:56380:6379',image,'redis-server','--save','','--appendonly','no')
        redis_created = True
        docker('start',container)
        item = json.loads(docker('inspect',container))[0]
        cache = owned_redis(item,container,image,process_sample)
        checks.append('actual PGpostmaster identity matches owned /tmp data, port55432, nobody and real backend parent')
        checks.append('actual pinned labeled Redis identity records host PID/start ticks without reusing any existing service')
        resources = asyncio.run(collect(url,{'postgres':pg['pid'],'redis':cache['pid'],'runner':os.getpid()}))
        data = {'services':{'resource_sampling_policy':POLICY,
                    'resource_process_map':{'postgres':pg['pid'],'redis':cache['pid']},
                    'owned_resource_identities':{'postgres':pg,'redis':cache}},'resource_samples':resources}
        summary = validate_and_summarize(data,{'resource_sampling_policy':POLICY})
        assert summary['sample_count']>=5 and summary['postgres_family']
        assert summary['postgres_known_observed_CPU_delta_lower_bound_seconds']>0
        assert all(r['peak_fds']>0 and r['peak_rss_bytes']>0 for r in summary['postgres_family'])
        assert {'controls','steady','drain'} == set(summary['redis_by_phase'])
        checks.append('real sampled PG/Redis CPU/RSS/FD retained across controls/steady/drain, with nonzero observed PG CPU')
        checks.append('root/family PID/start ticks retained; RSS shared-page and sampled-CPU limits explicit, no invented full CPU total')
        validate_and_summarize({'services':{}},{})
        rejected(lambda:validate_and_summarize({'services':{}},{'resource_sampling_policy':POLICY}))
        checks.append('historical scope preserved; new policy cannot accept historical missing resource evidence')
        for label, mutate in [
            ('missing Redis sample',lambda d:d['resource_samples']['samples'][0]['processes'].update(redis=None)),
            ('reused Redis PID',lambda d:d['resource_samples']['samples'][0]['processes']['redis'].update(start_time_ticks=cache['start_time_ticks']+1)),
            ('wrong PG identity',lambda d:d['services']['owned_resource_identities']['postgres'].update(pid=-1)),
            ('omitted PG family',lambda d:d['resource_samples']['samples'][0].update(postgres_processes={})),
            ('hidden sampler error',lambda d:d['resource_samples'].update(cost_errors=[{'type':'OSError'}])),
            ('missing policy',lambda d:d['services'].pop('resource_sampling_policy')),
        ]:
            bad = copy.deepcopy(data)
            mutate(bad)
            rejected(lambda:validate_and_summarize(bad,{'resource_sampling_policy':POLICY}))
            checks.append('reject '+label)
        for label, mutate in [
            ('wrong container name',lambda d:d.update(Name='/another-service')),
            ('wrong image',lambda d:d.update(Image='unowned')),
            ('wrong label',lambda d:d['Config']['Labels'].clear()),
            ('stopped Redis',lambda d:d['State'].update(Running=False)),
        ]:
            bad = copy.deepcopy(item)
            mutate(bad)
            rejected(lambda:owned_redis(bad,container,image,process_sample))
            checks.append('reject '+label+' before sampling')
        result = {'result':'pass','checks':checks,'resources':data,'summary':summary,
            'limits':['Owned collector behavior only: temporary minimal outbox table, no application/API/browser or capacity claim.',
                      'All earlier interrupted raw retained; fresh matching proof/cohort required after SDK instrumentation change.']}
    finally:
        if redis_created:
            docker('rm','-f',container)
        if created:
            with psycopg.connect('postgresql://nobody@127.0.0.1:55432/postgres',autocommit=True) as db:
                db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    assert result is not None
    result['cleanup'] = {'own_database_dropped':created,'own_Redis_removed':redis_created,'existing_services_reused':False}
    from run_checkpoint_g_load import provenance
    result['provenance'] = provenance(True)
    result['test_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with args.report.open('x') as sink:
        json.dump(result,sink,indent=2)
        sink.write('\n')
    print(json.dumps({'result':'pass','checks':len(checks),'samples':result['summary']['sample_count']}))


if __name__ == '__main__':
    main()
