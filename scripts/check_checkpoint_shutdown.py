"""Exercise owned Uvicorn shutdown, final lifespan evidence and forced teardown.

Uses ephemeral loopback sockets and controlled ASGI only; no DB, Redis, product
services or performance workload. The old six-second failure is preserved.
"""
import argparse
import asyncio
import copy
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from uuid import uuid4

from checkpoint_g_shutdown import (POLICY, read_api_shutdown, stop_processes,
                                    task_snapshot, validate_api_shutdown, validate_shutdown_policy)

ROOT = Path(__file__).resolve().parents[1]


def child(args):
    directory = Path(os.environ['CHECKPOINT_G_OWNED_DIR'])
    assert directory.parent == Path('/tmp') and directory.name.startswith('ma-soi-g-load-')
    assert args.token == os.environ['CHECKPOINT_G_LOAD_RUN_ID']
    if args.ignore_term:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        (directory / ('ready-' + str(os.getpid()))).touch()
        while True:
            time.sleep(1)
    from checkpoint_g_server import OwnedServer
    import uvicorn

    async def app(scope, receive, send):
        # Deliberately put sensitive values in locals and task names. The
        # shutdown diagnostic must record code locations without these values.
        private_action = 'PRIVATE_ROLE_ACTION_NOT_FOR_REPORT'
        if scope['type'] == 'lifespan':
            while True:
                message = await receive()
                if message['type'] == 'lifespan.startup':
                    await send({'type': 'lifespan.startup.complete'})
                elif message['type'] == 'lifespan.shutdown':
                    path = directory / ('api-profile-' + str(os.getpid()) + '.json')
                    with path.open('x') as sink:
                        json.dump({'pid': os.getpid(), 'controlled_lifespan_completed': True}, sink)
                    await send({'type': 'lifespan.shutdown.complete'})
                    return
        elif scope['type'] == 'websocket':
            await receive()
            await send({'type': 'websocket.accept'})
            asyncio.current_task().set_name(private_action)
            while (await receive())['type'] != 'websocket.disconnect':
                pass
            await asyncio.sleep(args.delay)
    listener = socket.fromfd(args.fd, socket.AF_INET, socket.SOCK_STREAM)
    os.close(args.fd)
    try:
        OwnedServer(uvicorn.Config(app, lifespan='on', ws='websockets-sansio',
                                  access_log=False, log_level='info')).run(sockets=[listener])
    finally:
        listener.close()


def service():
    from run_checkpoint_g_load import Services
    return Services(dict(os.environ), uuid4().hex[:12])


async def actual_server(*, legacy):
    from websockets.asyncio.client import connect
    owned = service()
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(32)
    listener.setblocking(False)
    port = listener.getsockname()[1]
    owned.launch('api', [sys.executable, __file__, '--child', '--fd', str(listener.fileno()),
                        '--delay', '8', '--token', owned.env['CHECKPOINT_G_LOAD_RUN_ID']],
                 pass_fds=(listener.fileno(),))
    process = owned.processes['api']
    try:
        deadline = time.monotonic() + 10
        while True:
            try:
                ws = await connect('ws://127.0.0.1:' + str(port), open_timeout=.5, proxy=None)
                break
            except (OSError, TimeoutError):
                assert process.poll() is None, (owned.logs / 'api.log').read_text()
                assert time.monotonic() < deadline
                await asyncio.sleep(.05)
        listener.close()
        if legacy:
            stopped = await asyncio.to_thread(stop_processes, owned.processes, 6)
            markers = read_api_shutdown(owned.logs, owned.processes)
            assert stopped['processes']['api']['forced_kill']
            assert stopped['processes']['api']['returncode'] == -signal.SIGKILL
            assert markers['api'] is None
            assert not (owned.logs / ('api-profile-' + str(process.pid) + '.json')).exists()
            log = (owned.logs / 'api.log').read_text()
            assert 'Waiting for background tasks' in log
            assert 'Application shutdown complete' not in log
            for file in owned.files:
                file.close()
            evidence = {'shutdown': stopped, 'markers': markers}
        else:
            await asyncio.to_thread(owned.close)
            cleanup = {'owned_process_shutdown': owned.shutdown_report,
                       'owned_api_shutdown_markers': owned.api_shutdown_markers,
                       'owned_api_processes_graceful': True}
            validate_api_shutdown(cleanup, {'api': process.pid})
            profile = json.loads((owned.logs / ('api-profile-' + str(process.pid) + '.json')).read_text())
            assert profile == {'pid': process.pid, 'controlled_lifespan_completed': True}
            path = owned.logs / ('api-shutdown-tasks-' + str(process.pid) + '.json')
            blob = path.read_bytes()
            stack = json.loads(blob)
            assert stack['post_measurement_only'] and stack['remaining_asgi_tasks'] == 1
            assert any(frame['function'] == 'app' for task in stack['tasks'] for frame in task['frames'])
            assert b'PRIVATE_ROLE_ACTION_NOT_FOR_REPORT' not in blob
            assert not stack['tasks_truncated']
            evidence = {'cleanup': cleanup, 'controlled_profile': profile,
                        'stack_file': path.name, 'stack_sha256': hashlib.sha256(blob).hexdigest(),
                        'stack_task_count': stack['task_count']}
        await ws.wait_closed()
        return {'logs': str(owned.logs), 'pid': process.pid, **evidence}
    finally:
        listener.close()
        if process.poll() is None:
            await asyncio.to_thread(stop_processes, owned.processes, .1)
        for file in owned.files:
            file.close()


