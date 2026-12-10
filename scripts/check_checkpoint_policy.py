"""CLI, actual parent/child loops and cross-policy rejection; no capacity claim."""
import argparse
import asyncio
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import UUID

from checkpoint_g_policy import loop_identity,require_same_policies,run_parent,validate_runtime_policy

ROOT=Path(__file__).resolve().parents[1]


def reject(callback):
    try:callback()
    except (AssertionError,KeyError,TypeError,ValueError):return
    raise AssertionError('Mismatched policy accepted')


async def transports():
    from check_checkpoint_http_processes import server
    from checkpoint_g_runner import RunnerClients,RunnerProbe
    async with server() as (base,_,__,___),RunnerProbe() as probe:
        owner=RunnerClients(base,pools=20,transport_processes=8,probe=probe)
        async with owner:
            assert probe.event_loop['implementation']=='uvloop'
            response=await owner.for_actor(UUID(int=1)).get('/echo')
            assert response.status_code==200
            await owner.checkpoint()
            profiles=owner.raw_transport_profiles
            assert len(profiles)==8 and all(p['event_loop']['implementation']=='asyncio' for p in profiles)
            assert all(not p['database_env_present'] for p in profiles)
            identities=[p['event_loop'] for p in profiles]
        assert owner.bridge.cleanup['all_children_graceful'] and owner.bridge.cleanup['temporary_directory_removed']
    return {'parent':probe.event_loop,'children':identities,'cleanup':owner.bridge.cleanup}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--nginx-bin',type=Path,required=True)
    parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    assert not args.report.exists();checks=[]
    from run_checkpoint_g_load import provenance
    before=provenance(True)
    command=[sys.executable,str(ROOT/'scripts/run_checkpoint_g_load.py'),'--rooms','4','--players','25',
        '--duration','180','--describe-workload']
    def cli(extra):return subprocess.run(command+extra,cwd=ROOT,capture_output=True,text=True,
        env={**os.environ,'APP_ENV':'local','PYTHONPATH':str(ROOT/'backend')+':'+str(ROOT/'scripts')})
    baseline=cli([]);assert baseline.returncode==0,baseline.stderr
    value=json.loads(baseline.stdout)
    assert value['websocket_routing']=='round-robin' and value['runner_event_loop']=='asyncio'
    assert value['rate']==4 and value['workload']['action_counts']['chat']==720
    checks.append('actual CLI defaults remain RR/asyncio and25s per-player human schedule')
    chosen=cli(['--api-routing','nginx','--nginx-bin',str(args.nginx_bin),'--api-workers','16',
        '--websocket-routing','room-hash','--runner-event-loop','uvloop'])
    assert chosen.returncode==0,chosen.stderr
    value=json.loads(chosen.stdout)
    assert value['websocket_routing']=='room-hash' and value['runner_event_loop']=='uvloop' and value['rate']==4
    checks.append('actual CLI describes explicit affinity/uvloop without DB/service startup')
    for extra in (['--websocket-routing','room-hash'],['--runner-event-loop','unknown'],['--websocket-routing','unknown']):
        assert cli(extra).returncode==2
        checks.append('CLI rejects unsupported policy/affinity without nginx: '+extra[-1])
    previous=asyncio.get_event_loop_policy()
    async def actual():return loop_identity()
    for choice in ('asyncio','uvloop'):
        assert run_parent(actual,choice)['implementation']==choice
        assert asyncio.get_event_loop_policy() is previous
        checks.append('actual '+choice+' loop selected and prior policy restored')
    async def failing():raise RuntimeError('controlled loop failure')
    try:run_parent(failing,'uvloop')
    except RuntimeError:pass
    else:raise AssertionError('Loop failure swallowed')
    assert asyncio.get_event_loop_policy() is previous
    checks.append('loop policy restored when workload fails')
    identity=run_parent(actual,'uvloop')
    f={'websocket_routing':'room-hash','runner_event_loop':'uvloop'}
    data={'services':{'api_routing':'nginx','websocket_routing':'room-hash','runner_event_loop':'uvloop','api_workers':16,
        'edge':{'websocket_routing':'room-hash','websocket_allowed_methods':['GET'],
            'config_sha256':'a'*64,'expected_config_sha256':'a'*64,
            'websocket_retry_policy':'GET handshake error/timeout, <=16tries and <=2s; none after101'}},
        'runner_diagnostics':{'parent_event_loop':identity,'http_transport_children':[{'event_loop':run_parent(actual,'asyncio')}]},
        'provenance':before}
    validate_runtime_policy(data,f);checks.append('matching canonical raw policy/loop identity accepted')
    for label,mutate in (
        ('wrong WS',lambda d:d['services'].update(websocket_routing='round-robin')),
        ('wrong edge WS',lambda d:d['services']['edge'].update(websocket_routing='round-robin')),
        ('untracked edge config',lambda d:d['services']['edge'].update(config_sha256='b'*64)),
        ('unsafe WS methods',lambda d:d['services']['edge'].update(websocket_allowed_methods=['GET','POST'])),
        ('wrong retry budget',lambda d:d['services']['edge'].update(websocket_retry_policy='unlimited')),
        ('wrong declared loop',lambda d:d['services'].update(runner_event_loop='asyncio')),
        ('wrong actual loop',lambda d:d['runner_diagnostics']['parent_event_loop'].update(implementation='asyncio')),
        ('missing actual loop',lambda d:d['runner_diagnostics'].pop('parent_event_loop')),
        ('wrong loop dependency',lambda d:d['provenance']['dependencies'].update(uvloop='changed')),
        ('changed child loop',lambda d:d['runner_diagnostics']['http_transport_children'][0]['event_loop'].update(implementation='uvloop')),
        ('missing explicit routing',lambda d:d['services'].pop('websocket_routing'))):
        bad=copy.deepcopy(data);mutate(bad);reject(lambda:validate_runtime_policy(bad,f));checks.append('reject '+label)
    require_same_policies({}, {'websocket_routing':'round-robin','runner_event_loop':'asyncio'})
    for field,other in (('websocket_routing','round-robin'),('runner_event_loop','asyncio')):
        reject(lambda:require_same_policies(f,{**f,field:other}));checks.append('prerequisite rejects changed '+field)
    from assess_checkpoint_scale import require_workload_prerequisite
    require_workload_prerequisite({'fixed':f},{'contract':{'fixed':f}})
    reject(lambda:require_workload_prerequisite({'fixed':f},{'contract':{'fixed':{**f,'runner_event_loop':'asyncio'}}}))
    checks.append('actual scale prerequisite path rejects changed parent loop')
    actual_children=run_parent(transports,'uvloop')
    assert asyncio.get_event_loop_policy() is previous
    checks.append('real uvloop parent with8stdlibHTTPchildren retains pool allocation/noDBenv/graceful cleanup')
    assert provenance(True)==before
    report={'result':'pass','checks':checks,'provenance':before,'actual_transport_loops':actual_children,
        'test_source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'limits':['Actual CLI and loopback transport, synthetic identity corruption guards only; no API capacity qualification.',
            'Fresh real source/policy-bound worker proof and raw assessor mutations still required.']}
    with args.report.open('x') as f:json.dump(report,f,indent=2);f.write('\n')
    print(json.dumps({'result':'pass','checks':len(checks)}),flush=True)


if __name__=='__main__':main()
