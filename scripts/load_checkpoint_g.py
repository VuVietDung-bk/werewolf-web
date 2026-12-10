"""Protocol-v2 workload and reconciliation for the owned checkpoint-G services.

The launcher creates the disposable DB and services. Never point this module at
an existing app: both the DB name and an independently checked run ID must match.
HTTP ACK, WS invalidation and loaded timeline latency are different measurements.
"""
import asyncio
from collections import Counter
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import platform
import re
import time
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
import websockets
from sqlalchemy import func, insert, select, text

from app.auth import POSTGAME_POLICY_VERSION, new_session, now_utc
from app.channel_registry import register_channels
from app.db.models import (ChatMessage, GameEvent, Outbox, PlayerState, RoleAssignment,
    RoleSnapshot, Room, RoomDelivery, RoomMember, Session, User, VoteActivity)
from app.db.session import session_factory

ORIGIN = 'http://localhost:5173'
API = 'http://127.0.0.1:8028'
# Retire idle client connections before this fixture's Uvicorn 5s deadline.
# Matching idle deadlines can race the first request on a reused connection.
HTTP_KEEPALIVE_EXPIRY_SECONDS = 4.0
_METADATA_POLICY=json.loads((Path(__file__).resolve().parents[1]/'frontend/src/components/chat/metadataPolicy.json').read_text())
METADATA_BATCH_MS=_METADATA_POLICY['batchWindowMs']
READ_BATCH_MS=_METADATA_POLICY['readWindowMs']
_ACK_READ_REPLY_ENABLED=_METADATA_POLICY.get('ackReadStateReply',False)
if type(_ACK_READ_REPLY_ENABLED) is not bool:
    raise ValueError('Expected a boolean ACK read-state reply policy')
if any(type(value) is not int or not 100<=value<=1000 for value in (METADATA_BATCH_MS,READ_BATCH_MS)):
    raise ValueError('Expected bounded metadata batching shared with the frontend')


def metadata_signal(scopes, channel_ids, channels=None, context=None, *, resync=False):
    """Mirror production refresh selection, using its shared immutable policy.

    Knowledge is only client UI state, never authority for a request. Every
    selected RPC authenticates and authorizes against PostgreSQL as before.
    """
    if resync:
        return {'scope': 'snapshot', 'urgent': True, 'reset': True}
    permission = any(scope in ('room', 'roles') for scope in scopes)
    if not permission and 'channels' not in scopes:
        return None
    rule = _METADATA_POLICY['readStateOnly']
    slow = context.get('policy', {}).get('slow_mode_seconds') if context else None
    reads = (not permission and set(scopes) == set(rule['scopes']) and bool(channel_ids)
        and isinstance(slow, (int, float)) and not isinstance(slow, bool) and slow == rule['slowModeSeconds']
        and channels is not None and all(channels.get(cid, {}).get('kind') in rule['knownChannelKinds'] for cid in channel_ids))
    return {'scope': 'reads' if reads else 'snapshot', 'urgent': permission or not channel_ids, 'reset': False}


def stats(values):
    ordered = sorted(values)
    def percentile(percent):
        if not ordered: return None
        offset = (len(ordered) - 1) * percent / 100
        lower = int(offset)
        return round(ordered[lower] + (ordered[min(lower + 1, len(ordered) - 1)] - ordered[lower]) * (offset - lower), 3)
    return {'n': len(ordered), 'p50_ms': percentile(50), 'p95_ms': percentile(95),
            'p99_ms': percentile(99), 'max_ms': round(max(ordered), 3) if ordered else None}


async def gather_owned(*jobs):
    """Cancel/join sibling jobs before closing the shared HTTP transport."""
    tasks=[asyncio.ensure_future(job) for job in jobs]
    try:return await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            if not task.done():task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)


@dataclass
class Actor:
    id: UUID
    cookie: str = field(repr=False)
    team: str | None = None


@dataclass
class FixtureRoom:
    id: UUID
    host: Actor
    players: list[Actor]
    vote_id: str | None = None

    @property
    def v1(self): return f'/api/rooms/{self.id}'
    @property
    def v2(self): return f'/api/v2/rooms/{self.id}'


