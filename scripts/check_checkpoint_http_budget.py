"""Explicit HTTP budgets: real CLI, native/process allocation and raw guards."""
import argparse
import asyncio
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import UUID

from checkpoint_g_runner import RunnerClients, RunnerProbe, http_pool_budget
from check_checkpoint_http_processes import server
from checkpoint_g_profiles import validate_http_transports
from checkpoint_g_preflight import generator_preflight, validate_generator_admission
from inspect_checkpoint_runner_resources import inspect

ROOT=Path(__file__).resolve().parents[1]


def rejected(call):
    try:call()
    except (AssertionError,ValueError,KeyError):return
    raise AssertionError('Mismatched HTTP budget accepted')


async def allocation(checks):
    actors=[UUID(int=i+1) for i in range(104)]
    for processes in (0,8):
        async with server() as (base,entered,release,seen), RunnerProbe() as probe:
            owner=RunnerClients(base,pools=20,max_connections=400,max_keepalive_connections=200,
                actor_routing='balanced',transport_processes=processes,probe=probe)
            async with owner:
                owner.register_actors(actors)
                async def one(i,actor):
                    reply=await owner.for_actor(actor).request('POST','/echo',json={'n':i,'text':'Ma sói 🌙'},
                        headers={'Cookie':f'controlled-{i}'},extensions={'checkpoint_g_runner_probe':probe})
                    actual=reply.json()
                    assert reply.status_code==200 and actual['cookie']==f'controlled-{i}'
                    assert json.loads(actual['body'])=={'n':i,'text':'Ma sói 🌙'}
                await asyncio.gather(*(one(i,actor) for i,actor in enumerate(actors)))
                if processes:
                    await owner.checkpoint()
                    profiles=owner.raw_transport_profiles
                    pools=[pool for child in profiles for pool in child['pools']]
                    assert sum(child['requests_started'] for child in profiles)==104
                    assert all(child['requests_started']==child['requests_completed'] and not child['request_errors'] for child in profiles)
                else:
                    pools=[{'index':i,'max_connections':c._transport._pool._max_connections,
                        'max_keepalive_connections':c._transport._pool._max_keepalive_connections}
                        for i,c in enumerate(owner.clients)]
                assert sorted(p['index'] for p in pools)==list(range(20))
                assert all(p['max_connections']==20 and p['max_keepalive_connections']==10 for p in pools)
                assert len(seen)==104
            assert all(client.is_closed for client in owner.clients)
            if processes:
                assert owner.bridge.cleanup['all_children_graceful'] and owner.bridge.cleanup['temporary_directory_removed']
            checks.append(f'actual {processes}child transport preserves400/200 over20shards,104Unicode/cookie-isolatedrequests and complete cleanup')


