"""HTTP guard trust boundaries and ASGI error/stream lifecycle remain observable."""
import asyncio
from types import SimpleNamespace

import pytest
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse

from app.http_guard import RequestGuardMiddleware


class Recorder:
    def __init__(self, fail=None):
        self.metrics=[];self.logs=[];self.fail=fail;self.record_calls=0
    def record(self,*args):
        self.record_calls+=1
        if self.fail=='metrics':raise RuntimeError('Metrics failed')
        self.metrics.append(args)
    def _log(self,level,*args):
        if self.fail=='logger':raise RuntimeError('Logger failed')
        self.logs.append((level,*args))
    def debug(self,*args):self._log('debug',*args)
    def warning(self,*args):self._log('warning',*args)
    def error(self,*args):self._log('error',*args)


def scope(method='GET',path='/api/items/private-id',origin=None):
    return {'type':'http','http_version':'1.1','asgi':{'version':'3.0','spec_version':'2.4'},
        'scheme':'http','server':('test',80),'client':('127.0.0.1',1),'root_path':'',
        'path':path,'query_string':b'q=private-query','method':method,
        'headers':[(b'host',b'test'),(b'cookie',b'secret-cookie')]+([(b'origin',origin.encode())] if origin else [])}


async def invoke(inner, recorder, *, request_scope=None, send_failure=None, cancel_ready=None):
    messages=[];received=[];done=asyncio.Event();sent=False
    async def receive():
        nonlocal sent
        received.append(True)
        if not sent:
            sent=True;return {'type':'http.request','body':b'Original request','more_body':False}
        await done.wait();return {'type':'http.disconnect'}
    async def send(message):
        if send_failure and message['type']==send_failure[0]:raise send_failure[1]
        messages.append({**message,'headers':list(message['headers'])} if 'headers' in message else {**message})
        if message['type']=='http.response.body' and not message.get('more_body',False):done.set()
    guard=RequestGuardMiddleware(inner,origin_check=lambda value:value=='yes',metrics=recorder,logger=recorder,timer=lambda:1.)
    task=asyncio.create_task(guard(request_scope or scope(),receive,send))
    if cancel_ready:
        await cancel_ready.wait();task.cancel()
    error=None
    try:await task
    except BaseException as exc:error=exc
    finally:done.set()
    return messages,error,received


def test_guard_preserves_stream_headers_overrides_and_header_ready_metrics():
    async def run():
        rec=Recorder();upstream=[]
        async def inner(s,receive,send):
            s['route']=SimpleNamespace(path='/api/items/{item_id}')
            async def chunks():
                yield b'one';await asyncio.sleep(0);yield b'two'
            response=StreamingResponse(chunks(),status_code=201)
            response.raw_headers.extend([(b'cache-control',b'private'),(b'set-cookie',b'a=1'),(b'set-cookie',b'b=2')])
            old=list(response.raw_headers)
            await response(s,receive,send)
            assert response.raw_headers==old
            upstream.append(True)
        messages,error,_=await invoke(inner,rec)
        assert error is None and upstream==[True]
        assert b''.join(m.get('body',b'') for m in messages)==b'onetwo'
        headers=messages[0]['headers']
        assert headers.count((b'cache-control',b'private'))==1
        assert [(k,v) for k,v in headers if k==b'set-cookie']==[(b'set-cookie',b'a=1'),(b'set-cookie',b'b=2')]
        assert (b'x-content-type-options',b'nosniff') in headers and (b'referrer-policy',b'no-referrer') in headers
        assert rec.metrics==[('GET','/api/items/{item_id}',201,0.)]
        assert rec.logs==[('debug','HTTP %s %s %d','GET','/api/items/{item_id}',201)]
    asyncio.run(run())