async def seed(room_count, player_count):
    rooms, people, sessions, memberships, room_rows, snapshots, assignments, states = [], [], [], [], [], [], [], []
    stamp = now_utc()
    for index in range(room_count):
        rid = uuid4()
        def actor(label, team=None):
            uid = uuid4(); session, cookie = new_session(uid)
            people.append({'id': uid, 'display_name': label})
            sessions.append({'id': uuid4(), 'user_id': uid, 'token_hash': session.token_hash,
                             'expires_at': session.expires_at})
            return Actor(uid, cookie, team)
        host = actor(f'G load host {index + 1}')
        players = [actor(f'G load {index + 1}-{seat + 1}', 'Đội A' if seat < player_count // 2 else 'Đội B')
                   for seat in range(player_count)]
        rooms.append(FixtureRoom(rid, host, players))
        room_rows.append({'id': rid, 'owner_user_id': host.id, 'code': uuid4().hex[:12],
            'name': f'G load room {index + 1}', 'seat_limit': player_count, 'status': 'playing',
            'phase_type': 'day', 'round_number': 0, 'chat_policy': {'team_send_in_day': True}})
        roles = []
        for team in ('Đội A', 'Đội B'):
            role_id = uuid4()
            roles.append({'id': str(role_id), 'name': f'Role {team}', 'description': 'Fixture thử tải có chat đội ban ngày.',
                'faction_label': 'Làng', 'seer_result': 'Làng', 'team_chat_label': team,
                'quantity': sum(p.team == team for p in players), 'role_kind': 'active',
                'request_phases': ['day', 'night'], 'request_when_dead': False,
                'host_contact': {'can_initiate': True, 'initiate_phases': ['day', 'night'],
                                 'reply_allowed': True, 'when_dead': False}, 'icon_key': 'auto', 'icon_id': None})
            for seat, player in enumerate(players, 1):
                if player.team != team: continue
                memberships.append({'room_id': rid, 'user_id': player.id, 'seat_number': seat,
                    'consent_version': POSTGAME_POLICY_VERSION, 'consented_at': stamp})
                assignments.append({'room_id': rid, 'user_id': player.id, 'role_id': role_id})
                states.append({'room_id': rid, 'user_id': player.id, 'is_alive': True,
                    'public_is_alive': True, 'publication_disposition': 'published'})
        snapshots.append({'room_id': rid, 'set_name': 'G load fixture', 'definitions': roles,
                          'distribution_mode': 'random', 'settings': {}})
    async with session_factory()() as db:
        async with db.begin():
            for model, rows in ((User, people), (Session, sessions), (Room, room_rows),
                (RoomMember, memberships), (RoleSnapshot, snapshots), (RoleAssignment, assignments), (PlayerState, states)):
                await db.execute(insert(model), rows)
            for room in rooms:
                await register_channels(db, room.id, {('common', ''), ('announcement', ''), ('vote', ''),
                    ('team', 'Đội A'), ('team', 'Đội B'),
                    *(('moderator_dm', str(p.id)) for p in room.players)})
    return rooms


class Feed:
    """One actor's socket, opaque recovery checkpoint and authorized timelines."""
    def __init__(self, run, room, actor):
        self.run, self.room, self.actor = run, room, actor
        self.channels = {}; self.changes = {}; self.items = {}; self.seen = {}
        self.metadata_context = None
        self.deliveries = {}; self.cursor = None; self.socket = None; self.task = None
        self.recovery_pages = 0; self.resyncs = 0; self.duplicate_invalidations = 0
        self.online = False
        self.selected = None; self.live_seen = {}; self.last_visible = {}; self.acked = {}
        self.pending = set(); self.needs_catalog = False; self.refresh_task = None; self.poll_task = None
        self.catalog_causes=set(); self.metadata_task=None; self.needs_reads=False
        self.pending_reads={};self.read_tasks={};self.read_recent={}
        self.history_reads = 0; self.selected_reads = 0
        self.lock = asyncio.Lock()
        self.metadata_version = 0; self.metadata_epoch = 0; self.metadata_read_revision = 0
        self.metadata_flight = None; self.read_reply_tickets = {}

    def note_metadata(self, scope, trigger, urgent=False):
        self.metadata_version += 1
        if scope == 'snapshot': self.needs_catalog = True
        else: self.needs_reads = True
        if urgent:
            self.metadata_epoch += 1; self.metadata_context = None
        self.catalog_causes.add(trigger)

    def capture_read_reply(self):
        overlap = bool(self.read_reply_tickets)
        if overlap:
            for entry in self.read_reply_tickets.values(): entry['blocked'] = True
        ticket = object()
        self.read_reply_tickets[ticket] = {'epoch':self.metadata_epoch,'version':self.metadata_version,
            'blocked':overlap,'eligible':self.metadata_context is not None and not self.needs_catalog
                and (not self.metadata_flight or self.metadata_flight['scope'] != 'snapshot')}
        return ticket

    def settle_read_reply(self, ticket, value=None):
        entry = self.read_reply_tickets.pop(ticket, None)
        if (not entry or not entry['eligible'] or entry['blocked'] or entry['epoch'] != self.metadata_epoch
                or entry['version'] != self.metadata_version or self.needs_catalog or self.metadata_context is None
                or self.metadata_flight and self.metadata_flight['scope'] == 'snapshot' or value is None):
            return False
        assert set(value) == {'unread_channel_ids'} and isinstance(value['unread_channel_ids'], list), 'Unsafe ACK read-state reply'
        self.metadata_read_revision += 1
        unread = set(value['unread_channel_ids'])
        for cid, ref in self.channels.items(): ref['unread'] = cid in unread
        return True

    async def get(self, path, _trigger='unknown', **params):
        kind = next((ref['kind'] for cid, ref in self.channels.items() if f'/channels/{cid}/' in path), 'none')
        if self.run.ui_mode and self.run.phase in ('steady','burst') and path.endswith(('/timeline','/changes')):
            assert f'/channels/{self.selected}/' in path, 'Inactive timeline fetched during measured window'
        return await self.run.call('GET', self.actor, path, params=params, category='read', channel_kind=kind,trigger=_trigger)

    async def prepare(self):
        # Establish room replay before UI snapshots so concurrent writes have no gap.
        self.cursor = (await self.get(self.room.v2 + '/sync'))['next_cursor']
        catalog = await self.get(self.room.v2 + ('/channels/snapshot' if self.run.ui_mode and self.run.args.metadata_mode=='snapshot' else '/channels'))
        self.channels = {ref['id']: ref for ref in catalog['channels']}
        self.metadata_context = catalog.get('context')
        self.selected = self.channel('common')['id']
        for cid in ([self.selected] if self.run.ui_mode else self.channels): await self.snapshot(cid)

    def channel(self, kind, **props):
        return next(ref for ref in self.channels.values() if ref['kind'] == kind
                    and all(ref.get(key) == value for key, value in props.items()))

    def remember(self, item, cid, live=True):
        key = item['id']
        # Audit all source/timing/reaction observations without retaining every
        # parsed message tree. The caller keeps the full latest visible item
        # for read ACKs; real Chromium samples still run the production UI.
        self.items[key] = {'reactions': tuple(item['reactions'])}
        self.seen.setdefault(key, time.monotonic())
        if live and (not self.run.ui_mode or cid == self.selected): self.live_seen.setdefault(key, time.monotonic())

    async def snapshot(self, cid, history=False):
        page = await self.get(self.room.v2 + f'/channels/{cid}/timeline', limit=50)
        for item in page['items']: self.remember(item, cid, not history)
        self.changes[cid] = page['next_changes']
        if page['items']: self.last_visible[cid] = page['items'][-1]
        before = page['next_before']
        while history and before:
            page = await self.get(self.room.v2 + f'/channels/{cid}/timeline', limit=50, before=before)
            for item in page['items']: self.remember(item, cid, False)
            before = page['next_before']
            self.history_reads += 1

    async def update(self, cid):
        for _ in range(10000):
            page = await self.get(self.room.v2 + f'/channels/{cid}/changes',
                                  cursor=self.changes[cid], limit=self.run.page_size)
            for change in page['changes']:
                self.remember(change['item'], cid)
                if change['insert'] or self.last_visible.get(cid,{}).get('id')==change['item']['id']: self.last_visible[cid] = change['item']
            self.changes[cid] = page['next_changes']
            if not page['has_more']: return
        raise RuntimeError('Unbounded changes pagination')

    async def catalog_refresh(self,trigger='unknown',reads_only=False):
        modern = self.run.args.metadata_mode == 'snapshot'
        self.run.refresh_causes[f'{self.run.phase}:{"reads:" if reads_only and modern else "snapshot:" if modern else ""}{trigger}'] += 1
        flight = {'scope':'reads' if reads_only and modern else 'snapshot', 'epoch':self.metadata_epoch,
            'revision':self.metadata_read_revision}
        self.metadata_flight = flight
        try:
            if modern:
                catalog = await self.get(self.room.v2 + ('/channels/read-state' if reads_only else '/channels/snapshot'), _trigger=trigger)
                if flight['epoch'] != self.metadata_epoch: return
                if reads_only:
                    if flight['revision'] == self.metadata_read_revision:
                        unread = set(catalog['unread_channel_ids'])
                        for cid, ref in self.channels.items(): ref['unread'] = cid in unread
                    return
            else:
                catalog, _ = await asyncio.gather(self.get(self.room.v2 + '/channels',_trigger=trigger),
                    self.get(self.room.v1 + '/chat/context',_trigger=trigger))
            self.channels = {ref['id']:ref for ref in catalog['channels']}
            self.metadata_context = catalog.get('context')
        finally:
            if self.metadata_flight is flight: self.metadata_flight = None

    def schedule_metadata(self):
        if self.run.auditing or self.metadata_task and not self.metadata_task.done():return
        async def refresh():
            try:
                while self.needs_catalog or self.needs_reads:
                    # The first dirty event anchors the batch; later arrivals do
                    # not postpone it. Timeline work never waits for this sleep.
                    await asyncio.sleep(METADATA_BATCH_MS/1000)
                    reads_only=not self.needs_catalog
                    trigger='+'.join(sorted(self.catalog_causes)) or 'unknown'
                    self.needs_catalog=False;self.needs_reads=False;self.catalog_causes=set()
                    await self.catalog_refresh(trigger,reads_only)
            except asyncio.CancelledError:raise
            except Exception as error:self.run.feed_errors[type(error).__name__]+=1
        self.metadata_task=asyncio.create_task(refresh())

    async def selected_refresh(self):
        async with self.lock:
            cid = self.selected
            self.selected_reads += 1
            if cid not in self.changes: await self.snapshot(cid)
            else: await self.update(cid)
            item = self.last_visible.get(cid)
            ack_key=f"{item['id']}@{item.get('read_receipt') or ''}" if item else None
            if item and self.acked.get(cid) != ack_key:
                self.queue_read(cid,item)

    def queue_read(self,cid,item):
        # Same per-channel anchored window and recent receipt suppression as
        # the UI ReadQueue. The model observes loaded selected rows, not DOM.
        key=f"{item['id']}@{item.get('read_receipt') or ''}"
        if key in self.read_recent.get(cid,{}):return
        body={'visible_item_id':item['id']}
        if item.get('read_receipt'):body['read_receipt']=item['read_receipt']
        self.pending_reads[cid]=(key,body)
        if cid in self.read_tasks and not self.read_tasks[cid].done():return
        async def flush():
            try:
                while cid in self.pending_reads:
                    await asyncio.sleep(READ_BATCH_MS/1000)
                    key,body=self.pending_reads.pop(cid)
                    fused = _ACK_READ_REPLY_ENABLED and self.run.args.metadata_mode == 'snapshot'
                    ticket = self.capture_read_reply() if fused else None
                    try:
                        reply = await self.run.call('POST',self.actor,self.room.v2+f'/channels/{cid}/read',body=body,
                            params={'include_read_state':'true'} if fused else None,category='read_ack')
                        applied = self.settle_read_reply(ticket,reply) if fused else False
                    finally:
                        if ticket is not None: self.settle_read_reply(ticket)
                    if fused:
                        self.run.refresh_causes[f'{self.run.phase}:ack_reply:{"applied" if applied else "fallback"}'] += 1
                    self.acked[cid]=key
                    recent=self.read_recent.setdefault(cid,{})
                    recent[key]=None
                    if len(recent)>128:recent.pop(next(iter(recent)))
                    if self.pending_reads.get(cid,(None,))[0]==key:self.pending_reads.pop(cid)
                    if not applied:
                        self.note_metadata('reads' if self.run.args.metadata_mode=='snapshot' else 'snapshot','read_ack')
                        if self.run.args.metadata_mode=='snapshot': self.schedule_metadata()
                        else: self.schedule_refresh()
            except asyncio.CancelledError:raise
            except Exception as error:self.run.feed_errors[type(error).__name__]+=1
        self.read_tasks[cid]=asyncio.create_task(flush())

    def schedule_refresh(self):
        if self.run.auditing: return
        if self.run.args.metadata_mode=='snapshot':
            self.schedule_metadata()
            if self.refresh_task and not self.refresh_task.done():return
            async def timeline_refresh():
                try:
                    while self.pending:
                        dirty=self.pending;self.pending=set()
                        if self.selected in dirty:await self.selected_refresh()
                except asyncio.CancelledError:raise
                except Exception as error:self.run.feed_errors[type(error).__name__]+=1
            self.refresh_task=asyncio.create_task(timeline_refresh())
            return
        if self.refresh_task and not self.refresh_task.done(): return
        async def refresh():
            try:
                while self.pending or self.needs_catalog:
                    dirty, metadata = self.pending, self.needs_catalog
                    trigger='+'.join(sorted(self.catalog_causes)) or 'unknown'
                    self.pending = set(); self.needs_catalog = False;self.catalog_causes=set()
                    jobs = []
                    if self.selected in dirty: jobs.append(self.selected_refresh())
                    if metadata: jobs.append(self.catalog_refresh(trigger))
                    if jobs: await asyncio.gather(*jobs)
            except asyncio.CancelledError: raise
            except Exception as error: self.run.feed_errors[type(error).__name__] += 1
        self.refresh_task = asyncio.create_task(refresh())

    async def drain(self):
        while True:
            tasks=[task for task in (self.refresh_task,self.metadata_task,*self.read_tasks.values()) if task and not task.done()]
            if not tasks:return
            await asyncio.gather(*(asyncio.shield(task) for task in tasks))

    async def select(self, kind, **props):
        await self.drain()
        self.selected = self.channel(kind, **props)['id']
        await self.selected_refresh()
        self.schedule_refresh(); await self.drain()

    async def audit(self):
        async with self.lock:
            for cid in self.channels:
                await self.snapshot(cid, history=True)
                self.history_reads += 1

    async def consume(self, rows, cursor):
        dirty = set()
        for row in rows:
            assert set(row) == {'id', 'scopes', 'channel_ids'}, 'Unsafe delivery shape'
            if row['id'] in self.deliveries: self.duplicate_invalidations += 1
            self.deliveries.setdefault(row['id'], time.monotonic())
            for cid in row['channel_ids']:
                assert cid in self.channels, 'Delivery addressed an inaccessible channel'
                dirty.add(cid)
        if self.run.ui_mode:
            self.pending.update(dirty)
            if self.run.args.metadata_mode == 'snapshot':
                signal = metadata_signal([scope for row in rows for scope in row['scopes']],
                    [cid for row in rows for cid in row['channel_ids']], self.channels, self.metadata_context)
                if signal:
                    self.note_metadata(signal['scope'],'ws_channels',signal['urgent'])
            else:
                self.needs_catalog |= any('channels' in row['scopes'] for row in rows)
                if any('channels' in row['scopes'] for row in rows): self.catalog_causes.add('ws_channels')
            self.schedule_refresh()
        else:
            for cid in dirty: await self.update(cid)
        assert isinstance(cursor, str) and len(cursor) == 114
        self.cursor = cursor

    async def connect(self):
        self.socket = await websockets.connect(self.run.api_url.replace('http:', 'ws:') + self.room.v2 + '/live?cursor=' + self.cursor,
            origin=ORIGIN, additional_headers={'Cookie': f'ma_soi_session={self.actor.cookie}'},
            compression=None, max_size=65536, open_timeout=30, proxy=None)
        worker=self.socket.response.headers.get('x-checkpoint-worker-pid')
        if worker:self.run.worker_ws[worker] += 1
        ready = json.loads(await asyncio.wait_for(self.socket.recv(), 15))
        assert set(ready) == {'type', 'cursor'} and ready['type'] == 'ready'
        assert ready['cursor'] == self.cursor
        self.online = True
        async def read():
            try:
                async for raw in self.socket:
                    frame = json.loads(raw)
                    assert set(frame) == {'type', 'deliveries', 'cursor'} and frame['type'] == 'invalidation'
                    await self.consume(frame['deliveries'], frame['cursor'])
            except asyncio.CancelledError: raise
            except Exception as error:
                self.run.feed_errors[type(error).__name__] += 1
            finally: self.online = False
        self.task = asyncio.create_task(read())
        if self.run.ui_mode and self.poll_task is None:
            async def poll():
                try:
                    tick = 0
                    while True:
                        await asyncio.sleep(1); tick += 1
                        if tick % 5 == 0: self.pending.add(self.selected)
                        if tick % 6 == 0:self.note_metadata('snapshot','poll')
                        if self.pending or self.needs_catalog: self.schedule_refresh()
                except asyncio.CancelledError: raise
            self.poll_task = asyncio.create_task(poll())

    async def disconnect(self, *, drain_requests=False):
        try:
            if drain_requests:
                # Freeze new socket/poll work before draining. A poll can race
                # with the preceding global drain and start another HTTP call.
                inputs=[task for task in (self.poll_task,self.task) if task]
                for task in inputs:task.cancel()
                await asyncio.gather(*inputs,return_exceptions=True)
                await self.drain()
        finally:
            self.metadata_epoch += 1; self.read_reply_tickets.clear()
            # Aborts still cancel and join actual requests. Cancellation of the
            # graceful drain also reaches this cleanup and keeps errors visible.
            for task in (self.poll_task, self.refresh_task,self.metadata_task,*self.read_tasks.values()):
                if task: task.cancel()
            await asyncio.gather(*(task for task in (self.poll_task, self.refresh_task,self.metadata_task,*self.read_tasks.values()) if task), return_exceptions=True)
            self.read_tasks.clear();self.pending_reads.clear()
            self.poll_task = None; self.refresh_task = None; self.metadata_task=None
            if self.task:
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)
                self.task = None
            if self.socket:
                await self.socket.close(); self.socket = None
            self.online = False

    async def recover(self):
        for _ in range(10000):
            page = await self.get(self.room.v2 + '/sync', cursor=self.cursor, limit=self.run.recovery_page_size)
            self.recovery_pages += 1
            await self.consume(page['deliveries'], page['next_cursor'])
            if not page['has_more']: break
        else: raise RuntimeError('Unbounded sync pagination')
        await self.connect()


