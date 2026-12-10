"""Versioned, deterministic human activity plans for the owned load fixture.

These are workload assumptions, not measured user analytics or game rules.
Functional controls/recovery remain separate; stress-v1 preserves older runs.
"""
import asyncio
from collections import Counter
from dataclasses import asdict, dataclass
import hashlib
import json
import math
import time

REALISTIC = 'realistic-v1'
STRESS = 'stress-v1'
HOST_INTERVAL = 15
REACTION_INTERVAL = 30
VOTE_INTERVAL = 120
VOTE_WINDOW = 30


@dataclass(frozen=True)
class Action:
    id: str
    at: float
    kind: str
    room: int
    seat: int = 0
    sequence: int = 0


def realistic_plan(rooms, players, duration, chat_interval=25):
    if (type(rooms) is not int or not 2 <= rooms <= 20 or
            type(players) is not int or not 4 <= players <= 30 or rooms * players > 500 or
            not math.isfinite(duration) or not 2 <= duration <= 600 or
            type(chat_interval) is not int or chat_interval not in (20, 25, 30)):
        raise ValueError('Realistic bounds: 2–20 rooms, 4–30 players, <=500 players, 2–600s, chat interval20/25/30s')
    actions = []

    def add(at, kind, room, seat=0, sequence=0):
        if at < duration:
            actions.append(Action(f'{kind}:{room}:{seat}:{sequence}', round(at, 6), kind, room, seat, sequence))

    # Interleave rooms and stagger every actor. One actor sends once per cycle;
    # this is open-loop offered traffic, never a response-paced lighter load.
    rate = rooms * players / chat_interval
    for index in range(math.ceil(duration * rate)):
        add((index + .5) / rate, 'chat', index % rooms,
            (index // rooms) % players, index // (rooms * players))
    for room in range(rooms):
        for sequence in range(math.ceil(duration / HOST_INTERVAL)):
            add((room + .5) * HOST_INTERVAL / rooms + sequence * HOST_INTERVAL,
                'host_note', room, sequence=sequence)
        for sequence in range(math.ceil(duration / REACTION_INTERVAL)):
            add(15 + (room + .5) * 15 / rooms + sequence * REACTION_INTERVAL,
                'reaction', room, sequence=sequence)
        for sequence in range(math.ceil(duration / VOTE_INTERVAL)):
            start = 30 + room * 10 / rooms + sequence * VOTE_INTERVAL
            add(start, 'vote_open', room, sequence=sequence)
            for seat in range(players):
                if seat % 5 == 4:  #80% participate; abstention is not an error.
                    continue
                at = start + (seat + .5) * VOTE_WINDOW / players
                add(at, 'vote', room, seat, sequence)
                # A small fixed subset changes once, not target/change/skip/
                # withdraw for every actor within a single second.
                if seat % 10 == 0 and at + 3 < start + VOTE_WINDOW:
                    add(at + 3, 'vote_change', room, seat, sequence)
            add(start + VOTE_WINDOW, 'vote_close', room, sequence=sequence)
    return tuple(sorted(actions, key=lambda a: (a.at, a.id)))


def plan_manifest(actions, rooms, players, duration, chat_interval):
    return {'profile': REALISTIC, 'rooms': rooms, 'players_per_room': players,
        'duration_seconds': duration, 'chat_interval_seconds': chat_interval,
        'chat_per_second_target': rooms * players / chat_interval,
        'host_note_interval_seconds_per_room': HOST_INTERVAL,
        'reaction_interval_seconds_per_room': REACTION_INTERVAL,
        'vote_round_interval_seconds_per_room': VOTE_INTERVAL,
        'vote_window_seconds': VOTE_WINDOW, 'vote_participation_fraction': .8,
        'action_counts': dict(Counter(a.kind for a in actions)),
        'schedule_sha256': hashlib.sha256(json.dumps([asdict(a) for a in actions],
            sort_keys=True, separators=(',', ':')).encode()).hexdigest(),
        'limits': ['Chat cadence comes from owner instruction; remaining cadences are explicit provisional assumptions.',
            'Active daytime fixture; team chat is explicitly enabled. This is not a full day/night game simulation.',
            'DM, role request permissions, edits, retries, reaction removal and vote withdrawal remain functional checks, not recurring traffic.',
            'No injected host burst. Functional controls, recovery, privacy, audit and reconciliation are outside the steady activity window.']}


def configure_workload(args):
    """Explicit legacy --rate/--burst retain their original stress workload."""
    legacy = args.rate is not None or args.burst is not None
    args.workload_profile = args.workload_profile or (STRESS if legacy else REALISTIC)
    if args.workload_profile == REALISTIC:
        if legacy:
            raise ValueError('realistic-v1 derives rate from players; use --chat-interval-seconds, not --rate/--burst')
        args.ui_workload = True  #Realistic traffic always models selected-channel UI behavior.
        actions = realistic_plan(args.rooms, args.players, args.duration, args.chat_interval_seconds)
        args.rate = args.rooms * args.players / args.chat_interval_seconds
        args.burst = 0
        args.activity_manifest = plan_manifest(actions, args.rooms, args.players, args.duration, args.chat_interval_seconds)
    else:
        if args.chat_interval_seconds != 25:
            raise ValueError('--chat-interval-seconds applies only to realistic-v1')
        args.rate = 2 if args.rate is None else args.rate
        args.burst = 6 if args.burst is None else args.burst
        args.activity_manifest = {'profile': STRESS, 'legacy_explicit_rate_or_burst': legacy,
            'limits': ['Historical stress/protocol workload; not the realistic user-activity baseline.']}


async def execute_plan(actions, callback, duration, *, owned_tasks, clock=time.monotonic, sleep=asyncio.sleep):
    """Never drop/cap/retry a scheduled action; retain launch lag and join failures."""
    began = clock()
    observed = []

    async def sleep_until(deadline):
        # Loop timers can wake before a monotonic deadline. Keep the initial
        # yield even when late, then recheck the actual clock before offering
        # work. A 1ms minimum on retries avoids spinning on sub-ms timers.
        await sleep(max(0, deadline - clock()))
        while (remaining := deadline - clock()) > 0:
            await sleep(max(.001, remaining))

    async def one(action):
        started = clock() - began
        await callback(action)
        observed.append({'id': action.id, 'kind': action.kind,
            'scheduled_seconds': action.at, 'started_seconds': started,
            'completed_seconds': clock() - began})

    tasks = []
    try:
        for action in actions:
            await sleep_until(began + action.at)
            task = asyncio.create_task(one(action))
            tasks.append(task); owned_tasks.append(task)
            # Observe failure before offering further traffic. It remains a
            # failed run; never let background exceptions become green counts.
            for done in tasks:
                if done.done() and not done.cancelled():
                    done.result()
            tasks = [task for task in tasks if not task.done()]
        await asyncio.gather(*tasks)
        await sleep_until(began + duration)
    finally:
        for task in tasks:
            if not task.done(): task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    return observed, clock() - began


def validate_observation(workload, *, rooms, players, duration, chat_interval):
    """Recompute every offered action; a summary alone cannot hide underdrive."""
    actions = realistic_plan(rooms, players, duration, chat_interval)
    human = workload['human_activity']
    assert human['manifest'] == plan_manifest(actions, rooms, players, duration, chat_interval)
    observed = human['actions']
    assert len(observed) == len(actions)
    by_id = {row['id']: row for row in observed}
    assert len(by_id) == len(actions) and set(by_id) == {a.id for a in actions}
    for action in actions:
        row = by_id[action.id]
        assert row['kind'] == action.kind and row['scheduled_seconds'] == action.at
        assert all(math.isfinite(row[k]) for k in ('started_seconds', 'completed_seconds'))
        assert row['started_seconds'] + .000001 >= action.at
        assert row['completed_seconds'] >= row['started_seconds']
    expected = Counter(a.kind for a in actions)
    assert workload['background']['offered'] == expected['chat']
    assert workload['background']['chat_per_second_target'] == rooms * players / chat_interval
    assert workload['background']['schedule_seconds'] == duration
    assert workload['background']['actual_seconds'] + .001 >= duration
    assert workload['burst_commands'] == 0 and not workload['burst']['executed']
    return {'planned_actions': len(actions), 'action_counts': dict(expected),
        'schedule_sha256': human['manifest']['schedule_sha256']}


def validate_activity_http(data, counts):
    """Completed scheduler callbacks must correspond to actual steady HTTP writes."""
    expected = {'chat':counts.get('chat',0), 'vote':counts.get('vote',0)+counts.get('vote_change',0),
        'host_action':sum(counts.get(k,0) for k in ('host_note','vote_open','vote_close')),
        'reaction':counts.get('reaction',0)}
    observed = Counter()
    for key, n in data['phase_http_statuses'].items():
        phase, category, status = key.split(':')
        if phase == 'steady' and category in expected:
            assert status in ('200','201','204')
            observed[category] += n
    assert all(observed[k] == n for k,n in expected.items()), (dict(observed),expected)
    return expected
