"""Stdio HTTPX worker for the owned load fixture; has no database credentials."""
import asyncio
import base64
from collections import Counter
from contextlib import AsyncExitStack
import ctypes
import hashlib
import json
import os
from pathlib import Path
import signal
import sys

import httpx

from checkpoint_g_http_transport import FRAME_LIMIT, RESPONSE_LIMIT, decode_packet, encode_packet
from checkpoint_g_runner import RunnerProbe


class WorkerLoop:
    def __init__(self, reader, writer, config):
        self.reader,self.writer,self.config=reader,writer,config
        self.output_lock=asyncio.Lock();self.tasks={};self.completions=set();self.clients={}
        self.started=0;self.completed=0;self.entered=0;self.errors=Counter();self.closed_clients=False
        self.shard_counts={}
        self.stack=AsyncExitStack();self.probe=RunnerProbe()
        self.directory=Path(config['directory'])
        if (config.get('op')!='configure' or config['owner_pid']!=os.getppid()
                or self.directory.parent!=Path('/tmp') or not self.directory.name.startswith('ma-soi-http-transport-')
                or not self.directory.is_dir() or self.directory.is_symlink()):
            raise ValueError('Not an owned HTTP transport directory/parent')
        url=httpx.URL(config['base_url'])
        if url.scheme!='http' or url.host not in ('127.0.0.1','localhost') or url.userinfo:
            raise ValueError('Only loopback HTTP is allowed')
        if sys.platform=='linux':
            libc=ctypes.CDLL(None,use_errno=True)
            if libc.prctl(1,signal.SIGTERM)!=0:raise OSError(ctypes.get_errno(),'Cannot set parent-death signal')
            if config['owner_pid']!=os.getppid():raise RuntimeError('HTTP owner exited during startup')

    @property
    def database_env_present(self):
        return any(key in os.environ for key in ('DATABASE_URL','DB_POOL_SIZE','DB_MAX_OVERFLOW','CHAT_CURSOR_KEYS'))

    async def send(self, value):
        async with self.output_lock:
            self.writer.write(encode_packet(value));await self.writer.drain()

    def pools(self):
        values=[]
        for index,client in sorted(self.clients.items()):
            pool=client._transport._pool
            values.append({'index':index,'max_connections':pool._max_connections,
                'max_keepalive_connections':pool._max_keepalive_connections,'keepalive_expiry':pool._keepalive_expiry})
        return values

    async def start(self):
        if self.database_env_present:raise ValueError('HTTP process received database/session-key credentials')
        await self.stack.enter_async_context(self.probe)
        for shard in self.config['shards']:
            if type(shard) is not int or shard in self.clients:raise ValueError('Invalid HTTP shard allocation')
            client=httpx.AsyncClient(base_url=self.config['base_url'],trust_env=False,timeout=self.config['timeout'],
                limits=httpx.Limits(max_connections=self.config['max_connections'],
                    max_keepalive_connections=self.config['max_keepalive_connections'],
                    keepalive_expiry=self.config['keepalive_expiry']))
            self.clients[shard]=await self.stack.enter_async_context(client)
            self.shard_counts[shard]={'started':0,'entered':0,'completed':0,'current':0,'peak':0}
        await self.send({'kind':'ready','index':self.config['index'],'pid':os.getpid(),
                         'database_env_present':self.database_env_present,'pools':self.pools()})

    async def perform(self, packet):
        self.entered+=1
        counts=self.shard_counts[packet['shard']]
        counts['entered']+=1;counts['current']+=1;counts['peak']=max(counts['peak'],counts['current'])
        try:return await self.perform_http(packet)
        finally:counts['current']-=1

    async def perform_http(self, packet):
        if packet['shard'] not in self.clients:raise ValueError('Request assigned to unowned shard')
        url=packet['url']
        if not isinstance(url,str) or not url.startswith('/') or url.startswith('//'):
            raise ValueError('Only relative fixture paths are allowed')
        options={'json':packet['json'],'params':packet['params'],'headers':packet['headers'],
                 'extensions':{'checkpoint_g_runner_probe':self.probe if packet['probe'] else None}}
        if 'timeout' in packet:options['timeout']=httpx.Timeout(**packet['timeout'])
        response=await self.clients[packet['shard']].request(packet['method'],url,**options)
        if len(response.content)>RESPONSE_LIMIT:raise ValueError('HTTP response exceeds bounded IPC contract')
        return {'kind':'response','status':response.status_code,
            'headers':[(k.decode('latin1'),v.decode('latin1')) for k,v in response.headers.raw],
            'body':base64.b64encode(response.content).decode('ascii')}

    def launch(self, packet):
        identity=packet['id']
        if type(identity) is not int or identity in self.tasks:raise ValueError('Invalid/duplicate HTTP request ID')
        shard=packet['shard']
        if type(shard) is not int or shard not in self.clients:raise ValueError('Unowned HTTP request shard')
        self.shard_counts[shard]['started']+=1
        self.started+=1
        task=asyncio.create_task(self.perform(packet));self.tasks[identity]=task
        def finished(result):
            completion=asyncio.create_task(self.finish(identity,result,shard))
            self.completions.add(completion);completion.add_done_callback(self.completions.discard)
        task.add_done_callback(finished)

    async def finish(self, identity, task, shard):
        self.tasks.pop(identity,None);self.completed+=1
        self.shard_counts[shard]['completed']+=1
        if task.cancelled():
            self.errors['CancelledError']+=1;reply={'kind':'cancelled'}
        else:
            error=task.exception()
            if error:
                self.errors[type(error).__name__]+=1
                reply={'kind':'error','error_type':type(error).__name__,
                    'reason':'premature_close' if isinstance(error,httpx.RemoteProtocolError)
                        and str(error)=='Server disconnected without sending a response.' else 'request_error'}
            else:reply=task.result()
        await self.send({**reply,'id':identity})

    def profile(self):
        return {'index':self.config['index'],'pid':os.getpid(),'nonce':self.config['nonce'],
            'event_loop':self.probe.event_loop,
            'database_env_present':self.database_env_present,'pools':self.pools(),
            'requests_started':self.started,'requests_completed':self.completed,'HTTP_calls_entered':self.entered,
            'request_errors':dict(self.errors),'request_tasks_at_snapshot':len(self.tasks),
            'closed_clients':all(c.is_closed for c in self.clients.values()),
            'shard_requests':[{'index':index,**counts} for index,counts in sorted(self.shard_counts.items())],
            'current_waiters':self.probe.waiters,'peak_waiters':self.probe.peak_waiters,
            'peak_fds':self.probe.peak_fds,'pool_wait_errors':dict(self.probe.errors),
            'metrics':{'client_pool_wait_all':self.probe.wait.report(include_samples=True),
                'client_pool_wait_blocked':self.probe.blocked.report(include_samples=True),
                'event_loop_lag':self.probe.lag.report(include_samples=True)},
            'limits':['Raw complete per-process samples; no URL, request body, cookie, cursor or response is retained.',
                      'Current/peak waiters belong to this process; peaks across processes are not simultaneous.',
                      'Per-shard current/peak counts are HTTP coroutines including response encoding, not actual occupied connections.']}

    async def snapshot(self, identity):
        filename=f'profile-{self.config["index"]}-{identity}.json';path=self.directory/filename
        raw=json.dumps(self.profile(),separators=(',',':')).encode()
        with path.open('xb') as output:output.write(raw)
        await self.send({'kind':'profile','id':identity,'file':filename,'bytes':len(raw),
                         'sha256':hashlib.sha256(raw).hexdigest()})

    async def stop_requests(self):
        for task in list(self.tasks.values()):task.cancel()
        await asyncio.gather(*list(self.tasks.values()),return_exceptions=True)
        # Includes tasks cancelled before their coroutine ever started.
        await asyncio.sleep(0)
        while self.completions:await asyncio.gather(*list(self.completions),return_exceptions=True)

    async def run(self):
        try:
            await self.start()
            while raw:=await self.reader.readline():
                packet=decode_packet(raw);operation=packet.get('op')
                if operation=='request':self.launch(packet)
                elif operation=='cancel':
                    task=self.tasks.get(packet['target'])
                    if task:task.cancel()
                    else:
                        # The caller can cancel while still waiting to write its
                        # packet, or after its result was sent. Acknowledge both;
                        # never create/retry a request just to answer cancellation.
                        await self.send({'kind':'cancelled','id':packet['target'],'not_active':True})
                elif operation=='snapshot':await self.snapshot(packet['id'])
                elif operation=='close':
                    await self.stop_requests();await self.stack.aclose();await self.snapshot(packet['id']);return
                else:raise ValueError('Unknown HTTP transport operation')
        finally:
            await self.stop_requests();await self.stack.aclose()


async def main():
    loop=asyncio.get_running_loop();reader=asyncio.StreamReader(limit=FRAME_LIMIT)
    await loop.connect_read_pipe(lambda:asyncio.StreamReaderProtocol(reader),sys.stdin.buffer)
    transport,protocol=await loop.connect_write_pipe(asyncio.streams.FlowControlMixin,sys.stdout.buffer)
    writer=asyncio.StreamWriter(transport,protocol,None,loop)
    try:
        config=decode_packet(await reader.readline())
        await WorkerLoop(reader,writer,config).run()
    finally:writer.close()


if __name__=='__main__':
    try:asyncio.run(main())
    except Exception as error:
        # Exception strings can contain private URLs/query values. Never log them.
        print('Owned HTTP worker failed: '+type(error).__name__,file=sys.stderr)
        raise SystemExit(2)
