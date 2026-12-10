"""Fixture-only runner diagnostics, including the installed httpcore pool queue."""
import asyncio
from collections import Counter
from contextlib import AsyncExitStack
import os
import resource
import time
from uuid import UUID

import httpx

from checkpoint_g_diagnostics import Measurements


def http_pool_budget(pools, maximum=200, idle=100):
    """Validate the declared aggregate HTTP budget before creating clients."""
    if type(pools) is not int or pools not in (1,4,20) or any(
            type(value) is not int or value<pools or value%pools
            for value in (maximum,idle)):
        raise ValueError('HTTP budgets must divide evenly into one/four/twenty pools')
    if idle>maximum:
        raise ValueError('Idle budget exceeds connection budget')
    return maximum,idle


class RunnerClients:
    """Actor-stable HTTP pools with the same aggregate socket/idle budget.

    The installed httpcore scans every connection on assignment; one large
    pool can dominate the load generator. Only fixture transport is partitioned,
    with no API retry, cookie jar sharing or workload/permission change.
    """
    def __init__(self,base_url,*,pools=1,max_connections=200,max_keepalive_connections=100,
                 keepalive_expiry=4,timeout=30,transport_processes=0,probe=None,resource_processes=None,
                 actor_routing='uuid-modulo'):
        http_pool_budget(pools,max_connections,max_keepalive_connections)
        if type(transport_processes) is not int or transport_processes not in (0,1,2,4,8) or transport_processes>pools:
            raise ValueError('Invalid HTTP transport process count')
        self.pool_count=pools;self.max_connections=max_connections;self.max_keepalive_connections=max_keepalive_connections
        self.keepalive_expiry=keepalive_expiry;self.timeout=timeout;self.base_url=base_url
        self.clients=[];self.stack=None
        if actor_routing not in ('uuid-modulo','balanced'):raise ValueError('Unknown fixture actor routing')
        self.actor_routing=actor_routing;self.actor_shards=None
        self.transport_processes=transport_processes;self.probe=probe
        self.resource_processes=resource_processes;self.bridge=None

    async def __aenter__(self):
        if self.stack is not None:raise RuntimeError('HTTP client owner is already active')
        self.clients=[]
        self.actor_shards=None
        self.stack=AsyncExitStack()
        if self.probe is not None:self.probe.client_owner=self
        try:
            if self.transport_processes:
                from checkpoint_g_http_transport import ProcessHTTPClients
                self.bridge=ProcessHTTPClients(self.base_url,pools=self.pool_count,processes=self.transport_processes,
                    max_connections=self.max_connections,max_keepalive_connections=self.max_keepalive_connections,
                    keepalive_expiry=self.keepalive_expiry,timeout=self.timeout,probe=self.probe,
                    resource_processes=self.resource_processes)
                if self.probe is not None:self.probe.transport_owner=self.bridge
                await self.bridge.start();self.clients=self.bridge.clients
                return self
            for _ in range(self.pool_count):
                client=httpx.AsyncClient(base_url=self.base_url,trust_env=False,timeout=self.timeout,
                    limits=httpx.Limits(max_connections=self.max_connections//self.pool_count,
                        max_keepalive_connections=self.max_keepalive_connections//self.pool_count,
                        keepalive_expiry=self.keepalive_expiry))
                self.clients.append(await self.stack.enter_async_context(client))
        except BaseException:
            if self.bridge:await self.bridge.close()
            await self.stack.aclose();self.stack=None;self.clients=[];raise
        return self

    def for_actor(self,actor_id):
        if self.stack is None:raise RuntimeError('HTTP client owner is not active')
        if self.actor_routing=='balanced':
            if self.actor_shards is None:raise RuntimeError('Balanced actors have not been registered')
            if actor_id not in self.actor_shards:raise ValueError('Actor not registered with fixture owner')
            return self.clients[self.actor_shards[actor_id]]
        return self.clients[actor_id.int%self.pool_count]

    def register_actors(self,actor_ids):
        if self.stack is None:raise RuntimeError('HTTP client owner is not active')
        if self.actor_shards is not None:raise RuntimeError('Fixture actor routing is already fixed')
        ids=list(actor_ids)
        if not 1<=len(ids)<=520 or any(not isinstance(value,UUID) for value in ids) or len(set(ids))!=len(ids):
            raise ValueError('Expected unique UUIDs for1to520 fixture actors')
        self.actor_shards={value:(index%self.pool_count if self.actor_routing=='balanced' else value.int%self.pool_count)
                           for index,value in enumerate(sorted(ids,key=lambda value:value.int))}

    def routing_report(self):
        counts=Counter((self.actor_shards or {}).values())
        return {'http_actor_routing':self.actor_routing,'http_actor_registration_complete':self.actor_shards is not None,
            'http_registered_actors':len(self.actor_shards or {}),
            'http_actor_shard_populations':[counts[index] for index in range(self.pool_count)]}

    async def __aexit__(self,*args):
        stack=self.stack
        try:
            if self.bridge:await self.bridge.close()
            if stack is not None:await stack.aclose()
        finally:self.stack=None

    async def checkpoint(self):
        if self.bridge:await self.bridge.checkpoint()

    @property
    def raw_transport_profiles(self):
        return self.bridge.current_profiles if self.bridge else []


