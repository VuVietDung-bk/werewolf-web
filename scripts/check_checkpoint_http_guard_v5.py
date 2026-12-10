"""Compare actual legacy dispatch with pureASGI candidate, without changing app."""
import argparse
import asyncio
import hashlib
import importlib.util
import inspect
import json
import os
from pathlib import Path
import statistics
import time
from types import SimpleNamespace

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response, StreamingResponse

ROOT=Path(__file__).resolve().parents[1]


class Recorder:
    def __init__(self,*,fail_metrics=False,fail_logs=False):self.metrics=[];self.logs=[];self.fail_metrics=fail_metrics;self.fail_logs=fail_logs
    def record(self,*args):
        if self.fail_metrics:raise RuntimeError("Synthetic metrics failure")
        self.metrics.append(args)
    def debug(self,*args):
        if self.fail_logs:raise RuntimeError("Synthetic logger failure")
        self.logs.append(('debug',*args))
    def warning(self,*args):
        if self.fail_logs:raise RuntimeError("Synthetic logger failure")
        self.logs.append(('warning',*args))
    def error(self,*args):
        if self.fail_logs:raise RuntimeError("Synthetic logger failure")
        self.logs.append(('error',*args))


class Quiet:
    def record(self,*args):pass
    def debug(self,*args):pass
    def warning(self,*args):pass
    def error(self,*args):pass


def scope_for(case):
    headers=[(b'host',b'test'),(b'cookie',b'ma_soi_session=private-cookie')]
    if case.get('origin') is not None:headers.append((b'origin',case['origin'].encode()))
    headers.extend(case.get('request_headers',[]))
    return {'type':'http','http_version':'1.1','method':case.get('method','GET'),
        'scheme':'http','server':('test',80),'client':('127.0.0.1',1234),
        'root_path':case.get('root_path',''),'path':case.get('path','/api/rooms/private-room'),
        'query_string':b'search=private-query','headers':headers,'asgi':{'version':'3.0','spec_version':'2.4'}}


async def invoke(app,case,*,check_cancel=False):
    messages=[];body=case.get('body_parts',[b'first',b'last']);at=0;done=asyncio.Event();scope=scope_for(case)
    async def receive():
        nonlocal at
        if at<len(body):
            data=body[at];at+=1;return {'type':'http.request','body':data,'more_body':at<len(body)}
        await done.wait();return {'type':'http.disconnect'}
    async def send(message):
        if case.get('send_error_stage') == message['type']:
            raise OSError('Synthetic downstream send failed')
        copied={**message}
        if 'headers' in copied:copied['headers']=list(copied['headers'])
        messages.append(copied)
        if message['type']=='http.response.body' and not message.get('more_body',False):done.set()
    task=asyncio.create_task(app(scope,receive,send))
    if check_cancel:
        await case['started'].wait();task.cancel()
    error=None
    try:await task
    except BaseException as exc:error=type(exc).__name__
    finally:done.set()
    starts=[m for m in messages if m['type']=='http.response.start']
    return {'status':starts[0]['status'] if starts else None,
        'headers':starts[0]['headers'] if starts else [],
        'body':b''.join(m.get('body',b'') for m in messages if m['type']=='http.response.body'),
        'complete':any(m['type']=='http.response.body' and not m.get('more_body',False) for m in messages),
        'error':error,'body_receive_calls':at}


def inner_for(case,observations,*,check_headers=False):
    async def inner(scope,receive,send):
        observations['entered']+=1
        scope['route']=SimpleNamespace(path=case.get('route','/api/rooms/{room_id}'))
        variant=case.get('variant','normal')
        if variant=='error-before':raise ValueError('Synthetic beforeheaders')
        if variant=='cancel-before':
            case['started'].set();await asyncio.Event().wait()
        if case.get('consume_body'):
            chunks=[]
            while True:
                m=await receive();chunks.append(m.get('body',b''))
                if not m.get('more_body',False):break
            observations['received'].append(b''.join(chunks))
        if variant in ('error-after','error-mid-body','error-after-body','cancel-after'):
            await send({'type':'http.response.start','status':200,'headers':[]})
            if variant=='error-mid-body':
                await send({'type':'http.response.body','body':b'Partial body','more_body':True})
                raise ValueError('Synthetic midbody')
            if variant=='error-after-body':
                await send({'type':'http.response.body','body':b'Complete body','more_body':False})
                raise ValueError('Synthetic afterbody')
            if variant=='error-after':raise ValueError('Synthetic afterheaders')
            case['started'].set();await asyncio.Event().wait()
        headers=case.get('response_headers',[])
        if variant=='stream':
            async def chunks():
                for data in (b'first ',b'second ',b'last'):
                    yield data;await asyncio.sleep(0)
            response=StreamingResponse(chunks(),status_code=case.get('status',200))
        else:
            response=Response(content='JSON fixture 🌙',status_code=case.get('status',200))
        response.raw_headers.extend(headers)
        original=list(response.raw_headers)
        await response(scope,receive,send)
        if check_headers:
            assert original==response.raw_headers,'Candidate mutated upstream Response headers'
    return inner