def raw_guards(path,checks):
    original=path.read_bytes();data=json.loads(original)
    fixed={'http_client_pool_count':20,'http_transport_processes':8,'http_keepalive_expiry_seconds':4,
        'http_actor_routing':'balanced'}
    assert validate_http_transports(data,fixed,path.parent)['processes']==8
    checks.append('historical default200/100 raw and all8real sidecars remain accepted')
    for label,values in [('max400',{'http_pool_max_connections':400}),
                         ('idle200',{'http_pool_keepalive_connections':200})]:
        rejected(lambda:validate_http_transports(data,{**fixed,**values},path.parent))
        checks.append('reject '+label+' contract against actual200/100 raw')
    bad=copy.deepcopy(data);bad['runner_diagnostics']['http_pool_max_connections']=400
    rejected(lambda:validate_http_transports(bad,fixed,path.parent))
    checks.append('reject alteredrootcap even when real sidecars retain their correct hashes')
    services=data['services'];api=services['pool_settings']['api']
    fixed.update(workload_profile='realistic-v1',chat_interval_seconds=25,
                 expected_pg_settings=services['postgresql_settings'])
    contract={'fixed':fixed,'candidate':{'api_workers':services['api_workers'],
        'api_pool_size':api['size'],'api_pool_overflow':api['max_overflow']},
        'provenance_before':data['provenance'],'ordered_cases':[{'rooms':4,'players_per_room':25}],
        'generator_preflight_report':'preflight.json'}
    pf=generator_preflight(data,inspect(path),next_rooms=4,next_players=25,next_rate=4)
    assert pf['ready']
    pf.update(reference='input.json',reference_SHA256=hashlib.sha256(original).hexdigest(),
        provenance=data['provenance'],preflight_helper_sha256=hashlib.sha256(
            (ROOT/'scripts/checkpoint_g_preflight.py').read_bytes()).hexdigest())
    encoded=json.dumps(pf).encode();contract['generator_preflight_SHA256']=hashlib.sha256(encoded).hexdigest()
    with tempfile.TemporaryDirectory(prefix='ma-soi-http-budget-guard-') as temp:
        directory=Path(temp);(directory/'input.json').write_bytes(original);(directory/'preflight.json').write_bytes(encoded)
        assert validate_generator_admission(contract,directory)['ready']
        checks.append('admission recomputes actual historical100player evidence with unchanged defaultHTTPbudget')
        for values in ({'http_pool_max_connections':400},{'http_pool_keepalive_connections':200},
                       {'http_keepalive_expiry_seconds':6}):
            bad=copy.deepcopy(contract);bad['fixed'].update(values)
            rejected(lambda:validate_generator_admission(bad,directory))
            checks.append('admission rejects changed '+next(iter(values))+' instead of borrowing anothertransportbudget')
    assert path.read_bytes()==original
    checks.append('original application raw remains byte-identical; no new application capacity claim')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args();assert not args.report.exists();checks=[]
    command=[sys.executable,str(ROOT/'scripts/run_checkpoint_g_load.py'),'--rooms','4','--players','25',
        '--duration','180','--describe-workload','--http-client-pools','20']
    for options,maximum,idle in [([],200,100),(['--http-max-connections','400','--http-max-keepalive-connections','200'],400,200)]:
        result=subprocess.run(command+options,capture_output=True,text=True,check=True)
        d=json.loads(result.stdout)
        assert d['http_pool']['max_connections']==maximum and d['http_pool']['max_keepalive_connections']==idle
        assert d['workload']['action_counts']['chat']==720 and d['rate']==4 and d['burst']==0
        checks.append(f'actualCLI describes{maximum}/{idle},720chat/180s and no injectedburst without services')
    for options in (['--http-max-connections','0'],['--http-max-connections','201'],
                    ['--http-max-connections','4020'],['--http-max-keepalive-connections','0'],
                    ['--http-max-keepalive-connections','101'],['--http-max-keepalive-connections','220']):
        result=subprocess.run(command+options,capture_output=True,text=True)
        assert result.returncode==2 and ('HTTP' in result.stderr or 'Idle budget' in result.stderr)
        checks.append('actualCLI rejects invalid '+repr(options)+' before fixture access')
    for values in ((20,True,100),(20,400,False),(20,19,20),(20,400,420)):
        rejected(lambda:http_pool_budget(*values))
    checks.append('sharedbudget rejects bool, undersized and overcommitted values')
    from assess_checkpoint_scale import require_workload_prerequisite
    base={'fixed':{'workload_profile':'realistic-v1','chat_interval_seconds':25}}
    require_workload_prerequisite(base,{'contract':copy.deepcopy(base)})
    checks.append('historical defaultHTTPbudget keeps compatible workload prerequisites')
    for values in ({'http_pool_max_connections':400},{'http_pool_keepalive_connections':200}):
        changed=copy.deepcopy(base);changed['fixed'].update(values)
        rejected(lambda:require_workload_prerequisite(changed,{'contract':base}))
        checks.append('scale rejects borrowed prerequisite with changed '+next(iter(values)))
    asyncio.run(allocation(checks));raw_guards(args.input,checks)
    from run_checkpoint_g_load import provenance
    result={'result':'pass','checks':checks,'provenance':provenance(True),
        'test_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'input_sha256':hashlib.sha256(args.input.read_bytes()).hexdigest(),
        'limits':['Real-loopback transport and read-only assessment of historical raw; not application capacity or current-source smoke.']}
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'result':'pass','checks':len(checks)}))


if __name__=='__main__':main()
