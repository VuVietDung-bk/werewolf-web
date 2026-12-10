"""Verify large closed-report extraction without changing resource arithmetic."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile

import inspect_checkpoint_runner_resources as reader

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'docs/checkpoint-g'


def rejected(call):
    try:
        call()
    except (ValueError,AssertionError):
        return
    raise AssertionError('Invalid or incomplete resource report accepted')


def semantic(data):
    return {key:value for key,value in data.items() if key not in
            ('input','input_bytes','input_mtime_ns','selected_blocks','selected_block_cap_bytes','limits')}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    args = parser.parse_args()
    assert not args.report.exists()
    legacy_path = OUT/'sql-7-resource-reader-before-20261204.py'
    spec = importlib.util.spec_from_file_location('legacy_resource_reader',legacy_path)
    legacy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(legacy)
    small = OUT/'sql-7-cost-smoke-20261204-profiled.json'
    large = OUT/'sql-7-cost-probe100-20261204-normal1.json'
    original_hashes = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (small,large)}
    checks = []
    before, after = legacy.inspect(small), reader.inspect(small)
    assert semantic(before)==semantic(after)
    checks.append('actual legacy-compatible smoke resource/CPU/loop/transport results remain exactly equal')
    rejected(lambda:legacy.inspect(large))
    expanded = reader.inspect(large)
    assert expanded['selected_blocks']['resource_samples']['bytes']>legacy.LIMIT
    assert expanded['measured_steady_burst']['sampled_seconds']>170
    checks.append('reproduce legacy8MiB failure on real21MB normal1; read complete expanded block with stable source/CPU counters')
    # Controlled large irrelevant SQL-like content before all selected blocks;
    # selected values are copied from an actual report, never mock arithmetic.
    with tempfile.TemporaryDirectory(prefix='ma-soi-resource-reader-') as directory:
        path = Path(directory)/'owned.json'
        original = json.loads(small.read_text())
        base = {key:original[key] for key in ('runner_diagnostics','resource_samples','provenance')}
        path.write_text(json.dumps({'unused_sql_raw':'x'*(legacy.LIMIT+100),**base},ensure_ascii=False,indent=2)+'\n')
        assert semantic(reader.inspect(path))==semantic(after)
        checks.append('selected runner can start beyond first8MiB; large unrelated SQL-like raw remains undecoded')
        fake = {'unused':'nested keys/string Ma sói 🌙\n  "resource_samples": \\"escaped\\"',
                'nested':{'resource_samples':{'unrelated':True}},**base}
        path.write_text(json.dumps(fake,ensure_ascii=False,indent=2)+'\n')
        assert semantic(reader.inspect(path))==semantic(after)
        checks.append('UTF8, escaped newlines/quotes and nested names do not impersonate root fields')
        path.write_text(json.dumps({key:value for key,value in base.items() if key!='resource_samples'},indent=2)+'\n')
        rejected(lambda:reader.inspect(path))
        checks.append('reject genuinely missing selected block')
        text = json.dumps(base,indent=2)
        path.write_text(text[:-2])
        rejected(lambda:reader.inspect(path))
        checks.append('reject incomplete document closure')
        path.write_text(text[:-2]+',\n  "resource_samples": {}\n}\n')
        rejected(lambda:reader.inspect(path))
        checks.append('reject duplicate selected root key')
        path.write_text(text+'\n')
        cap = reader.MAX_SELECTED_BLOCK_BYTES
        try:
            reader.MAX_SELECTED_BLOCK_BYTES = 1024
            rejected(lambda:reader.inspect(path))
        finally:
            reader.MAX_SELECTED_BLOCK_BYTES = cap
        checks.append('enforce selected-block memory cap; no truncation or hidden sample dropping')
        original_selected = reader.selected_block
        changed = False
        def mutate(mapping,name):
            nonlocal changed
            result = original_selected(mapping,name)
            if not changed:
                with path.open('a') as sink:
                    sink.write(' ')
                changed = True
            return result
        try:
            reader.selected_block = mutate
            rejected(lambda:reader.inspect(path))
        finally:
            reader.selected_block = original_selected
        checks.append('reject file mutation during selected-block observation')
    assert original_hashes=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (small,large)}
    checks.append('actual smoke/normal raw remain byte-identical; no workload rerun or numerical gate change')
    result = {'result':'pass','checks':checks,'original_artifact_sha256':original_hashes,
              'legacy_reader_sha256':hashlib.sha256(legacy_path.read_bytes()).hexdigest(),
              'reader_sha256':hashlib.sha256(Path(reader.__file__).read_bytes()).hexdigest(),
              'test_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'expanded_report_resource_bytes':expanded['selected_blocks']['resource_samples']['bytes'],
              'capacity_qualified':False,'limits':['Offline reader regression only; current-generator gates still require explicit reassessment.']}
    with args.report.open('x') as sink:
        json.dump(result,sink,indent=2)
        sink.write('\n')
    print(json.dumps({'result':'pass','checks':len(checks),'expanded_resource_bytes':result['expanded_report_resource_bytes']}))


if __name__=='__main__':
    main()