async def measure(journal):
    from app import main
    from app.auth import origin_allowed
    from check_checkpoint_sql3_plans import source_hash
    old_hash=source_hash()
    path=ROOT/'docs/checkpoint-g/sql-7-http-guard-candidate-v2-20261130.py'
    spec=importlib.util.spec_from_file_location('guard_candidate',path);candidate=importlib.util.module_from_spec(spec);spec.loader.exec_module(candidate)
    legacy_code=inspect.getsource(main.check_write_origin);legacy_code=legacy_code[legacy_code.index('async def '):]
    def wrap(mode,case,recorder,observations,*,timed=False):
        app=inner_for(case,observations,check_headers=mode=='candidate');timer=time.perf_counter if timed else lambda:1.0
        if mode=='candidate':return candidate.RequestGuardMiddleware(app,origin_check=origin_allowed,metrics=recorder,logger=recorder,timer=timer)
        namespace={'time':SimpleNamespace(perf_counter=timer),'Response':Response,'Request':main.Request,
            'origin_allowed':origin_allowed,'http_metrics':recorder,'access_logger':recorder}
        exec(compile(legacy_code,'<legacy-guard>','exec'),namespace)
        return BaseHTTPMiddleware(app,dispatch=namespace['check_write_origin'])
    cases=[]
    for method in ('GET','HEAD','OPTIONS','POST','PUT','PATCH','DELETE','CUSTOM'):
        for origin in (None,'null','https://game.example','https://game.example.attacker.test','http://game.example','https://game.example:443'):
            cases.append((method+':'+str(origin),dict(method=method,origin=origin,consume_body=True)))
    cases.extend([
        ('duplicate-origin-first-bad',dict(method='POST',origin='null',request_headers=[(b'origin',b'https://game.example')],consume_body=True)),
        ('duplicate-origin-first-good',dict(method='POST',origin='https://game.example',request_headers=[(b'origin',b'null')],consume_body=True)),
        *[(f'status{s}',dict(status=s)) for s in (204,304,400,401,403,404,422,429,500,503)],
        ('explicitheaders',dict(response_headers=[(b'x-content-type-options',b'custom'),(b'referrer-policy',b'same-origin'),(b'cache-control',b'private,max-age=1'),(b'set-cookie',b'a=one'),(b'set-cookie',b'b=two')])),
        ('empty-header-overrides',dict(response_headers=[(b'cache-control',b''),(b'referrer-policy',b'')])),
        ('non-api',dict(path='/public/secret-path',route='unmatched')),
        ('bare-api',dict(path='/api')),
        ('root-path',dict(path='/mounted/api/items/secret',root_path='/mounted')),
        ('unicode-path',dict(path='/api/đường-riêng',route='/api/{value}')),
        ('metrics-get-skipped',dict(path='/internal/metrics')),
        ('metrics-denied-skipped',dict(method='POST',path='/internal/metrics',origin=None)),
        ('stream',dict(variant='stream')),
        ('error-before',dict(variant='error-before')),
        ('error-after',dict(variant='error-after')),
        ('error-mid-body',dict(variant='error-mid-body')),
        ('error-after-body',dict(variant='error-after-body')),
        ('send-error-headers',dict(send_error_stage='http.response.start')),
        ('send-error-body',dict(send_error_stage='http.response.body')),
        ('send-error-stream-body',dict(variant='stream',send_error_stage='http.response.body')),
        ('metrics-error-before-wire',dict(metrics_error=True)),
        ('logger-error-before-wire',dict(logger_error=True)),
        ('cancel-before',dict(variant='cancel-before')),
        ('cancel-after',dict(variant='cancel-after')),
    ])
    results=[];mismatches=[]
    for label,case in cases:
        outputs={}
        for mode in ('baseline','candidate'):
            case=dict(case)
            if case.get('variant','').startswith('cancel'):case['started']=asyncio.Event()
            rec=Recorder(fail_metrics=case.get('metrics_error',False),fail_logs=case.get('logger_error',False));obs={'entered':0,'received':[]};app=wrap(mode,case,rec,obs)
            out=await invoke(app,case,check_cancel='started' in case)
            outputs[mode]=(out,rec.metrics,rec.logs,obs)
        equal=outputs['baseline']==outputs['candidate']
        if not equal:
            mismatches.append({'case':label,'baseline':repr(outputs['baseline'])[:3000],'candidate':repr(outputs['candidate'])[:3000]})
        wire,metrics,logs,obs=outputs['candidate']
        assert all('private-' not in repr(entry) for entry in logs)
        if wire['status']==403 and obs['entered']==0:assert wire['body_receive_calls']==0
        row={'case':label,'wire_body_headers_status_error_metrics_log_parity':equal,'status':wire['status'],
            'error':wire['error'],'metrics_count':len(metrics),'handler_entered':obs['entered']}
        results.append(row)
        with journal.open('a') as f:json.dump(row,f);f.write('\n')
    # Non-HTTP protocols bypass exactly the same objects and messages.
    for kind in ('websocket','lifespan'):
        for mode in ('baseline','candidate'):
            observed=[];rec=Recorder()
            async def inner(scope,receive,send):observed.append((scope,receive,send))
            async def receive():return {'type':kind+'.disconnect'}
            async def send(_message):pass
            scope={'type':kind};case={};obs={'entered':0,'received':[]}
            app=wrap(mode,case,rec,obs);app.app=inner
            await app(scope,receive,send)
            assert observed==[(scope,receive,send)] and not rec.metrics and not rec.logs
    samples=[]
    for label,case in [('get',{}),('write',dict(method='POST',origin='https://game.example',consume_body=True)),
        ('denied',dict(method='POST',origin='null')),('stream',dict(variant='stream'))]:
        for concurrent in (1,32):
            times={'baseline':[],'candidate':[]}
            for repeat in range(6):
                for mode in (('baseline','candidate') if repeat%2==0 else ('candidate','baseline')):
                    obs={'entered':0,'received':[]};app=wrap(mode,case,Quiet(),obs,timed=True)
                    # Warm each wrapper before the timed batch.
                    await invoke(app,case)
                    began=time.process_time()
                    for _ in range(320//concurrent):await asyncio.gather(*(invoke(app,case) for _ in range(concurrent)))
                    elapsed=(time.process_time()-began)*1000
                    times[mode].append(elapsed)
            row={'case':label,'parallel_requests':concurrent,'requests_per_sample':320,'CPU_ms_samples':times,
                'CPU_ms_median':{k:statistics.median(v) for k,v in times.items()}}
            samples.append(row);print(json.dumps(row),flush=True)
    assert source_hash()==old_hash
    return {'result':'fail' if mismatches else 'pass','cases':results,'behavior_mismatches':mismatches,'protocol_bypass_checks':4,'CPU_batches':samples,
        'candidate_source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'backend_source_sha256':old_hash,
        'source_unchanged':True,'limits':['Synthetic in-processASGI, not DB/HTTPnetwork/loadqualification. Sixalternating samples, all slowercases retained.','Compare normalizedwire body/status/header bytes, not internal stream chunk framing. Both preserve orderedstream body and originalheaders.','Metrics use fixedclock for semantics; CPU batches useprocessCPU withrealguardtimer. Headerready metric remains separate from stream duration.']}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    if args.report.exists():p.error('Choose a new report')
    os.environ['APP_ORIGINS']='https://game.example'
    try:result=asyncio.run(measure(args.report.with_suffix('.cases.jsonl')))
    except BaseException as error:
        import traceback;traceback.print_exc();result={'result':'fail','type':type(error).__name__,'error':str(error)[:3000]}
    result['test_source_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps({'result':result['result'],'cases':len(result.get('cases',[])),'error':result.get('error')}),flush=True)
    if result['result']!='pass':raise SystemExit(1)


if __name__=='__main__':main()
