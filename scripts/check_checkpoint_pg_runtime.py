"""Exercise PostgreSQL runtime guards against a closed real load case."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import tempfile

from assess_checkpoint_sql6 import assess
from checkpoint_g_preflight import generator_preflight, validate_generator_admission
from inspect_checkpoint_runner_resources import inspect
from run_checkpoint_g_load import ROOT, provenance


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        while block := stream.read(1024 * 1024):
            h.update(block)
    return h.hexdigest()


def rejected(call):
    try:
        call()
    except (AssertionError, KeyError, ValueError):
        return
    raise AssertionError('Mismatched PostgreSQL runtime accepted')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--raw', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    assert not args.report.exists()
    data = json.loads(args.raw.read_text())
    contract = json.loads(args.contract.read_text())
    case = next(c for c in contract['ordered_cases'] if contract['report_prefix'] + c['label'] + '.json' == args.raw.name)
    paths = [args.raw, args.raw.with_name(args.raw.stem + '-exit.json')]
    paths += [args.raw.parent / ref['file'] for ref in data['runner_diagnostics']['http_transport_profiles']]
    before = {p.name: digest(p) for p in paths}
    checks = []
    assert data['services']['postgresql_version'] == contract['fixed']['expected_pg_version']
    assert data['services']['postgresql_settings'] == contract['fixed']['expected_pg_settings']
    assert assess(data, case, contract, directory=args.raw.parent)['protocol_and_render_integrity'] == 'pass'
    checks.append('closed real case accepts its exact declared PG version/settings and actual exit0')
    for label, mutate in (
        ('wrong expected version', lambda c: c['fixed'].update(expected_pg_version='different-version')),
        ('wrong expected settings', lambda c: c['fixed']['expected_pg_settings']['max_connections'].update(setting='201')),
    ):
        wrong = copy.deepcopy(contract)
        mutate(wrong)
        rejected(lambda: assess(data, case, wrong, directory=args.raw.parent))
        checks.append('full assessor rejects ' + label + ' with unchanged healthy raw')
    for key in ('postgresql_version', 'postgresql_settings'):
        bad = {**data, 'services': copy.deepcopy(data['services'])}
        del bad['services'][key]
        rejected(lambda: assess(bad, case, contract, directory=args.raw.parent))
        checks.append('full assessor rejects missing observed ' + key)
    legacy = copy.deepcopy(contract)
    legacy['fixed'].pop('expected_pg_version')
    legacy['fixed'].pop('expected_pg_settings')
    assert assess(data, case, legacy, directory=args.raw.parent)['protocol_and_render_integrity'] == 'pass'
    checks.append('legacy unpinned contract retains its existing scope and all other checks')
    # Positive and negative admission tests use the same actually measured
    # workload shape. No new load or projection-based application claim.
    rate = data['workload']['background']['chat_per_second_target']
    pf = generator_preflight(data, inspect(args.raw), next_rooms=case['rooms'],
        next_players=case['players_per_room'], next_rate=rate)
    assert pf['ready']
    with tempfile.TemporaryDirectory(prefix='ma-soi-pg-runtime-guard-') as directory:
        directory = Path(directory)
        reference = directory / 'reference.json'
        reference.write_bytes(args.raw.read_bytes())
        admission = directory / 'admission.json'
        pf.update(reference=reference.name, reference_SHA256=digest(reference), provenance=data['provenance'],
            preflight_helper_sha256=digest(ROOT / 'scripts/checkpoint_g_preflight.py'))
        admission.write_text(json.dumps(pf))
        c = copy.deepcopy(contract)
        c.update(ordered_cases=[case], generator_preflight_report=admission.name,
            generator_preflight_SHA256=digest(admission))
        assert validate_generator_admission(c, directory)['recomputed_from_raw']
        checks.append('admission recomputes and accepts actual matching version/settings at its own shape')
        wrong = copy.deepcopy(c)
        wrong['fixed']['expected_pg_version'] = 'different-version'
        rejected(lambda: validate_generator_admission(wrong, directory))
        checks.append('admission rejects wrong expected PG version despite valid source/CPU/loop/hash')
        tampered = {**data, 'services': copy.deepcopy(data['services'])}
        tampered['services']['postgresql_version'] = 'different-version'
        reference.write_text(json.dumps(tampered))
        pf['reference_SHA256'] = digest(reference)
        admission.write_text(json.dumps(pf))
        c['generator_preflight_SHA256'] = digest(admission)
        rejected(lambda: validate_generator_admission(c, directory))
        checks.append('admission rejects changed observed version even with updated raw/admission digests')
    assert before == {p.name: digest(p) for p in paths}
    checks.append('original raw, eight HTTP sidecars and actual exit remain byte-identical')
    result = {'result': 'pass', 'provenance': provenance(True), 'checks': checks,
        'actual_PG_version': data['services']['postgresql_version'], 'original_artifact_sha256': before,
        'sources_sha256': {name: digest(ROOT / 'scripts' / name) for name in (
            'assess_checkpoint_sql6.py', 'checkpoint_g_preflight.py', Path(__file__).name)},
        'limits': ['Offline rejection/compatibility checks only; no app, SDK, workload or numerical gate changed.',
            'Legacy compatibility is not permission to omit runtime pins in a new qualification contract.']}
    with args.report.open('x') as sink:
        json.dump(result, sink, indent=2)
        sink.write('\n')
    print(json.dumps({'result': 'pass', 'checks': len(checks), 'actual_PG_version': result['actual_PG_version']}))


if __name__ == '__main__':
    main()
