"""Exact tails above the old limit, and rejection when the new bound is exceeded."""
import argparse
import hashlib
import json
from pathlib import Path

from checkpoint_g_diagnostics import MAX_RETAINED_SAMPLES, Measurements
from checkpoint_g_profiles import merge_metric


def exercise():
    checks = []
    tail = Measurements()
    for _ in range(50_000):
        tail.add(0)
    for _ in range(10_000):
        tail.add(100)
    report = tail.report(include_samples=True)
    assert report['n'] == report['sampled'] == 60_000
    assert report['p95_ms'] == 100 and report['max_ms'] == 100
    assert not report['truncated'] and report['retention_limit'] == MAX_RETAINED_SAMPLES
    checks.append('p95 includes a 100ms tail arriving after the old50000sample limit')

    other = Measurements()
    for _ in range(40_000):
        other.add(0)
    combined = merge_metric([json.loads(json.dumps(report)), other.report(include_samples=True)])
    assert combined['n'] == combined['sampled'] == 100_000
    assert combined['p95_ms'] == 100 and combined['total'] == 1_000_000
    checks.append('JSON roundtrip and weighted merge preserve the complete100000sample distribution')

    counts = tail.report('count')
    assert counts['p95'] == 100 and 'p95_ms' not in counts
    assert counts['n'] == counts['sampled'] == 60_000
    checks.append('count-unit query budgets retain their full distribution and field names')

    bounded = Measurements()
    for _ in range(MAX_RETAINED_SAMPLES):
        bounded.add(0)
    bounded.add(1000)
    overflow = bounded.report(include_samples=True)
    assert overflow['n'] == MAX_RETAINED_SAMPLES + 1
    assert overflow['sampled'] == MAX_RETAINED_SAMPLES and overflow['truncated']
    assert overflow['total'] == overflow['maximum'] == 1000
    try:
        merge_metric([overflow])
    except ValueError:
        pass
    else:
        raise AssertionError('Truncated raw samples were accepted after increasing retention')
    checks.append('hard bound remains enforced and any incomplete raw distribution still rejects aggregation')
    return {'result': 'pass', 'checks': checks, 'retention_limit': MAX_RETAINED_SAMPLES,
            'limits': ['Synthetic distribution checks, not a load or capacity test.',
                       'Higher retention increases profiler RAM and artifact size; actual runs must report these costs.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    if args.report.exists():
        parser.error('Choose a new report; keep old evidence')
    result = exercise()
    result['test_source_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with args.report.open('x') as output:
        json.dump(result, output, indent=2)
        output.write('\n')
    print(json.dumps({'result': result['result'], 'checks': len(result['checks'])}))


if __name__ == '__main__':
    main()
