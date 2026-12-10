"""Bounded teardown and value-free task diagnostics for owned load processes.

Called after the measurement window. These diagnostics never replace a final
per-PID profile or turn an interrupted lifespan into a successful run.
"""
import asyncio
import json
import os
from pathlib import Path
import signal
import time

API_GRACE_SECONDS = 30
OTHER_GRACE_SECONDS = 6
STACK_AFTER_SECONDS = 6
POLICY = 'bounded-api30-stack6-v1'


def stop_processes(processes, grace_seconds):
    """Signal all owned groups first, then use one shared deadline per batch."""
    began = time.monotonic()
    rows = {}
    for name, process in processes.items():
        row = rows[name] = {'pid': process.pid, 'alive_before_signal': process.poll() is None,
                             'term_sent': False, 'forced_kill': False}
        if row['alive_before_signal']:
            try:
                os.killpg(process.pid, signal.SIGTERM)
                row['term_sent'] = True
            except ProcessLookupError:
                pass
    deadline = began + grace_seconds
    pending = dict(processes)
    while pending and time.monotonic() < deadline:
        pending = {name: p for name, p in pending.items() if p.poll() is None}
        if pending:
            time.sleep(min(.05, max(0, deadline - time.monotonic())))
    for name, process in processes.items():
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
                rows[name]['forced_kill'] = True
            except ProcessLookupError:
                pass
    kill_deadline = time.monotonic() + 3
    for name, process in processes.items():
        process.wait(timeout=max(.001, kill_deadline - time.monotonic()))
        rows[name]['returncode'] = process.returncode
    return {'grace_seconds': grace_seconds, 'elapsed_seconds': round(time.monotonic() - began, 3),
            'processes': rows}


def read_api_shutdown(directory, processes):
    result = {}
    for name, process in processes.items():
        path = Path(directory) / ('api-shutdown-' + str(process.pid) + '.json')
        try:
            result[name] = json.loads(path.read_text()) if path.exists() else None
        except (OSError, ValueError):
            result[name] = {'pid': process.pid, 'invalid_marker': True}
    return result


def validate_api_shutdown(cleanup, expected_processes):
    """Check per-PID evidence; exit -SIGTERM is normal for current Uvicorn."""
    rows = cleanup['owned_process_shutdown']['api']['processes']
    markers = cleanup['owned_api_shutdown_markers']
    assert set(rows) == set(markers) == set(expected_processes)
    assert expected_processes
    for name, pid in expected_processes.items():
        row, marker = rows[name], markers[name]
        assert row['pid'] == pid and row['alive_before_signal'] and row['term_sent']
        assert not row['forced_kill'] and row['returncode'] in (0, -signal.SIGTERM)
        assert marker is not None and marker['pid'] == pid
        assert marker['policy'] == POLICY and marker['shutdown_complete'] is True
        assert marker['remaining_asgi_tasks'] == 0 and marker['forced_exit'] is False
        assert marker.get('shutdown_task_capture_error') is None
    assert cleanup['owned_api_processes_graceful'] is True


def validate_shutdown_policy(data, fixed):
    """Preserve old reports; a declared new policy requires all new evidence."""
    observed = data['services'].get('shutdown_policy')
    if fixed.get('owned_shutdown_policy') or observed:
        assert observed == fixed.get('owned_shutdown_policy', POLICY)
        validate_api_shutdown(data['cleanup'], data['services']['api_processes'])


def task_snapshot(tasks, *, limit=4096, depth=64):
    """Retain code locations only: no locals, names, arguments or task repr."""
    tasks = list(tasks)
    rows = []
    for task in tasks[:limit]:
        current = task.get_coro()
        frames = []
        seen = set()
        while current is not None and len(frames) < depth and id(current) not in seen:
            seen.add(id(current))
            frame = getattr(current, 'cr_frame', None) or getattr(current, 'gi_frame', None) or getattr(current, 'ag_frame', None)
            if frame is not None:
                frames.append({'file': frame.f_code.co_filename, 'function': frame.f_code.co_name,
                               'line': frame.f_lineno})
            current = (getattr(current, 'cr_await', None) or getattr(current, 'gi_yieldfrom', None)
                       or getattr(current, 'ag_await', None))
        rows.append({'done': task.done(), 'cancelled': task.cancelled(), 'frames': frames,
                     'await_chain_truncated': current is not None})
    return {'task_count': len(tasks), 'retained_tasks': len(rows), 'tasks_truncated': len(tasks) > limit,
            'tasks': rows}


async def capture_slow_shutdown(directory, server):
    await asyncio.sleep(STACK_AFTER_SECONDS)
    report = {'pid': os.getpid(), 'policy': POLICY, 'post_measurement_only': True,
              'remaining_asgi_tasks': len(server.server_state.tasks),
              **task_snapshot(asyncio.all_tasks())}
    path = Path(directory) / ('api-shutdown-tasks-' + str(os.getpid()) + '.json')
    with path.open('x') as sink:
        json.dump(report, sink, indent=2)
        sink.write('\n')