class Workload:
    def __init__(self, args):
        self.args = args; self.page_size = args.page_size or (2 if args.rooms == 2 and args.players <= 6 else 50)
        self.recovery_page_size = 2; self.phase = 'setup'
        self.ui_mode = args.ui_workload; self.browser = None; self.phase_log = []; self.began = time.monotonic(); self.auditing = False
        self.phase_latencies = {}; self.phase_statuses = Counter()
        self.timeline_requests = Counter()
        self.refresh_causes = Counter()
        self.api_url=getattr(args,'api_url',API)
        self.runner_probe = None; self.traffic_tasks = []; self.worker_http = Counter(); self.worker_ws = Counter(); self.worker_http_phases = Counter()
        self.client = None; self.rooms = []; self.feeds = {}; self.operations = []; self.checks = []
        self.http_transport_exceptions = Counter()
        self.http_transport_failures = []
        self.http_statuses = Counter(); self.feed_errors = Counter(); self.latencies = {}
        self.http_attempts = 0; self.http_inflight = 0; self.max_http_inflight = 0

    def passed(self, case, **details):
        self.checks.append({'case': case, 'result': 'pass', **details})
        print('G load passed: ' + case, flush=True)

    async def call(self, method, actor, path, *, body=None, params=None, category='command', channel_kind='none',trigger='unknown'):
        start = time.monotonic(); phase = self.phase; self.http_attempts += 1; self.http_inflight += 1
        if method=='GET' and path.endswith(('/timeline','/changes')):
            self.timeline_requests[f'{phase}:{channel_kind}:{path.rsplit("/",1)[1]}'] += 1
        self.max_http_inflight = max(self.max_http_inflight, self.http_inflight)
        try:
            client=self.client.for_actor(actor.id) if hasattr(self.client,'for_actor') else self.client
            response = await client.request(method, path, json=body, params=params,
                extensions={'checkpoint_g_runner_probe': self.runner_probe},
                headers={'Origin': ORIGIN, 'Cookie': f'ma_soi_session={actor.cookie}',
                         'X-G5-Phase': self.phase, 'X-G5-Channel-Kind': channel_kind,
                         'X-G5-Client-Sent': str(start),'X-G5-Trigger':trigger})
            worker=response.headers.get('x-checkpoint-worker-pid')
            if worker:
                self.worker_http[worker] += 1;self.worker_http_phases[phase+':'+worker] += 1
            self.http_statuses[f'{category}:{response.status_code}'] += 1
            self.phase_statuses[f'{phase}:{category}:{response.status_code}'] += 1
            self.latencies.setdefault(category, []).append((time.monotonic() - start) * 1000)
            self.phase_latencies.setdefault(f'{phase}:{category}', []).append((time.monotonic() - start) * 1000)
            if response.status_code not in (200, 201, 204):
                raise RuntimeError(f'{category} returned HTTP {response.status_code}')
            return response.json() if response.content else None
        except httpx.HTTPError as error:
            self.http_transport_exceptions[type(error).__name__] += 1
            if len(self.http_transport_failures)<20:
                # Store only a route shape and a fixed reason label. Exception
                # strings/URLs can contain cursor query strings or credentials.
                self.http_transport_failures.append({'phase':phase,'method':method,'category':category,
                    'route':re.sub(r'[0-9a-f]{8}-[0-9a-f-]{27,}',':id',urlsplit(path).path),
                    'error_type':type(error).__name__,
                    'reason':'server_disconnected_without_response' if isinstance(error,httpx.RemoteProtocolError)
                        and str(error)=='Server disconnected without sending a response.' else 'http_transport_error'})
            raise
        finally: self.http_inflight -= 1

    async def command(self, actor, path, category, **body):
        request_id = str(uuid4()); start = time.monotonic(); phase = self.phase
        payload = {'client_request_id': request_id, **body}
        ack = await self.call('POST', actor, path, body=payload, category=category)
        self.operations.append({'request_id': request_id, 'actor': actor.id, 'path': path,
            'payload': payload, 'category': category, 'start': start, 'ack': ack, 'phase': phase})
        return ack

    def set_phase(self, phase):
        self.phase = phase
        self.phase_log.append({'phase': phase, 'seconds': round(time.monotonic() - self.began, 3)})

    async def drain_active(self):
        for op in self.operations:
            if op.get('source') and 'live_recipients' in op:
                await self.until(lambda: all(op['source'] in self.feeds[uid].live_seen for uid in op['live_recipients']))
        await asyncio.gather(*(feed.drain() for feed in self.feeds.values()))

    async def until(self, predicate, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.feed_errors: raise RuntimeError('Feed failed: ' + repr(dict(self.feed_errors)))
            if predicate(): return
            await asyncio.sleep(.05)
        raise AssertionError('Workload observation timed out')

    def feed(self, actor): return self.feeds[actor.id]

    async def chat(self, room, actor, kind, label):
        channel = self.feed(actor).channel(kind)
        recipients = [room.host, *(p for p in room.players if kind == 'common' or p.team == actor.team)]
        live_recipients = {a.id for a in recipients if self.feed(a).online and
                          (not self.ui_mode or self.feed(a).selected == channel['id'])}
        ack = await self.command(actor, room.v2 + f'/channels/{channel["id"]}/messages', 'chat',
                                 text=f'G {label} · Chào làng 🌙 👨‍👩‍👧‍👦')
        self.operations[-1].update(room=room.id, source='chat:' + ack['id'],
            channel_id=channel['id'], recipients={a.id for a in recipients},
            live_recipients=live_recipients)
        return ack

    async def wait_source(self, source, recipients):
        await self.until(lambda: all(source in self.feeds[uid].seen for uid in recipients))

    async def ballots(self, room):
        player = room.players[0]
        for choice, target in [('target', room.players[1]), ('target', room.players[2]), ('skip', None), ('withdraw', None)]:
            ack = await self.command(player, room.v2 + f'/votes/{room.vote_id}/ballots', 'vote',
                choice=choice, expected_visibility='public', **({'target_user_id': str(target.id)} if target else {}))
            self.operations[-1].update(room=room.id, public_ballot=True)
        operation = self.operations[-1]
        retry = await self.call('POST', player, operation['path'], body=operation['payload'], category='retry')
        assert retry['repeated'] and retry['event_id'] == ack['event_id']

    async def reactions(self, room, source, *, changes=(('PUT', True), ('DELETE', False)), acknowledge=True):
        player = room.players[1]; feed = self.feed(player); cid = feed.channel('common')['id']
        watchers = [a for a in [room.host, *room.players] if not self.ui_mode or self.feed(a).selected == cid]
        await self.wait_source(source, {a.id for a in watchers})
        if acknowledge:
            await self.call('POST', player, room.v2 + f'/channels/{cid}/read',
                            body={'visible_item_id': source}, category='read_ack')
        kind, source_id = source.split(':')
        path = room.v2 + f'/channels/{cid}/items/{kind}/{source_id}/reactions'
        for method, present in changes:
            rid = str(uuid4()); start = time.monotonic(); body = {'client_request_id': rid, 'emoji': '🐺'}
            ack = await self.call(method, player, path, body=body, category='reaction')
            assert ack['present'] == present
            self.operations.append({'request_id': rid, 'actor': player.id, 'category': 'reaction',
                                    'room': room.id, 'start': start})
            await self.until(lambda: all(any(r['emoji'] == '🐺' for r in self.feed(a).items[source]['reactions']) == present
                                        for a in watchers))

    async def realistic_activity(self):
        from checkpoint_g_workload import realistic_plan, plan_manifest, execute_plan, validate_observation, validate_activity_http
        args = self.args
        actions = realistic_plan(args.rooms, args.players, args.duration, args.chat_interval_seconds)
        manifest = plan_manifest(actions, args.rooms, args.players, args.duration, args.chat_interval_seconds)
        assert manifest == args.activity_manifest
        self.realistic_votes = {}

        async def perform(action):
            room = self.rooms[action.room]
            if action.kind == 'chat':
                player = room.players[action.seat]
                kind = 'team' if self.feed(player).channels[self.feed(player).selected]['kind'] == 'team' else 'common'
                await self.chat(room, player, kind, 'human ' + action.id)
            elif action.kind == 'host_note':
                await self.command(room.host, room.v1 + f'/game/players/{room.players[action.sequence % len(room.players)].id}/actions',
                    'host_action', action='note', text='G paced note ' + action.id)
            elif action.kind == 'vote_open':
                ack = await self.command(room.host, room.v1 + '/votes', 'host_action', visibility='public')
                room.vote_id = ack['vote_round_id']
                self.realistic_votes[room.id] = action.sequence
            elif action.kind in ('vote', 'vote_change'):
                await self.until(lambda: self.realistic_votes.get(room.id) == action.sequence)
                player = room.players[action.seat]
                choice = 'skip' if action.kind == 'vote' and action.seat % 10 == 3 else 'target'
                target = room.players[(action.seat + (2 if action.kind == 'vote_change' else 1)) % len(room.players)]
                await self.command(player, room.v2 + f'/votes/{room.vote_id}/ballots', 'vote',
                    choice=choice, expected_visibility='public', **({'target_user_id':str(target.id)} if choice == 'target' else {}))
                self.operations[-1].update(room=room.id, public_ballot=True)
            elif action.kind == 'vote_close':
                await self.until(lambda: self.realistic_votes.get(room.id) == action.sequence)
                await self.command(room.host, room.v1 + f'/votes/{room.vote_id}/close', 'host_action')
                self.realistic_votes.pop(room.id)
            elif action.kind == 'reaction':
                common = self.feed(room.host).channel('common')['id']
                def latest():
                    return next((op for op in reversed(self.operations)
                        if op.get('channel_id') == common and op.get('phase') == 'steady'), None)
                await self.until(lambda: latest() is not None)
                # ChatPanel.react always commits a direct read before the
                # emoji write. Loaded timeline rows alone can precede the
                # coalesced250ms ACK; preserve this real UI RPC dependency.
                await self.reactions(room, latest()['source'], changes=(('PUT',True),))
            else:
                raise AssertionError('Unknown planned human action')

        observed, elapsed = await execute_plan(actions, perform, args.duration, owned_tasks=self.traffic_tasks)
        chat_lags = [max(0,(r['started_seconds']-r['scheduled_seconds'])*1000) for r in observed if r['kind']=='chat']
        other_lags = [max(0,(r['started_seconds']-r['scheduled_seconds'])*1000) for r in observed if r['kind']!='chat']
        background = {'offered':manifest['action_counts'].get('chat',0), 'schedule_seconds':args.duration,
            'actual_seconds':round(elapsed,3), 'chat_per_second_target':args.rate, 'launch_schedule_lag':stats(chat_lags)}
        burst = {'executed':False, 'launch_to_complete_seconds':None, 'launch_span_seconds':None,
            'host_launch_to_complete_seconds':None, 'includes_parallel_public_ballots':False}
        self.human_activity = {'manifest':manifest, 'actions':observed, 'other_action_launch_lag':stats(other_lags)}
        validate_observation({'human_activity':self.human_activity, 'background':background,
            'burst_commands':0, 'burst':burst}, rooms=args.rooms, players=args.players,
            duration=args.duration, chat_interval=args.chat_interval_seconds)
        validate_activity_http({'phase_http_statuses':dict(self.phase_statuses)},manifest['action_counts'])
        return background, burst

    async def private_checks(self):
        room = self.rooms[0]; host, sender, observer = room.host, room.players[0], room.players[-1]
        if self.ui_mode:
            await asyncio.gather(*(self.feed(a).select('vote') for a in [room.host, *room.players]))
        await self.command(host, room.v1 + f'/votes/{room.vote_id}/close', 'host')
        secret = await self.command(host, room.v1 + '/votes', 'host', visibility='secret')
        # Finish all public lifecycle refreshes before comparing private metadata.
        await self.until(lambda: all('vote_activity:' + secret['event_id'] in self.feed(a).seen
                                    for a in [room.host, *room.players]))
        if self.ui_mode: await asyncio.gather(*(self.feed(a).drain() for a in [room.host, *room.players]))
        baseline = await self.call('GET', observer, room.v2 + '/sync', category='privacy')
        metadata_path=room.v2 + ('/channels/snapshot' if self.ui_mode and self.args.metadata_mode=='snapshot' else '/channels')
        catalog = await self.call('GET', observer, metadata_path, category='privacy')
        read_state = await self.call('GET', observer, room.v2+'/channels/read-state',category='privacy') if metadata_path.endswith('/snapshot') else None
        await self.command(sender, room.v2 + f'/votes/{secret["vote_round_id"]}/ballots', 'secret_vote',
                           choice='target', target_user_id=str(room.players[1].id), expected_visibility='secret')
        dm = self.feed(sender).channel('moderator_dm')
        if self.ui_mode:
            await asyncio.gather(self.feed(sender).select('moderator_dm'),
                self.feed(host).select('moderator_dm', participant_user_id=str(sender.id)))
        ack = await self.command(sender, room.v2 + f'/channels/{dm["id"]}/messages', 'dm', text='G private 🔒')
        self.operations[-1].update(room=room.id, source='chat:' + ack['id'], recipients={host.id, sender.id})
        await self.wait_source('chat:' + ack['id'], {host.id, sender.id})
        await self.command(host, room.v1 + f'/game/players/{sender.id}/actions', 'host', action='note', text='G private host note')
        after = await self.call('GET', observer, room.v2 + '/sync', params={'cursor': baseline['next_cursor']}, category='privacy')
        assert after['deliveries'] == [] and after['next_cursor'] == baseline['next_cursor']
        assert catalog == await self.call('GET', observer, metadata_path, category='privacy')
        if read_state is not None:
            assert read_state == await self.call('GET', observer, room.v2+'/channels/read-state',category='privacy')
        state = await self.call('GET', observer, room.v2 + '/votes/' + secret['vote_round_id'], category='privacy')
        assert state['my_choice'] is None and state['my_target_user_id'] is None and state['submitted_count'] is None
        self.passed('secret-ballot-dm-and-host-note-do-not-change-unrelated-cursor-catalog-or-tally')

    async def reconcile(self):
        ids = [room.id for room in self.rooms]
        async with session_factory()() as db:
            events = (await db.scalars(select(GameEvent).where(GameEvent.room_id.in_(ids)))).all()
            chats = (await db.scalars(select(ChatMessage).where(ChatMessage.room_id.in_(ids)))).all()
            public = (await db.scalars(select(VoteActivity).where(VoteActivity.room_id.in_(ids), VoteActivity.ballot_event_id.is_not(None)))).all()
            deliveries = (await db.scalars(select(RoomDelivery).where(RoomDelivery.room_id.in_(ids)))).all()
            missing_outbox = await db.scalar(select(func.count()).select_from(GameEvent).outerjoin(Outbox,
                Outbox.event_id == GameEvent.id).where(GameEvent.room_id.in_(ids), Outbox.id.is_(None)))
            pending = await db.scalar(select(func.count()).select_from(Outbox).join(GameEvent,
                GameEvent.id == Outbox.event_id).where(GameEvent.room_id.in_(ids), Outbox.published_at.is_(None)))
            schema = await db.scalar(text('SELECT version_num FROM alembic_version'))
            database_bytes = await db.scalar(text('SELECT pg_database_size(current_database())'))
        requested = Counter(str(event.client_request_id) for event in events if event.client_request_id)
        assert all(requested[op['request_id']] == 1 for op in self.operations), 'Lost or duplicate acknowledged intent'
        chat_events = {str(chat.id): str(chat.event_id) for chat in chats}
        public_sources = {str(row.ballot_event_id): ('vote_activity:' + str(row.id), str(row.event_id)) for row in public}
        expected = []
        for op in self.operations:
            if op.get('source'):
                expected.append((op, op['source'], chat_events[op['source'].split(':')[1]], op['recipients']))
            elif op.get('public_ballot'):
                source, eid = public_sources[op['ack']['event_id']]
                room = next(room for room in self.rooms if room.id == op['room'])
                expected.append((op, source, eid, {a.id for a in [room.host, *room.players]}))
        assert len(chats) == sum(bool(op.get('source')) for op in self.operations)
        assert len(public) == sum(bool(op.get('public_ballot')) for op in self.operations)
        delivery_ms, loaded_ms = [], []
        active_by_phase = {}
        by_event = {}
        for row in deliveries: by_event.setdefault(str(row.source_event_id), []).append(row)
        for op, source, event_id, users in expected:
            rows = by_event.get(event_id, [])
            audience = {row.user_id for row in rows}
            assert audience == users, 'Persisted audience mismatch'
            await self.wait_source(source, users)
            # Refresh after waiting; the first pass can precede the final frame.
            assert {uid for uid, feed in self.feeds.items() if source in feed.seen} == users, 'Cross-room/team/DM timeline mismatch'
            await self.until(lambda: all(str(row.id) in self.feeds[row.user_id].deliveries for row in rows))
            for row in rows:
                received = self.feeds[row.user_id].deliveries.get(str(row.id))
                assert received is not None, 'Committed delivery never recovered'
                delivery_ms.append((received - op['start']) * 1000)
            if op['category'] == 'chat':
                measured = op['live_recipients'] if self.ui_mode else users
                for uid in measured:
                    observed = self.feeds[uid].live_seen[source] if self.ui_mode else self.feeds[uid].seen[source]
                    value = (observed-op['start'])*1000
                    loaded_ms.append(value); active_by_phase.setdefault(op['phase'],[]).append(value)
        assert missing_outbox == 0 and pending == 0
        chat_distribution = Counter((str(chat.room_id), chat.channel) for chat in chats)
        assert all(chat_distribution[(str(room.id), kind)] > 0 for room in self.rooms for kind in ('common', 'team'))
        self.passed('all-acked-intents-have-one-event-and-exact-chat-public-ballot-audiences',
                    unique_intents=len(self.operations), chat_sources=len(chats), public_ballot_sources=len(public))
        self.passed('all-expected-sources-loaded-and-deliveries-recovered-with-no-cross-room-team-dm-leak',
                    recipient_pairs=sum(len(row[3]) for row in expected))
        self.passed('journal-and-outbox-complete-and-drained', events=len(events), pending_outbox=pending)
        return {'schema': schema, 'database_bytes': database_bytes, 'events': len(events),
            'acknowledged_intents': len(self.operations), 'chat_sources': len(chats), 'public_ballot_sources': len(public),
            'missing_acked_intents': 0, 'missing_recipient_pairs': 0, 'wrong_recipient_pairs': 0,
            'missing_outbox': missing_outbox, 'pending_outbox': pending,
            'chat_by_room': [{'common': chat_distribution[(str(room.id), 'common')],
                'team': chat_distribution[(str(room.id), 'team')], 'dm': chat_distribution[(str(room.id), 'host')]}
                for room in self.rooms],
            'invalidation_from_intent': stats(delivery_ms), 'chat_timeline_loaded_from_intent': stats(loaded_ms),
            'active_chat_loaded_by_phase':{phase:stats(values) for phase,values in active_by_phase.items()},
            'inactive_history_included_in_latency':False if self.ui_mode else None}

    async def run(self):
        env_url = urlsplit(os.environ.get('DATABASE_URL', ''))
        token = os.environ.get('CHECKPOINT_G_LOAD_RUN_ID', '')
        assert len(token) == 12 and all(c in '0123456789abcdef' for c in token)
        if (env_url.hostname not in ('127.0.0.1', 'localhost') or env_url.port != 55432
                or env_url.path != '/ma_soi_load_g_' + token):
            raise RuntimeError('Refusing load outside the owned disposable database')
        self.set_phase('setup')
        self.rooms = await seed(self.args.rooms, self.args.players)
        from checkpoint_g_runner import RunnerClients,RunnerProbe
        self.runner_probe = RunnerProbe()
        async with self.runner_probe as runner_probe, RunnerClients(self.api_url,
            pools=getattr(self.args,'http_client_pools',1),keepalive_expiry=HTTP_KEEPALIVE_EXPIRY_SECONDS,
            max_connections=getattr(self.args,'http_max_connections',200),
            max_keepalive_connections=getattr(self.args,'http_max_keepalive_connections',100),
            transport_processes=getattr(self.args,'http_transport_processes',0),probe=runner_probe,
            resource_processes=getattr(self,'resource_processes',None),
            actor_routing=getattr(self.args,'http_actor_routing','uuid-modulo')) as client:
            self.client = client; self.runner_probe = runner_probe
            client.register_actors(actor.id for room in self.rooms for actor in (room.host,*room.players))
            try:
                semaphore = asyncio.Semaphore(12)
                async def prepare(room, actor):
                    async with semaphore:
                        feed = Feed(self, room, actor); self.feeds[actor.id] = feed
                        await feed.prepare(); await feed.connect()
                await asyncio.gather(*(prepare(room, actor) for room in self.rooms for actor in [room.host, *room.players]))
                count = self.args.rooms * (self.args.players + 1)
                assert sum(feed.online for feed in self.feeds.values()) == count
                self.passed('all-distinct-player-and-host-sockets-ready-on-v2', player_sockets=self.args.rooms * self.args.players,
                            host_sockets=self.args.rooms, actual_sockets=count)
                if self.args.browser_samples:
                    from checkpoint_g_browser import BrowserSamples
                    self.browser = BrowserSamples(self,self.args.browser_samples)
                    await self.browser.start()
                    self.passed('real-production-ui-desktop-mobile-browser-samples-ready', extra_browser_sockets=self.args.browser_samples)
                self.set_phase('controls')
                for room in self.rooms:
                    ack = await self.command(room.host, room.v1 + '/votes', 'host', visibility='public')
                    room.vote_id = ack['vote_round_id']
                first = self.rooms[0]; await self.chat(first, first.players[0], 'common', 'idempotency')
                original = self.operations[-1]
                retry = await self.call('POST', first.players[0], original['path'], body=original['payload'], category='retry')
                assert retry['repeated'] and retry['id'] == original['ack']['id']
                await self.wait_source(original['source'], original['recipients'])
                self.passed('same-intent-retry-returns-original-chat-source')
                await self.reactions(first, original['source'])
                self.passed('reaction-add-remove-read-checkpoint-and-live-source-refresh')
                if self.ui_mode:
                    await self.drain_active()
                    await asyncio.gather(*(self.feed(player).select('team') for room in self.rooms
                        for seat,player in enumerate(room.players) if seat%4==0))

                realistic = getattr(self.args, 'workload_profile', 'stress-v1') == 'realistic-v1'
                if realistic:
                    # Exercise rapid target/change/skip/withdraw and retry as
                    # functional controls, not as normal measured human traffic.
                    for room in self.rooms:
                        await self.ballots(room)
                        await self.command(room.host, room.v1 + f'/votes/{room.vote_id}/close', 'host')
                    await self.drain_active()

                async def traffic():
                    began = time.monotonic(); tasks = self.traffic_tasks; launch_lag = []
                    total = round(self.args.duration * self.args.rate)
                    for i in range(total):
                        await asyncio.sleep(max(0, began + i / self.args.rate - time.monotonic()))
                        launch_lag.append(max(0,(time.monotonic()-(began+i/self.args.rate))*1000))
                        room = self.rooms[i % len(self.rooms)]
                        player = room.players[(i // len(self.rooms)) % len(room.players)]
                        kind = ('team' if self.feed(player).channels[self.feed(player).selected]['kind']=='team' else 'common') if self.ui_mode else (
                            'team' if (i // len(self.rooms)) % 4 == 0 else 'common')
                        tasks.append(asyncio.create_task(self.chat(room, player,kind,f'background {i}')))
                    await asyncio.gather(*tasks)
                    await asyncio.sleep(max(0, began + self.args.duration - time.monotonic()))
                    return {'offered': total, 'schedule_seconds': self.args.duration,
                            'actual_seconds': round(time.monotonic() - began, 3), 'chat_per_second_target': self.args.rate,
                            'launch_schedule_lag': stats(launch_lag)}
                async def burst():
                    if self.ui_mode:
                        await asyncio.sleep(self.args.duration/2); self.set_phase('burst')
                    start = time.monotonic(); launched = []; completed = []
                    async def one(i):
                        await asyncio.sleep(i / max(1, self.args.burst))
                        launched.append(time.monotonic())
                        room = self.rooms[i % len(self.rooms)]
                        await self.command(room.host, room.v1 + f'/game/players/{room.players[0].id}/actions',
                                           'host_burst', action='note', text=f'G burst note {i}')
                        completed.append(time.monotonic())
                    jobs = [one(i) for i in range(self.args.burst)]
                    if self.ui_mode: jobs.extend(self.ballots(room) for room in self.rooms)
                    await gather_owned(*jobs)
                    if self.ui_mode: self.set_phase('steady')
                    return {'launch_to_complete_seconds': round(time.monotonic() - start, 3),
                            'launch_span_seconds': round(max(launched) - min(launched), 3) if launched else 0,
                            'host_launch_to_complete_seconds':round(max(completed)-start,3) if completed else 0,
                            'includes_parallel_public_ballots':self.ui_mode}
                async def live_reactions():
                    await asyncio.sleep(self.args.duration/4)
                    common = self.feed(first.host).channel('common')['id']
                    await self.until(lambda:any(op.get('channel_id')==common and op.get('phase')=='steady' for op in self.operations))
                    source = next(op['source'] for op in reversed(self.operations) if op.get('channel_id')==common and op.get('phase')=='steady')
                    await self.reactions(first,source)
                self.set_phase('steady' if self.ui_mode else 'steady_burst')
                if realistic:
                    background, burst_wall = await self.realistic_activity()
                    self.passed('paced-human-chat-vote-host-and-reactions-with-functional-controls-separated', **background)
                else:
                    background, burst_wall, _ = await gather_owned(traffic(), burst(), live_reactions() if self.ui_mode
                        else asyncio.gather(*(self.ballots(room) for room in self.rooms)))
                    self.passed('paced-common-team-chat-public-target-change-skip-withdraw-and-host-burst', **background)
                if self.ui_mode:
                    self.set_phase('drain'); await self.drain_active()

                # Stop one real socket per room. Keep its own checkpoint; commit
                # four sources while offline, page HTTP recovery, then resume WS.
                offline = [self.feed(room.players[0]) for room in self.rooms]
                self.set_phase('recovery')
                for feed in offline: await feed.disconnect(drain_requests=True)
                for room in self.rooms:
                    for i in range(4): await self.chat(room, room.host, 'common', f'offline {room.id} {i}')
                await asyncio.gather(*(feed.recover() for feed in offline))
                if self.recovery_page_size == 2:
                    assert all(feed.recovery_pages >= 2 for feed in offline)
                self.passed('disconnect-http-paginated-recovery-and-websocket-resume-per-actor',
                            recovered_actors=len(offline), pages=sum(feed.recovery_pages for feed in offline))
                if self.ui_mode: await self.drain_active()
                self.set_phase('privacy')
                if realistic and first.id not in self.realistic_votes:
                    ack = await self.command(first.host, first.v1 + '/votes', 'host', visibility='public')
                    first.vote_id = ack['vote_round_id']
                await self.private_checks()
                # Let the worker finish publishing; this is not part of ACK latency.
                for _ in range(100):
                    async with session_factory()() as db:
                        pending = await db.scalar(select(func.count()).select_from(Outbox).where(Outbox.published_at.is_(None)))
                    if pending == 0: break
                    await asyncio.sleep(.1)
                if self.browser:
                    self.set_phase('browser_report')
                    self.browser_result = await self.browser.report()
                    self.passed('visible-render-dom-heap-one-socket-and-selected-only-browser-requests',
                                browser_render_pairs=self.browser_result['render_from_intent']['n'])
                    await self.browser.close(); self.browser=None
                if self.ui_mode:
                    self.set_phase('audit'); self.auditing=True
                    for feed in self.feeds.values():
                        if feed.poll_task: feed.poll_task.cancel()
                    await asyncio.gather(*(feed.drain() for feed in self.feeds.values()))
                    gate=asyncio.Semaphore(6)
                    async def audit(feed):
                        async with gate: await feed.audit()
                    await asyncio.gather(*(audit(feed) for feed in self.feeds.values()))
                    self.passed('inactive-history-audited-after-measured-windows-without-loading-it-live',
                                history_reads=sum(f.history_reads for f in self.feeds.values()))
                self.set_phase('reconcile')
                reconciliation = await self.reconcile()
                assert not self.feed_errors
                assert sum(feed.online for feed in self.feeds.values()) == count
                await client.checkpoint()
                return {'result': 'pass', 'scope': 'selected-channel-local-smoke' if self.ui_mode else 'protocol-v2-local-smoke', 'checks': self.checks,
                    '_runner_http_profiles':client.raw_transport_profiles,
                    'workload': {'rooms': self.args.rooms, 'players_per_room': self.args.players,
                        'player_sockets': self.args.rooms * self.args.players, 'host_sockets': self.args.rooms,
                        'actual_initial_sockets': count, 'background': background, 'burst_commands': self.args.burst,
                        'profile':getattr(self.args,'workload_profile','stress-v1'),
                        'protocol_item_retention':'source-times-full-reactions-v1',
                        'human_activity':getattr(self,'human_activity',None),
                        'extra_browser_sockets':self.args.browser_samples,
                        'total_sockets_during_measurement':count+self.args.browser_samples,
                        'burst': burst_wall, 'team_send_in_day': True,
                        'pagination_limit': self.page_size, 'recovery_pagination_limit': self.recovery_page_size}, 'http_statuses': dict(self.http_statuses),
                    'http_latency': {key: stats(values) for key, values in self.latencies.items()},
                    'phase_http_latency':{key:stats(values) for key,values in self.phase_latencies.items()},
                    'phase_http_statuses':dict(self.phase_statuses),'phases':self.phase_log,
                    'timeline_requests_by_phase_kind':dict(self.timeline_requests),
                    'model_metadata_refresh_causes':dict(self.refresh_causes),
                    'http_attempts': self.http_attempts, 'max_http_inflight': self.max_http_inflight,
                    'actual_worker_requests':dict(self.worker_http),'actual_worker_requests_by_phase':dict(self.worker_http_phases),'actual_worker_websocket_handshakes':dict(self.worker_ws),
                    'runner_diagnostics': {**runner_probe.report(), 'snapshot':'before intentional feed/client teardown',
                        'http_transport_exceptions':dict(self.http_transport_exceptions),
                        'http_transport_failures':self.http_transport_failures, 'http_pool_max_connections':client.max_connections,
                        'http_client_pool_count':getattr(self.args,'http_client_pools',1),
                        'http_pool_max_connections_each':client.max_connections//client.pool_count,
                        'http_pool_keepalive_connections_each':client.max_keepalive_connections//client.pool_count,
                        'http_keepalive_expiry_seconds':HTTP_KEEPALIVE_EXPIRY_SECONDS,
                        'http_pool_keepalive_connections':client.max_keepalive_connections, 'http_inflight_at_report':self.http_inflight},
                    'feed_errors': dict(self.feed_errors), 'resyncs': sum(f.resyncs for f in self.feeds.values()),
                    'duplicate_invalidation_ids': sum(f.duplicate_invalidations for f in self.feeds.values()),
                    'reconciliation': reconciliation, 'machine': {'platform': platform.platform(), 'logical_cpus': os.cpu_count()},
                    'browser_samples':getattr(self,'browser_result',None),
                    'selected_channel_mode':self.ui_mode,'metadata_mode':self.args.metadata_mode,
                    'metadata_batch_ms':METADATA_BATCH_MS if self.ui_mode and self.args.metadata_mode=='snapshot' else None,
                    'read_ack_batch_ms':READ_BATCH_MS,'read_ack_model':'batched-loaded-selected-prefix',
                    'metadata_model_limits':(f'Ordinary metadata uses {METADATA_BATCH_MS}ms batches shared with the frontend; ACKs coalesce loaded selected prefixes for {READ_BATCH_MS}ms, using the same window as UI ReadQueue. Protocol visibility remains an approximation; actual viewport and urgent permission races are verified in Chromium.' if self.args.metadata_mode=='snapshot' else 'Historical paired metadata refresh; ACKs coalesce loaded selected prefixes, not actual DOM observations.'),
                    'g5_full_acceptance': False,
                    'limits': [('Protocol clients approximate selected timeline/sidebar/read-ACK behavior; browser samples execute the actual UI.' if self.ui_mode else 'Protocol clients load all authorized timelines.'),
                        'Protocol audit retains all source/timing/reaction observations and the latest full visible item; browser DOM/heap remains a separate measurement.',
                        ('Browser observations cover sampled viewports only.' if self.args.browser_samples else 'No browser/render sample in this run.'),
                        'Not a 500-player/20-room/600-second acceptance run; no render-latency SLO claim.',
                        'Fixture explicitly enables daytime team chat to exercise public voting and both chat types together.']}
            finally:
                for task in self.traffic_tasks:
                    if not task.done():task.cancel()
                await asyncio.gather(*self.traffic_tasks,return_exceptions=True)
                if self.browser: await self.browser.close()
                await asyncio.gather(*(feed.disconnect() for feed in self.feeds.values()), return_exceptions=True)
                await session_factory().kw['bind'].dispose()