class RunnerProbe:
    def __init__(self):
        self.wait = Measurements(); self.blocked = Measurements(); self.lag = Measurements()
        self.waiters = 0; self.peak_waiters = 0; self.peak_fds = 0; self.errors = Counter()
        self.task = None; self.original = None
        self.event_loop = None

    async def __aenter__(self):
        from httpcore._async.connection_pool import AsyncPoolRequest
        from checkpoint_g_policy import loop_identity
        self.event_loop = loop_identity()
        self.original = original = AsyncPoolRequest.wait_for_connection
        probe = self
        async def measured(request, timeout=None):
            if request.request.extensions.get('checkpoint_g_runner_probe') is not probe:
                return await original(request, timeout=timeout)
            waiting = request.connection is None; began = time.monotonic()
            if waiting:
                probe.waiters += 1; probe.peak_waiters = max(probe.peak_waiters, probe.waiters)
            try:return await original(request, timeout=timeout)
            except BaseException as error:
                probe.errors[type(error).__name__] += 1
                raise
            finally:
                elapsed = (time.monotonic()-began)*1000; probe.wait.add(elapsed)
                if waiting:probe.waiters -= 1; probe.blocked.add(elapsed)
        self.measured = measured
        AsyncPoolRequest.wait_for_connection = measured
        self.task = asyncio.create_task(self.monitor())
        return self

    async def __aexit__(self, *args):
        from httpcore._async.connection_pool import AsyncPoolRequest
        self.task.cancel(); await asyncio.gather(self.task, return_exceptions=True)
        if AsyncPoolRequest.wait_for_connection is self.measured:
            AsyncPoolRequest.wait_for_connection = self.original

    async def monitor(self):
        while True:
            began=time.monotonic();await asyncio.sleep(.05)
            self.lag.add(max(0,(time.monotonic()-began-.05)*1000))
            try:self.peak_fds=max(self.peak_fds,len(os.listdir('/proc/self/fd')))
            except OSError:pass

    def report(self):
        soft,hard=resource.getrlimit(resource.RLIMIT_NOFILE)
        report={'client_pool_wait_all':self.wait.report(),'client_pool_wait_blocked':self.blocked.report(),
            'parent_event_loop':self.event_loop,
            'peak_client_pool_waiters':self.peak_waiters,'current_client_pool_waiters':self.waiters,
            'runner_event_loop_lag':self.lag.report(),'pool_wait_errors':dict(self.errors),
            'fd_limit_soft':soft,'fd_limit_hard':hard,'sampled_peak_fds':self.peak_fds,
            'limits':['Private httpcore AsyncPoolRequest hook, scoped by an identity marker to this fixture client; validate self-check on dependency upgrades.',
                'Client pool wait includes scheduling after wakeup, not API processing or server DB pool wait.',
                'FD and event-loop samples can miss short peaks; CPU/RSS comes from the separate parent sampler.']}
        owner=getattr(self,'transport_owner',None)
        client_owner=getattr(self,'client_owner',None)
        if client_owner is not None:report.update(client_owner.routing_report())
        if owner is not None:
            keys=('client_pool_wait_all','client_pool_wait_blocked','peak_client_pool_waiters',
                  'current_client_pool_waiters','pool_wait_errors')
            report['parent_local_HTTP_metrics']={key:report.pop(key) for key in keys}
            report.update(owner.report())
            report['limits'] += ['HTTP queue distributions are exact raw-sample merges across transport children.',
                'Parent loop/FD values remain parent-only; child loop/FD values and PID samples stay separate.',
                'Summed child waiter peaks are an upper bound, not a simultaneous count.']
        return report
