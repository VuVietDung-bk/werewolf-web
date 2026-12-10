"""Compare complete native route matching, URL reversal, OpenAPI and ASGI errors."""
import argparse
import asyncio
from collections import Counter
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import statistics
import time
from uuid import UUID,uuid4
from urllib.parse import urlsplit,urlunsplit
import psycopg
from psycopg import sql

from fastapi.routing import iter_route_contexts,_IncludedRouter
from sqlalchemy import event
from starlette.routing import Match

ROOT=Path(__file__).resolve().parents[1]
ID='11111111-1111-1111-1111-111111111111'


def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,default=str).encode()).hexdigest()


def params_for(context):
    result={}
    for name,converter in getattr(context,'param_convertors',{}).items():
        kind=type(converter).__name__
        result[name]=UUID(ID) if 'UUID' in kind else 1 if 'Integer' in kind else 1.5 if 'Float' in kind else 'a/b' if 'Path' in kind else ID
    return result


def route_path(context):
    path=context.path_format
    for name,value in params_for(context).items():path=path.replace('{'+name+'}',str(value))
    return path


def scope_for(path,method='GET',kind='http'):
    return {'type':kind,'asgi':{'version':'3.0','spec_version':'2.4'},'http_version':'1.1','method':method,
        'scheme':'http' if kind=='http' else 'ws','path':path,'raw_path':path.encode(),'root_path':'','query_string':b'',
        'headers':[(b'host',b'test'),(b'origin',b'http://localhost:5173'),(b'content-type',b'application/json')],
        'server':('test',80),'client':('127.0.0.1',1),'subprotocols':[]}


def signature(contexts,path,method,kind):
    first_partial=None
    for context in contexts:
        match,child=context.matches(scope_for(path,method,kind))
        if match==Match.NONE:continue
        fn=context.endpoint
        value={'match':match.value,'path':context.path_format,'name':context.name,'methods':sorted(context.methods or ()),
            'endpoint':(getattr(fn,'__module__',None),getattr(fn,'__qualname__',None)),
            'params':{k:str(v) for k,v in child.get('path_params',{}).items()}}
        if match==Match.FULL:return value
        if first_partial is None:first_partial=value
    return first_partial


async def request(app,path,method):
    messages=[];seen=False
    async def receive():
        nonlocal seen
        if not seen:seen=True;return {'type':'http.request','body':b'{}','more_body':False}
        return {'type':'http.disconnect'}
    async def send(value):messages.append(value)
    await app(scope_for(path,method),receive,send)
    start=next(m for m in messages if m['type']=='http.response.start')
    return {'status':start['status'],'headers':[(k.decode(),v.decode()) for k,v in start['headers']],
        'body':b''.join(m.get('body',b'') for m in messages if m['type']=='http.response.body').hex()}


