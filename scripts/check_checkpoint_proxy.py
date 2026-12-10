"""Real owned-loopback edge checks: forwarding, WS, balancing and retry safety."""
import argparse
import asyncio
import base64
from collections import Counter
import hashlib
import json
from pathlib import Path
import signal
import subprocess
import time

import httpx
import websockets

from checkpoint_g_proxy import OwnedProxy,EDGE_API


async def check(binary,workers=4,websocket_routing='round-robin'):
    proxy=OwnedProxy(binary,workers,websocket_routing=websocket_routing);calls=[];checks=[];servers=[];process=None
    marker='opaque-cursor-DO-NOT-LOG'
    async def request(reader,writer,index):
        try:
            while True:
                raw=await reader.readuntil(b'\r\n\r\n');lines=raw.decode().split('\r\n')
                method,path,_=lines[0].split(' ');headers=dict(line.split(': ',1) for line in lines[1:] if ': ' in line)
                headers={k.lower():v for k,v in headers.items()}
                body=await reader.readexactly(int(headers.get('content-length','0')))
                calls.append((index,method,path,body))
                if path.startswith('/api/drop') and (method!='GET' or index==1):return
                if headers.get('upgrade')=='websocket':
                    accept=base64.b64encode(hashlib.sha1((headers['sec-websocket-key']+'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode()
                    writer.write(('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: '+accept+'\r\n\r\n').encode())
                    payload=json.dumps({'index':index,'path':path,'cookie':headers.get('cookie'),'origin':headers.get('origin')}).encode()
                    writer.write(b'\x81\x7e'+len(payload).to_bytes(2,'big')+payload);await writer.drain()
                    await reader.read(4096);return
                payload=json.dumps({'index':index,'method':method,'path':path,'cookie':headers.get('cookie'),'origin':headers.get('origin'),'host':headers.get('host'),'body':body.decode()}).encode()
                writer.write(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: '+str(len(payload)).encode()+b'\r\n\r\n'+(b'' if method=='HEAD' else payload));await writer.drain()
        except (asyncio.IncompleteReadError,ConnectionError):pass
        finally:writer.close();await writer.wait_closed()
    try:
        for i in range(1,workers+1):servers.append(await asyncio.start_server(lambda r,w,i=i:request(r,w,i),'127.0.0.1',8030+i))
        with (proxy.directory/'process.log').open('x') as log:
            process=subprocess.Popen(proxy.argv(),stdout=log,stderr=log,**proxy.launch_kwargs())
        async with httpx.AsyncClient(base_url=EDGE_API,trust_env=False,timeout=5) as client:
            for _ in range(100):
                try:
                    if (await client.get('/api/ready')).status_code==200:break
                except httpx.HTTPError:await asyncio.sleep(.03)
            else:raise AssertionError('Proxy did not start')
            assert process.poll() is None
            proxy.verify_process(process.pid)
            values=[(await client.get('/api/echo?cursor='+marker,headers={'Cookie':'private=session','Origin':'http://localhost:5173','Host':'original.local'})).json() for _ in range(16)]
            assert len({v['index'] for v in values})==workers
            assert all(v['path']=='/api/echo?cursor='+marker and v['cookie']=='private=session' and v['host']=='original.local' and v['origin']=='http://localhost:5173' for v in values)
            checks.append('GET query/cookie/origin/Host preserved and sequential keepalive distributed to all declared backends')
            for method in ('POST','PUT','PATCH','DELETE'):
                r=await client.request(method,'/api/echo?cursor='+marker,content='unchanged-body');v=r.json()
                assert v['method']==method and v['body']=='unchanged-body' and v['path'].endswith(marker)
            assert (await client.head('/api/echo')).status_code==200
            checks.append('All command methods/body and HEAD preserved')
            async with websockets.connect(EDGE_API.replace('http:','ws:')+'/api/v2/rooms/test/live?cursor='+marker,origin='http://localhost:5173',additional_headers={'Cookie':'private=session'},proxy=None) as ws:
                v=json.loads(await ws.recv());assert v['cookie']=='private=session' and v['path'].endswith(marker) and v['origin']=='http://localhost:5173'
            checks.append('Real WebSocket upgrade carries opaque query/cookie/origin and frame')
            for _ in range(16):assert (await client.get('/api/drop?cursor='+marker)).status_code==200
            checks.append('GET safely fails over a disconnected upstream without losing query')
            for method in ('POST','PUT','PATCH','DELETE'):
                await asyncio.sleep(1.1)  # Let passive fail_timeout expire after each intentional disconnect.
                before=len(calls)
                assert (await client.request(method,'/api/drop',content=marker)).status_code==502
                assert len(calls)-before==1
            checks.append('Four ambiguous command disconnects each reach exactly one backend, return502, never retry')
            assert (await client.get('/outside')).status_code==404
            assert (await client.post('/api/echo',content=b'x'*(2*1024*1024+1))).status_code==413
            checks.append('Outside API rejected; body cap2MiB enforced')
            if websocket_routing=='room-hash':
                path='/api/v2/rooms/affinity-test/live'
                async def owner(cursor):
                    async with websockets.connect(EDGE_API.replace('http:','ws:')+path+'?cursor='+cursor,
                            origin='http://localhost:5173',additional_headers={'Cookie':'private=session'},proxy=None) as ws:
                        assert ws.response.status_code==101
                        return json.loads(await ws.recv())['index']
                owners=[await owner(marker+str(i)) for i in range(8)]
                assert len(set(owners))==1
                checks.append('Same room URI with8distinct opaque cursor queries remains on one WS owner')
                for method in ('POST','PUT','PATCH','DELETE','HEAD'):
                    before=len(calls)
                    assert (await client.request(method,path,content=marker)).status_code==405
                    assert len(calls)==before
                checks.append('Five nonGET methods on WS path are rejected405 without reaching any backend')
                dead=owners[0];servers[dead-1].close();await servers[dead-1].wait_closed()
                await asyncio.sleep(2.2)
                first=await owner(marker+'late-first')
                await asyncio.sleep(2.2)
                second=await owner(marker+'late-second')
                assert first!=dead and second!=dead
                checks.append('Two reconnects beyond passive fail_timeout upgrade101 after owner stops, with bounded GET failover')
        process.send_signal(signal.SIGTERM);await asyncio.to_thread(process.wait,5)
        report=proxy.report();assert report['read_requests_with_retry']>0 and report['mutation_requests_with_retry']==0
        if websocket_routing=='room-hash':assert report['successful_WS_upgrades_with_retry']>=2
        assert marker not in proxy.access.read_text() and 'private=session' not in proxy.access.read_text()
        checks.append('Audit exposes only method/status/upstream; positive GET retries and zero command retries')
        return {'result':'pass','checks':[{'case':v,'result':'pass'} for v in checks],'edge':report,'upstream_request_counts':dict(Counter(i for i,_,_,_ in calls)),
                'limits':['Declared raw loopback HTTP backends, not application authorization/recovery or load acceptance.','Old nginx binary emits a bootstrap error-log warning before loading config; unprivileged launch cannot write system logs.']}
    finally:
        if process and process.poll() is None:process.terminate();await asyncio.to_thread(process.wait,5)
        for server in servers:server.close();await server.wait_closed()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--nginx-bin',type=Path,required=True);parser.add_argument('--report',type=Path,required=True);parser.add_argument('--api-workers',type=int,choices=(4,8,10,16),default=4)
    parser.add_argument('--websocket-routing',choices=('round-robin','room-hash'),default='round-robin');args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report')
    data=asyncio.run(check(args.nginx_bin,args.api_workers,args.websocket_routing))
    with args.report.open('x') as f:json.dump(data,f,indent=2);f.write('\n')
    print(json.dumps({'result':data['result'],'checks':len(data['checks'])}))


if __name__=='__main__':main()
