"""Controlled Uvicorn/HTTPX idle-expiry boundary; no game service or database."""
import argparse
import asyncio
from collections import Counter
import json
from pathlib import Path
import socket
import threading

import httpx
import uvicorn


async def exercise(protocol='auto',loop='auto'):
    seen={'requests':0}
    async def app(scope,receive,send):
        assert scope['type']=='http';seen['requests']+=1
        seen['server_loop']=type(asyncio.get_running_loop()).__module__+'.'+type(asyncio.get_running_loop()).__name__
        await send({'type':'http.response.start','status':200,'headers':[(b'content-length',b'2')]})
        await send({'type':'http.response.body','body':b'OK'})
    listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen()
    port=listener.getsockname()[1];config=uvicorn.Config(app,http=protocol,loop=loop,lifespan='off',
        access_log=False,log_level='error',timeout_keep_alive=.020)
    server=uvicorn.Server(config)
    thread=threading.Thread(target=lambda:server.run(sockets=[listener]),daemon=True);thread.start()
    cases=[]
    try:
        for _ in range(200):
            if server.started:break
            assert thread.is_alive(),'Owned server stopped';await asyncio.sleep(.01)
        else:raise AssertionError('Owned server did not start')
        for label,expiry in [('equal-1',.020),('margin-1',.016),('equal-2',.020),('margin-2',.016)]:
            errors=Counter();success=0;before=seen['requests']
            async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}',trust_env=False,timeout=2,
                    limits=httpx.Limits(max_connections=1,max_keepalive_connections=1,keepalive_expiry=expiry)) as client:
                for index in range(200):
                    await asyncio.sleep([.018,.0185,.019,.0195,.020][index%5])
                    try:
                        response=await client.get('/');assert response.status_code==200;success+=1
                    except httpx.HTTPError as error:errors[type(error).__name__]+=1
            cases.append({'label':label,'attempts':200,'client_expiry_seconds':expiry,
                'successes':success,'transport_errors':dict(errors),'requests_seen_by_server':seen['requests']-before})
        assert all(not c['transport_errors'] and c['successes']==200 for c in cases if c['label'].startswith('margin'))
        return {'result':'pass','reproduced_equal_expiry_transport_error':any(c['transport_errors'] for c in cases if c['label'].startswith('equal')),
            'cases':cases,'server_expiry_seconds':.020,'hidden_retries':0,
            'server_http_protocol':config.http_protocol_class.__name__,'server_loop':seen['server_loop'],
            'installed_defaults_seconds':{'HTTPX_client':httpx.Limits().keepalive_expiry,
                'Uvicorn_server':uvicorn.Config(app).timeout_keep_alive},
            'limits':['Accelerated deadline-boundary experiment on a separate server thread; not production workload latency.',
                'Demonstrates a mechanism for premature connection close, not proof of the historical smoke failure cause.',
                'Expiry margin reduces this controlled race; it does not eliminate every transport/network error.']}
    finally:
        server.should_exit=True;await asyncio.to_thread(thread.join,3);listener.close()
        assert not thread.is_alive(),'Owned server thread did not stop'


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--protocol',choices=('auto','h11','httptools'),default='auto')
    parser.add_argument('--loop',choices=('auto','asyncio','uvloop'),default='auto');args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report')
    result=asyncio.run(exercise(args.protocol,args.loop))
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps(result))


if __name__=='__main__':main()
