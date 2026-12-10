"""Explicit fixture policies and identity checks, never application defaults."""
import asyncio
import importlib.util
from importlib.metadata import PackageNotFoundError, version

WS_ROUTING = ('round-robin', 'room-hash')
RUNNER_LOOPS = ('asyncio', 'uvloop')


def add_runner_loop_argument(parser):
    parser.add_argument('--runner-event-loop', choices=RUNNER_LOOPS, default='asyncio')


def validate_runner_loop_argument(parser, args):
    if args.runner_event_loop == 'uvloop' and importlib.util.find_spec('uvloop') is None:
        parser.error('--runner-event-loop uvloop requires the installed uvloop package')


def loop_identity():
    kind = type(asyncio.get_running_loop())
    implementation = kind.__module__.split('.')[0]
    try:
        uvloop_version = version('uvloop') if implementation == 'uvloop' else None
    except PackageNotFoundError:
        uvloop_version = None
    return {'implementation': implementation, 'class': kind.__module__ + '.' + kind.__qualname__,
            'uvloop_version': uvloop_version}


def run_parent(factory, choice):
    if choice not in RUNNER_LOOPS:
        raise ValueError('Unknown parent runner event loop')
    if choice == 'uvloop':
        import uvloop
        selected = uvloop.EventLoopPolicy()
    else:
        selected = asyncio.DefaultEventLoopPolicy()
    previous = asyncio.get_event_loop_policy()
    asyncio.set_event_loop_policy(selected)
    try:
        return asyncio.run(factory())
    finally:
        asyncio.set_event_loop_policy(previous)


def require_same_policies(current, previous):
    for key, default in (('websocket_routing', 'round-robin'), ('runner_event_loop', 'asyncio')):
        choices = WS_ROUTING if key == 'websocket_routing' else RUNNER_LOOPS
        assert current.get(key, default) in choices and previous.get(key, default) in choices
        assert current.get(key, default) == previous.get(key, default), 'Policy needs fresh prerequisite: ' + key


def validate_runtime_policy(data, fixed):
    services = data['services']
    ws = fixed.get('websocket_routing', 'round-robin')
    loop = fixed.get('runner_event_loop', 'asyncio')
    assert ws in WS_ROUTING and loop in RUNNER_LOOPS
    assert services.get('websocket_routing', 'round-robin') == ws, 'WebSocket routing differs from contract'
    assert services.get('runner_event_loop', 'asyncio') == loop, 'Parent runner loop differs from contract'
    if ws == 'room-hash':
        assert services.get('api_routing') == 'nginx', 'Room affinity requires owned nginx'
    if services.get('api_routing') == 'nginx':
        edge = services['edge']
        assert edge.get('websocket_routing', 'round-robin') == ws, 'Edge WebSocket policy differs'
        if 'websocket_routing' in fixed:
            assert edge['expected_config_sha256'] == edge['config_sha256'], 'Untracked edge configuration change'
            digest = edge['config_sha256']
            assert isinstance(digest, str) and len(digest) == 64 and all(c in '0123456789abcdef' for c in digest)
        if ws == 'room-hash':
            assert edge['websocket_allowed_methods'] == ['GET']
            assert edge['websocket_retry_policy'] == f'GET handshake error/timeout, <={services["api_workers"]}tries and <=2s; none after101'
    if 'websocket_routing' in fixed:
        assert 'websocket_routing' in services, 'Canonical contract requires explicit routing telemetry'
    if services.get('worker_ws_policy') == 'observed':
        assert services['worker_ws_proof'].get('websocket_routing', 'round-robin') == ws, 'Pinned WS proof policy differs'
    if 'runner_event_loop' in fixed:
        assert 'runner_event_loop' in services, 'Canonical contract requires explicit loop telemetry'
        actual = data['runner_diagnostics']['parent_event_loop']
        assert isinstance(actual, dict), 'Missing actual parent loop identity'
        assert actual['implementation'] == loop and actual['class'].startswith(loop + '.')
        if loop == 'uvloop':
            assert actual['uvloop_version'] == data['provenance']['dependencies']['uvloop']
            assert actual['uvloop_version'] is not None
        for child in data['runner_diagnostics'].get('http_transport_children', []):
            assert isinstance(child.get('event_loop'), dict), 'Missing actual HTTP child loop identity'
            assert child['event_loop']['implementation'] == 'asyncio', 'HTTP child must retain its declared stdlib loop'
            assert child['event_loop']['class'].startswith('asyncio.')
            assert child['event_loop']['uvloop_version'] is None