@pytest.mark.parametrize('stage',('before','after','midbody'))
def test_guard_propagates_app_error_and_preserves_existing_response_completion(stage):
    async def run():
        rec=Recorder();failure=ValueError('Application failure')
        async def inner(s,receive,send):
            s['route']=SimpleNamespace(path='/api/items/{item_id}')
            if stage!='before':await send({'type':'http.response.start','status':200,'headers':[]})
            if stage=='midbody':await send({'type':'http.response.body','body':b'partial','more_body':True})
            raise failure
        messages,error,_=await invoke(inner,rec)
        assert error is failure and len(rec.metrics)==1 and len(rec.logs)==1
        if stage=='before':
            assert not messages and rec.metrics[0][2]==500
        else:
            assert rec.metrics[0][2]==200
            assert messages[-1]=={'type':'http.response.body','body':b'','more_body':False}
            assert b''.join(m.get('body',b'') for m in messages)==(b'partial' if stage=='midbody' else b'')
    asyncio.run(run())


@pytest.mark.parametrize('component',('metrics','logger'))
def test_observer_error_before_headers_never_emits_a_body_without_response_start(component):
    async def run():
        rec=Recorder(fail=component)
        async def inner(s,receive,send):await Response('Original body')(s,receive,send)
        messages,error,_=await invoke(inner,rec)
        assert isinstance(error,RuntimeError) and not messages and rec.record_calls==1
    asyncio.run(run())


@pytest.mark.parametrize('kind',('headers','body','stream-body'))
def test_guard_keeps_original_downstream_failure_without_completing_broken_send(kind):
    async def run():
        rec=Recorder();failure=OSError('Connection unavailable')
        async def inner(s,receive,send):
            if kind=='stream-body':
                async def chunks():yield b'chunk'
                response=StreamingResponse(chunks())
            else:response=Response('Body')
            await response(s,receive,send)
        event='http.response.start' if kind=='headers' else 'http.response.body'
        messages,error,_=await invoke(inner,rec,send_failure=(event,failure))
        assert error is failure and len(rec.metrics)==1
        assert not any(m['type']=='http.response.body' for m in messages)
    asyncio.run(run())


@pytest.mark.parametrize('after_headers',(False,True))
def test_guard_propagates_cancellation_and_records_once(after_headers):
    async def run():
        rec=Recorder();ready=asyncio.Event();cleaned=[]
        async def inner(s,receive,send):
            try:
                if after_headers:await send({'type':'http.response.start','status':200,'headers':[]})
                ready.set();await asyncio.Event().wait()
            finally:cleaned.append(True)
        messages,error,_=await invoke(inner,rec,cancel_ready=ready)
        assert isinstance(error,asyncio.CancelledError) and cleaned==[True]
        assert len(rec.metrics)==1 and rec.metrics[0][2]==(200 if after_headers else 500)
        assert not any(m['type']=='http.response.body' for m in messages)
    asyncio.run(run())


@pytest.mark.parametrize('protocol',('websocket','lifespan'))
def test_non_http_protocols_keep_original_scope_and_io(protocol):
    async def run():
        rec=Recorder();seen=[];s={'type':protocol}
        async def receive():return {'type':protocol+'.disconnect'}
        async def send(message):pass
        async def inner(a,b,c):seen.append((a,b,c))
        guard=RequestGuardMiddleware(inner,origin_check=lambda _:False,metrics=rec,logger=rec)
        await guard(s,receive,send)
        assert len(seen)==1 and seen[0][0] is s and seen[0][1] is receive and seen[0][2] is send
        assert not rec.metrics and not rec.logs
    asyncio.run(run())


def test_parallel_requests_do_not_share_origin_status_path_or_body_state():
    async def run():
        rec=Recorder()
        async def inner(s,receive,send):
            s['route']=SimpleNamespace(path='/api/items/{item_id}')
            body=await Request(s,receive).body()
            await asyncio.sleep(0)
            await Response(body,status_code=201)(s,receive,send)
        async def one(i):
            allowed=i%2==0
            messages,error,received=await invoke(inner,rec,request_scope=scope('POST','/api/items/'+str(i),'yes' if allowed else 'no'))
            assert error is None and messages[0]['status']==(201 if allowed else 403)
            assert bool(received)==allowed
            return messages[0]['status']
        statuses=await asyncio.gather(*(one(i) for i in range(32)))
        assert statuses.count(201)==statuses.count(403)==16 and len(rec.metrics)==32
        assert sum(row[1]=='unmatched' for row in rec.metrics)==16
        assert 'private-query' not in repr(rec.logs) and 'secret-cookie' not in repr(rec.logs)
    asyncio.run(run())