async def measure(journal):
    from app.main import app as baseline
    from app.db.session import session_factory
    spec=importlib.util.spec_from_file_location('route_priority_candidate',ROOT/'docs/checkpoint-g/sql-7-route-priority-candidate-20261201.py')
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    candidate,before,after=mod.candidate_app();apps={'baseline':baseline,'candidate':candidate}
    contexts={name:list(iter_route_contexts(app.routes)) for name,app in apps.items()}
    assert len(contexts['baseline'])==len(contexts['candidate'])
    assert baseline.openapi()==candidate.openapi(),'OpenAPI changed beyond dictionary key order'
    inventory=[]
    for context in contexts['baseline']:
        values=params_for(context)
        assert str(baseline.url_path_for(context.name,**values))==str(candidate.url_path_for(context.name,**values)),('URL reversal',context.name,values)
        inventory.append({'path':context.path_format,'name':context.name,'methods':sorted(context.methods or ())})
    paths={route_path(c) for c in contexts['baseline']}
    paths.update(path+'/' for path in list(paths) if not path.endswith('/'))
    paths.update(['/api/v2/rooms/not-uuid/channels/no-id/changes','/api//v2/rooms/x','/api/v2','/api/unknown','/unknown'])
    matches=[]
    for path in sorted(paths):
        for kind,methods in [('http',('GET','HEAD','POST','PUT','PATCH','DELETE','OPTIONS','TRACE','CONNECT')),('websocket',('GET',))]:
            for method in methods:
                a=signature(contexts['baseline'],path,method,kind);b=signature(contexts['candidate'],path,method,kind)
                assert a==b,(path,method,kind,a,b)
                matches.append({'path':path,'method':method,'type':kind,'signature':a})
    # Count native matching separately, never leave the counting wrapper in CPU samples.
    cases=[('read-state',f'/api/v2/rooms/{ID}/channels/read-state','GET'),
        ('changes',f'/api/v2/rooms/{ID}/channels/{ID}/changes','GET'),
        ('timeline',f'/api/v2/rooms/{ID}/channels/{ID}/timeline','GET'),
        ('snapshot',f'/api/v2/rooms/{ID}/channels/snapshot','GET'),
        ('ACK',f'/api/v2/rooms/{ID}/channels/{ID}/read','POST'),
        ('sync',f'/api/v2/rooms/{ID}/sync','GET'),
        ('reaction',f'/api/v2/rooms/{ID}/channels/{ID}/items/chat/{ID}/reactions','PUT'),
        ('legacy-room','/api/rooms','GET'),('legacy-auth','/api/auth/me','GET'),
        ('wrongmethod',f'/api/v2/rooms/{ID}/channels/read-state','PATCH'),
        ('trailing-slash',f'/api/v2/rooms/{ID}/channels/read-state/','GET'),('notfound','/not-found','GET')]
    engine=session_factory().kw['bind'];sql_calls=[];bootstrap=[]
    def initializing(_c,_cu,statement,_p,_ctx,_many):bootstrap.append(statement.split(' ',1)[0])
    event.listen(engine.sync_engine,'before_cursor_execute',initializing)
    try:
        async with engine.connect() as conn:
            from sqlalchemy import text
            assert (await conn.execute(text('SELECT 1'))).scalar_one()==1
    finally:event.remove(engine.sync_engine,'before_cursor_execute',initializing)
    def forbidden(_c,_cu,statement,_params,_ctx,_many):sql_calls.append(statement);raise AssertionError('Anonymous routing probe must execute no SQL')
    event.listen(engine.sync_engine,'before_cursor_execute',forbidden)
    rows=[]
    try:
        for label,path,method in cases:
            expected=await request(baseline,path,method);assert expected==await request(candidate,path,method),(label,'ASGI output mismatch')
            counts={};checkouts={};original=_IncludedRouter._match
            try:
                for mode,app in apps.items():
                    counter=Counter()
                    def counted(self,scope):counter['calls']+=1;return original(self,scope)
                    def checkout(*args):counter['checkout']+=1
                    _IncludedRouter._match=counted
                    event.listen(engine.sync_engine,'checkout',checkout)
                    try:assert await request(app,path,method)==expected
                    finally:event.remove(engine.sync_engine,'checkout',checkout)
                    counts[mode]=counter['calls'];checkouts[mode]=counter['checkout']
            finally:_IncludedRouter._match=original
            for app in apps.values():
                for _ in range(6):assert await request(app,path,method)==expected
            times={'baseline':[],'candidate':[]}
            for repeat in range(6):
                for mode in (('baseline','candidate') if repeat%2==0 else ('candidate','baseline')):
                    started=time.process_time()
                    for _ in range(100):assert await request(apps[mode],path,method)==expected
                    times[mode].append((time.process_time()-started)*1000)
            row={'case':label,'status':expected['status'],'full_ASGI_response_equal':True,'queries':0,
                'native_included_router_match_calls_per_request':counts,'connection_checkouts_per_request':checkouts,'CPU_ms_samples_per100':times,
                'CPU_ms_median_per100':{k:statistics.median(v) for k,v in times.items()},'output_sha256':digest(expected)}
            rows.append(row)
            with journal.open('a') as f:json.dump(row,f);f.write('\n')
            print(json.dumps(row),flush=True)
        assert not sql_calls
        return {'result':'pass','matching_cases':len(matches),'matching_sha256':digest(matches),'URL_reversal_cases':len(inventory),
            'route_inventory':inventory,'OpenAPI_semantic_equal':True,'ASGI_cases':rows,'application_SQL_calls':0,'bootstrap_SQL_operations_outside_timing':bootstrap,'include_order_before':before,'include_order_after':after,
            'candidate_source_sha256':hashlib.sha256((ROOT/'docs/checkpoint-g/sql-7-route-priority-candidate-20261201.py').read_bytes()).hexdigest(),
            'limits':['Prototype executes whole pinned native FastAPI app; sixalternatingCPU batches percase,100anonymousASGI requests each. OwnedPG initialization/SELECT1 outside timing; same sharedpool1+0 for both. Snapshot401 still acquires/releases realRRconnection. Not valid-session/rowdata/network/capacity measurement.',
                'Native match-call counter instrumented separately from CPU samples; no driver/framework patch ships.',
                'Static full/partial/no-match HTTP+WS metadata and URL reversal/OpenAPI semantics checked. Fullbackend/auth/proxy/fault/browser/sourceproof/load still required after adoption.',
                'Hot v2 order changes; legacy/notfound may be slower. Every sample/slowercase retained; no capacity claim.']}
    finally:
        event.remove(engine.sync_engine,'before_cursor_execute',forbidden)
        await engine.dispose()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    assert not args.report.exists()
    from run_checkpoint_g_load import provenance
    current=provenance(True)
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    assert parsed.hostname in ('127.0.0.1','localhost') and parsed.port==55432 and parsed.path=='/ma_soi_ux2'
    name='ma_soi_route_priority_'+uuid4().hex[:12]
    os.environ.update(DATABASE_URL=urlunsplit(parsed._replace(path='/'+name)),DB_POOL_SIZE='1',DB_POOL_MAX_OVERFLOW='0')
    with psycopg.connect(urlunsplit(parsed._replace(scheme='postgresql',path='/postgres')),autocommit=True) as db:
        db.execute(sql.SQL('CREATE DATABASE {} TEMPLATE template0').format(sql.Identifier(name)))
        try:
            result=asyncio.run(measure(args.report.with_suffix('.cases.jsonl')))
        except Exception as error:
            import traceback;traceback.print_exc();result={'result':'fail','error_type':type(error).__name__,'message':str(error)[:800]}
        finally:db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    result['owned_database_dropped']=True
    result.update(provenance=current,source_unchanged=provenance(True)==current,test_source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),capacity_qualified=False)
    with args.report.open('x') as f:json.dump(result,f,indent=2,default=str)
    print(json.dumps({'result':result['result'],'matching_cases':result.get('matching_cases'),'ASGI_cases':len(result.get('ASGI_cases',[])),'error':result.get('message')}),flush=True)
    if result['result']!='pass':raise SystemExit(1)


if __name__=='__main__':main()
