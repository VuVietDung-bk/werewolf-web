"""Offline URL-template prototype; no runner/library changes or capacity claim."""
import argparse
import asyncio
from collections import OrderedDict
import hashlib
import json
from pathlib import Path
import statistics
import time
from uuid import uuid4

import httpx


class URLTemplates:
    """Only immutable query-free URLs; retain no headers, cookies or responses."""
    def __init__(self, client, limit=4096):
        self.client = client
        self.limit = limit
        self.entries = OrderedDict()

    def resolve(self, path):
        if not isinstance(path, str) or '?' in path or '#' in path:
            return path
        found = self.entries.get(path)
        if found is not None:
            self.entries.move_to_end(path)
            return found
        # Public HTTPX builder keeps its exact relative/base/absolute semantics.
        found = self.client.build_request('GET', path).url
        self.entries[path] = found
        if len(self.entries) > self.limit:
            self.entries.popitem(last=False)
        return found

    def clear(self):
        self.entries.clear()


def signature(request):
    return (str(request.url), request.headers.raw, request.content,
            request.extensions.get('timeout'))


async def measure():
    checks = []; cases = []; timing = []
    for base in ('http://127.0.0.1:8029', 'http://127.0.0.1:8029/prefix/'):
        async with httpx.AsyncClient(base_url=base, trust_env=False, timeout=30) as client:
            templates = URLTemplates(client, limit=8)
            paths = ['/api/v2/rooms/' + str(uuid4()) + '/sync',
                     '/api/v2/rooms/' + str(uuid4()) + '/channels/' + str(uuid4()) + '/timeline',
                     '/api/rooms/x/chat/messages', '/api/rooms/tên làng/%20',
                     'relative/path', 'http://127.0.0.1:8031/absolute',
                     '/api/sync?cursor=not-retained', '/api/sync#not-retained']
            for path in paths:
                for params in (None, {}, {'cursor': 'A_-safe.opaque-token', 'limit': 30},
                               [('repeat', 'a'), ('repeat', 'b'), ('unicode', 'tiếng Việt')]):
                    for method in ('GET', 'POST'):
                        for actor in ('alpha', 'beta'):
                            options = dict(params=params, json=None if method == 'GET' else {'text': 'nội dung', 'client_request_id': actor},
                                headers={'Origin': 'http://localhost:5173', 'Cookie': 'ma_soi_session=' + actor, 'X-G5-Client-Sent': actor},
                                extensions={'checkpoint_g_runner_probe': None})
                            old = client.build_request(method, path, **options)
                            new = client.build_request(method, templates.resolve(path), **options)
                            assert signature(old) == signature(new)
                            cases.append(hashlib.sha256(repr(signature(old)).encode()).hexdigest())
            assert all('?' not in k and '#' not in k and not v.query and not v.fragment for k, v in templates.entries.items())
            checks.append('base prefix/absolute/unicode/escaping/params/headers/cookies/body/timeout parity; no query/fragment retained')
            for i in range(20): templates.resolve('/bounded/' + str(i))
            assert len(templates.entries) == 8 and '/bounded/0' not in templates.entries
            cached = templates.resolve('/bounded/19')
            assert templates.resolve('/bounded/19') is cached
            assert client.build_request('GET', cached, params={'cursor': 'one'}).url != client.build_request('GET', cached, params={'cursor': 'two'}).url
            assert not cached.query
            templates.clear(); assert not templates.entries
            checks.append('bounded LRU, immutable dynamic params, explicit clear releases templates')
            for name, method, params in [('read-with-cursor', 'GET', {'cursor': 'A' * 114, 'limit': 30}),
                                         ('command', 'POST', None)]:
                path = '/api/v2/rooms/' + str(uuid4()) + '/channels/' + str(uuid4()) + '/timeline'
                options = dict(params=params, json={'client_request_id': 'fixture', 'text': 'sample'} if method == 'POST' else None,
                               headers={'Origin': 'http://localhost:5173', 'Cookie': 'ma_soi_session=fixture'})
                samples = {'baseline': [], 'templates': []}
                for repeat in range(6):
                    for mode in (('baseline', 'templates') if repeat % 2 == 0 else ('templates', 'baseline')):
                        started = time.process_time()
                        for _ in range(5000):
                            url = path if mode == 'baseline' else templates.resolve(path)
                            client.build_request(method, url, **options)
                        samples[mode].append(time.process_time() - started)
                timing.append({'base_prefix': base.endswith('/prefix/'), 'case': name, 'iterations_per_sample': 5000,
                               'CPU_seconds_samples': samples, 'median_CPU_seconds': {k: statistics.median(v) for k, v in samples.items()}})
    return {'result': 'pass', 'parity_cases': len(cases), 'parity_digest': hashlib.sha256(''.join(cases).encode()).hexdigest(),
            'checks': checks, 'timing': timing, 'limits': ['Offline request construction only; no network, throughput or SLO qualification.',
                'No monkeypatch/private SDK access, no HTTP/DB ownership or workload timing changes.',
                'Prototype is not used by the active runner; application and canonical harness unchanged.']}


def main():
    p = argparse.ArgumentParser(description=__doc__); p.add_argument('--report', type=Path, required=True); args = p.parse_args()
    if args.report.exists(): p.error('Use a new report')
    result = asyncio.run(measure()); result['test_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with args.report.open('x') as f: json.dump(result, f, indent=2); f.write('\n')
    print(json.dumps({'result': result['result'], 'parity_cases': result['parity_cases'], 'checks': len(result['checks']), 'timing': result['timing']}), flush=True)


if __name__ == '__main__': main()