def unresponsive_batch():
    owned = service()
    try:
        for index in range(3):
            owned.launch('controlled_' + str(index), [sys.executable, __file__, '--child',
                '--ignore-term', '--token', owned.env['CHECKPOINT_G_LOAD_RUN_ID']])
        deadline = time.monotonic() + 5
        while not all((owned.logs / ('ready-' + str(p.pid))).exists() for p in owned.processes.values()):
            assert time.monotonic() < deadline
            time.sleep(.02)
        result = stop_processes(owned.processes, .3)
        assert result['elapsed_seconds'] < 1.5
        assert all(row['forced_kill'] and row['returncode'] == -signal.SIGKILL for row in result['processes'].values())
        return result
    finally:
        stop_processes(owned.processes, .1)
        for file in owned.files:
            file.close()


async def snapshot_checks():
    private_value = 'LOCAL_SECRET_MUST_NOT_APPEAR'
    event = asyncio.Event()
    task = asyncio.create_task(event.wait(), name=private_value)
    await asyncio.sleep(0)
    try:
        snapshot = task_snapshot([task], limit=1, depth=1)
        assert private_value not in json.dumps(snapshot)
        assert snapshot['tasks'][0]['await_chain_truncated']
        assert task_snapshot([task, task], limit=1)['tasks_truncated']
        assert snapshot['tasks'][0]['frames'][0]['function'] == 'wait'
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def rejected(call):
    try:
        call()
    except (AssertionError, KeyError, TypeError):
        return
    raise AssertionError('Invalid shutdown accepted')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path)
    parser.add_argument('--child', action='store_true')
    parser.add_argument('--ignore-term', action='store_true')
    parser.add_argument('--token')
    parser.add_argument('--fd', type=int)
    parser.add_argument('--delay', type=float, default=0)
    args = parser.parse_args()
    if args.child:
        child(args)
        return
    assert args.report is not None and not args.report.exists()
    checks = []
    asyncio.run(snapshot_checks())
    checks.append('task snapshots omit locals/task names and explicitly mark count/depth truncation')
    legacy = asyncio.run(actual_server(legacy=True))
    checks.append('real Uvicorn8s ASGI cleanup reproduces legacy6s forced kill and missing final lifespan/profile')
    current = asyncio.run(actual_server(legacy=False))
    checks.append('actual Services.close permits8s drain within30s, retains complete lifespan marker/profile and value-free6s stack')
    checks.append('actual Uvicorn SIGTERM returncode accepted only with successful lifespan and zero remaining ASGI tasks')
    batch = unresponsive_batch()
    checks.append('three SIGTERM-resistant child groups are force-killed/reaped within one shared deadline and recorded as forced')
    good = current['cleanup']
    for label, mutate in [
        ('missing marker', lambda d: d['owned_api_shutdown_markers'].update(api=None)),
        ('wrong PID', lambda d: d['owned_api_shutdown_markers']['api'].update(pid=-1)),
        ('forced kill', lambda d: d['owned_process_shutdown']['api']['processes']['api'].update(forced_kill=True)),
        ('failed lifespan', lambda d: d['owned_api_shutdown_markers']['api'].update(shutdown_complete=False)),
        ('remaining ASGI task', lambda d: d['owned_api_shutdown_markers']['api'].update(remaining_asgi_tasks=1)),
        ('unexpected exit', lambda d: d['owned_process_shutdown']['api']['processes']['api'].update(returncode=1)),
        ('missing worker', lambda d: d['owned_api_shutdown_markers'].clear()),
    ]:
        bad = copy.deepcopy(good)
        mutate(bad)
        rejected(lambda: validate_api_shutdown(bad, {'api': current['pid']}))
        checks.append('reject ' + label + ' despite optimistic summary flag')
    data = {'services': {'shutdown_policy': POLICY, 'api_processes': {'api': current['pid']}},
            'cleanup': good}
    validate_shutdown_policy(data, {'owned_shutdown_policy': POLICY})
    validate_shutdown_policy(data, {})
    validate_shutdown_policy({'services': {}}, {})
    checks.append('assessor helper requires declared policy evidence, validates actual new reports and preserves historical compatibility')
    del data['services']['shutdown_policy']
    rejected(lambda: validate_shutdown_policy(data, {'owned_shutdown_policy': POLICY}))
    checks.append('new frozen contract rejects missing policy even if all other marker data exists')
    data['services']['shutdown_policy'] = POLICY
    bad = copy.deepcopy(data)
    bad['cleanup']['owned_api_shutdown_markers']['api']['shutdown_task_capture_error'] = 'OSError'
    rejected(lambda: validate_shutdown_policy(bad, {}))
    checks.append('new actual report cannot bypass diagnostic error by omitting policy from its contract')
    from run_checkpoint_g_load import provenance
    result = {'result': 'pass', 'checks': checks, 'policy': POLICY,
              'legacy_reproduction': legacy, 'current_shutdown': current,
              'unresponsive_batch': batch, 'provenance': provenance(True),
              'test_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'limits': ['Controlled ASGI lifecycle proof only; no production backend/DB/browser or capacity claim.',
                         'Eight-second delayed cleanup reproduces launcher ordering, not the unknown task cause on actual API7.']}
    with args.report.open('x') as sink:
        json.dump(result, sink, indent=2)
        sink.write('\n')
    print(json.dumps({'result': 'pass', 'checks': len(checks)}))


if __name__ == '__main__':
    main()
