"""Owned HTTP-only subprocesses for the checkpoint runner, never production code.

Actor models, WebSockets, intent clocks and database audits stay in the parent.
Every HTTPX pool keeps its original global shard and connection limits.
"""
import asyncio
import base64
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
from uuid import uuid4

import httpx

FRAME_LIMIT = 16 * 1024 * 1024
RESPONSE_LIMIT = 8 * 1024 * 1024
PENDING_LIMIT = 4096
WORKER_SCRIPT = Path(__file__).with_name('checkpoint_g_http_worker.py')
HTTP_ERRORS = frozenset({'ConnectError','ReadError','WriteError','CloseError','PoolTimeout',
    'ConnectTimeout','ReadTimeout','WriteTimeout','RemoteProtocolError','LocalProtocolError',
    'ProxyError','UnsupportedProtocol','DecodingError','TooManyRedirects'})


def encode_packet(value):
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',',':')).encode() + b'\n'
    if len(raw) > FRAME_LIMIT: raise ValueError('HTTP transport frame limit exceeded')
    return raw


def decode_packet(raw):
    if not raw or len(raw) > FRAME_LIMIT or not raw.endswith(b'\n'):
        raise ValueError('Invalid HTTP transport frame')
    value = json.loads(raw)
    if not isinstance(value, dict): raise ValueError('HTTP transport packet must be an object')
    return value


@dataclass
class TransportResponse:
    status_code: int
    headers: httpx.Headers
    content: bytes

    def json(self, **kwargs):
        return json.loads(self.content, **kwargs)

    @property
    def text(self):
        # Canonical fixture endpoints return UTF-8 JSON. Bytes are retained for
        # JSON BOM handling and to avoid decompressing HTTPX-decoded data twice.
        return self.content.decode('utf-8', errors='replace')


class ActorHTTPClient:
    def __init__(self, owner, shard):
        self.owner, self.shard = owner, shard

    @property
    def is_closed(self):
        return self.owner.closed

    async def request(self, method, url, *, json=None, params=None, headers=None,
                      extensions=None, **kwargs):
        if kwargs.keys() - {'timeout'}: raise TypeError('Unsupported fixture HTTP option')
        if not isinstance(url,str) or not url.startswith('/') or url.startswith('//'):
            raise ValueError('Process transport accepts only relative fixture paths')
        pairs = list(headers.items()) if isinstance(headers,dict) else list(headers or [])
        if any(not isinstance(k,str) or not isinstance(v,str) for k,v in pairs):
            raise TypeError('Fixture headers must be text pairs')
        packet = {'op':'request','shard':self.shard,'method':method,'url':url,
                  'json':json,'params':params,'headers':pairs,
                  'probe': bool(self.owner.probe is not None and extensions and extensions.get('checkpoint_g_runner_probe') is self.owner.probe)}
        if 'timeout' in kwargs: packet['timeout'] = httpx.Timeout(kwargs['timeout']).as_dict()
        reply = await self.owner.request(self.shard % self.owner.process_count, packet)
        if reply.get('kind') == 'cancelled': raise asyncio.CancelledError()
        if reply.get('kind') == 'error':
            name=reply.get('error_type')
            if name in HTTP_ERRORS:
                cls=getattr(httpx,name)
                message=('Server disconnected without sending a response.' if reply.get('reason')=='premature_close'
                         else 'Owned HTTP transport error')
                raise cls(message)
            if name == 'InvalidURL': raise httpx.InvalidURL('Invalid fixture URL')
            raise RuntimeError('HTTP worker request failed: '+str(name))
        if reply.get('kind') != 'response': raise RuntimeError('Invalid HTTP response packet')
        body=base64.b64decode(reply['body'],validate=True)
        if len(body)>RESPONSE_LIMIT:raise ValueError('Oversized HTTP response')
        return TransportResponse(reply['status'],httpx.Headers([(k.encode('latin1'),v.encode('latin1'))
            for k,v in reply['headers']]),body)

    async def get(self, url, **kwargs):
        return await self.request('GET',url,**kwargs)


@dataclass
class Worker:
    index: int
    process: asyncio.subprocess.Process
    lock: asyncio.Lock
    stderr: object
    reader_task: object = None
    ready: object = None


class ProcessHTTPClients:
    def __init__(self, base_url, *, pools, processes, max_connections, max_keepalive_connections,
                 keepalive_expiry, timeout, probe=None, resource_processes=None):
        if type(processes) is not int or processes not in (1,2,4,8) or processes>pools:
            raise ValueError('Invalid HTTP transport process count')
        parsed=httpx.URL(base_url)
        if parsed.scheme!='http' or parsed.host not in ('127.0.0.1','localhost') or parsed.userinfo:
            raise ValueError('Owned HTTP transports require a loopback HTTP base URL')
        self.base_url=base_url;self.pool_count=pools;self.process_count=processes
        self.max_connections=max_connections;self.max_keepalive_connections=max_keepalive_connections
        self.keepalive_expiry=keepalive_expiry;self.timeout=timeout;self.probe=probe
        self.resource_processes=resource_processes
        self.nonce=uuid4().hex;self.directory=None;self.workers=[];self.pending={};self.next_id=0
        self.current_profiles=[];self.profile_error='No HTTP child snapshot'
        self.fatal=None;self.closing=False;self.closed=False;self.peak_pending=0
        self.write_stats={'n':0,'total_ms':0.,'maximum_ms':0.,'cancelled':0}
        self.cleanup={'all_children_exited':False,'temporary_directory_removed':False,'all_children_graceful':False,'exit_codes':{}}
        self.clients=[ActorHTTPClient(self,i) for i in range(pools)]

    async def start(self):
        self.directory=Path(tempfile.mkdtemp(prefix='ma-soi-http-transport-'))
        try:
            for index in range(self.process_count):
                log=(self.directory/f'worker-{index}.log').open('xb')
                env={key:os.environ[key] for key in ('PATH','LANG') if key in os.environ}
                env.update(PYTHONIOENCODING='utf-8',PYTHONDONTWRITEBYTECODE='1')
                try:
                    process=await asyncio.create_subprocess_exec(sys.executable,str(WORKER_SCRIPT),
                        stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=log,
                        cwd='/tmp',env=env,limit=FRAME_LIMIT)
                except BaseException:
                    log.close();raise
                worker=Worker(index,process,asyncio.Lock(),log)
                worker.ready=asyncio.get_running_loop().create_future();self.workers.append(worker)
                if self.resource_processes is not None:self.resource_processes[f'runner_http_{index+1}']=process.pid
                worker.reader_task=asyncio.create_task(self._read(worker))
                shards=list(range(index,self.pool_count,self.process_count))
                await self._write(worker,{'op':'configure','index':index,'owner_pid':os.getpid(),'nonce':self.nonce,
                    'directory':str(self.directory),'base_url':self.base_url,'shards':shards,
                    'max_connections':self.max_connections//self.pool_count,
                    'max_keepalive_connections':self.max_keepalive_connections//self.pool_count,
                    'keepalive_expiry':self.keepalive_expiry,'timeout':self.timeout})
            ready=await asyncio.wait_for(asyncio.gather(*(w.ready for w in self.workers)),15)
            actual=[]
            for worker,item in zip(self.workers,ready):
                assert item['pid']==worker.process.pid and item['index']==worker.index and not item['database_env_present']
                for shard in item['pools']:
                    assert shard['index']%self.process_count==worker.index
                    assert shard['max_connections']==self.max_connections//self.pool_count
                    assert shard['max_keepalive_connections']==self.max_keepalive_connections//self.pool_count
                    assert shard['keepalive_expiry']==self.keepalive_expiry
                    actual.append(shard['index'])
            assert sorted(actual)==list(range(self.pool_count))
            return self
        except BaseException:
            await self.close();raise

    async def _write(self, worker, packet):
        began=time.monotonic();measured=packet.get('op')=='request'
        try:
            raw=encode_packet(packet)
            async with worker.lock:
                if worker.process.returncode is not None:raise RuntimeError('HTTP transport child exited')
                worker.process.stdin.write(raw)
                await worker.process.stdin.drain()
        except asyncio.CancelledError:
            if measured:self.write_stats['cancelled']+=1
            raise
        finally:
            if measured:
                elapsed=(time.monotonic()-began)*1000
                self.write_stats['n']+=1;self.write_stats['total_ms']+=elapsed
                self.write_stats['maximum_ms']=max(self.write_stats['maximum_ms'],elapsed)

    def _failed(self, code, origin=None):
        if self.fatal is None:self.fatal=code
        for identity,(worker,future) in list(self.pending.items()):
            self.pending.pop(identity,None)
            if not future.done():future.set_exception(RuntimeError(code))
        for worker in self.workers:
            if (origin is None or worker is origin) and worker.ready and not worker.ready.done():
                worker.ready.set_exception(RuntimeError(code))

    async def _read(self, worker):
        try:
            while raw:=await worker.process.stdout.readline():
                packet=decode_packet(raw)
                if packet.get('kind')=='ready':
                    if worker.ready.done():raise ValueError('Duplicate child ready packet')
                    worker.ready.set_result(packet);continue
                identity=packet.get('id')
                entry=self.pending.pop(identity,None)
                if entry is None:continue  # A cancelled caller may already be joined.
                expected,future=entry
                if expected is not worker:raise ValueError('HTTP response from wrong child')
                if not future.done():future.set_result(packet)
            if not self.closing:self._failed('HTTP transport child ended unexpectedly',worker)
        except asyncio.CancelledError:raise
        except Exception as error:self._failed('HTTP transport protocol failed: '+type(error).__name__,worker)

    async def _rpc(self, index, packet, *, control=False):
        if not control and (self.closing or self.closed or self.fatal):
            raise RuntimeError(self.fatal or 'HTTP transport owner is closed')
        if len(self.pending)>=PENDING_LIMIT:raise RuntimeError('HTTP transport pending bound exceeded')
        worker=self.workers[index];self.next_id+=1;identity=self.next_id
        future=asyncio.get_running_loop().create_future()
        self.pending[identity]=(worker,future);self.peak_pending=max(self.peak_pending,len(self.pending))
        try:
            try:
                await self._write(worker,{**packet,'id':identity})
                return await asyncio.shield(future)
            except asyncio.CancelledError:
                # Join cancellation in the actual HTTPX process before releasing
                # the caller. Never resend a request after an ambiguous response.
                try:
                    await asyncio.shield(self._write(worker,{'op':'cancel','target':identity}))
                    await asyncio.wait_for(asyncio.shield(future),10)
                except (Exception,asyncio.CancelledError):pass
                raise
        finally:
            if self.pending.get(identity,(None,None))[1] is future:self.pending.pop(identity,None)
            if future.done() and not future.cancelled():future.exception()

    async def request(self,index,packet):
        return await self._rpc(index,packet)

    def _read_profile(self, worker, reply):
        expected=f'profile-{worker.index}-{reply["id"]}.json'
        if reply.get('kind')!='profile' or reply.get('file')!=expected:
            raise ValueError('Invalid HTTP profile reference')
        path=self.directory/expected
        if path.is_symlink() or path.resolve().parent!=self.directory.resolve():
            raise ValueError('HTTP profile outside owned directory')
        raw=path.read_bytes()
        if len(raw)!=reply['bytes'] or hashlib.sha256(raw).hexdigest()!=reply['sha256']:
            raise ValueError('HTTP profile digest mismatch')
        data=json.loads(raw)
        if (data['pid']!=worker.process.pid or data['index']!=worker.index or data['nonce']!=self.nonce
                or data['database_env_present'] or data['pools']!=worker.ready.result()['pools']):
            raise ValueError('HTTP profile identity/allocation mismatch')
        return data

    async def checkpoint(self):
        try:
            replies=await asyncio.wait_for(asyncio.gather(*(self._rpc(w.index,{'op':'snapshot'},control=True)
                for w in self.workers)),20)
            profiles=[self._read_profile(w,r) for w,r in zip(self.workers,replies)]
            self._set_profiles(profiles)
        except Exception as error:
            self.profile_error=type(error).__name__;raise

    def _set_profiles(self, profiles):
        from checkpoint_g_profiles import merge_metric
        if len(profiles)!=self.process_count or len({p['pid'] for p in profiles})!=self.process_count:
            raise ValueError('Missing or duplicate HTTP child profile')
        # Validate complete retained distributions before making any summary.
        for key in ('client_pool_wait_all','client_pool_wait_blocked','event_loop_lag'):
            merge_metric([p['metrics'][key] for p in profiles])
        self.current_profiles=profiles;self.profile_error=None

    def report(self):
        from checkpoint_g_profiles import merge_metric
        profiles=self.current_profiles
        base={'http_transport_processes':self.process_count,
              'http_transport_spawned_processes':len(self.workers),
              'http_transport_pids':[w.process.pid for w in self.workers],
              'http_transport_peak_pending_operations':self.peak_pending,
              'http_transport_current_pending_operations':len(self.pending),
              'http_transport_pending_includes_control':True,
              'http_transport_parent_IPC_write':{**self.write_stats,
                  'kind':'all HTTP packet writes including lock/drain; counters only, no percentile'},
              'http_transport_metrics_complete':self.profile_error is None,
              'http_transport_cleanup':dict(self.cleanup)}
        if self.profile_error:return {**base,'http_transport_diagnostic_error':self.profile_error}
        for key in ('client_pool_wait_all','client_pool_wait_blocked'):
            metric=merge_metric([p['metrics'][key] for p in profiles])
            base[key]={k:v for k,v in metric.items() if k!='raw_samples'}
        errors=Counter()
        for p in profiles:errors.update(p['pool_wait_errors'])
        base.update(pool_wait_errors=dict(errors),current_client_pool_waiters=sum(p['current_waiters'] for p in profiles),
            peak_client_pool_waiters=sum(p['peak_waiters'] for p in profiles),
            peak_client_pool_waiters_kind='sum of child peaks, upper bound; not simultaneous occupancy',
            http_transport_children=[{k:p[k] for k in ('index','pid','pools','requests_started','requests_completed',
                'request_errors','request_tasks_at_snapshot','closed_clients','peak_fds','shard_requests')} | {'event_loop':p.get('event_loop'), 'event_loop_lag':{k:v for k,v in p['metrics']['event_loop_lag'].items() if k!='raw_samples'}} for p in profiles])
        return base

    async def close(self):
        if self.closed:return
        self.closing=True;profiles=[]
        async def stop(worker):
            try:
                if worker.process.returncode is None:
                    reply=await asyncio.wait_for(self._rpc(worker.index,{'op':'close'},control=True),15)
                    profiles.append(self._read_profile(worker,reply))
                    await asyncio.wait_for(worker.process.wait(),10)
            except Exception:
                if worker.process.returncode is None:
                    try:worker.process.terminate()
                    except ProcessLookupError:pass
                    try:await asyncio.wait_for(worker.process.wait(),5)
                    except asyncio.TimeoutError:
                        try:worker.process.kill()
                        except ProcessLookupError:pass
                        await worker.process.wait()
            finally:
                if worker.reader_task:
                    await asyncio.gather(worker.reader_task,return_exceptions=True)
                worker.stderr.close()
        await asyncio.gather(*(stop(w) for w in self.workers))
        try:self._set_profiles(sorted(profiles,key=lambda p:p['index']))
        except Exception as error:self.profile_error=type(error).__name__
        self.cleanup['exit_codes']={str(w.process.pid):w.process.returncode for w in self.workers}
        self.cleanup['all_children_exited']=all(w.process.returncode is not None for w in self.workers)
        self.cleanup['all_children_graceful']=len(self.workers)==self.process_count and all(w.process.returncode==0 for w in self.workers)
        if self.directory:
            shutil.rmtree(self.directory);self.cleanup['temporary_directory_removed']=not self.directory.exists()
        self.closed=True
