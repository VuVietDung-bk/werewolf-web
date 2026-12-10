"""Validate adopted unread boundary source, real readonly pool/reset guard and schema."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4
import xml.etree.ElementTree as ET

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'docs/checkpoint-g'
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'backend')]
from run_checkpoint_g_load import provenance

PREFIX = 'sql-7-pg1425-validation-20261210'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(name, data):
    with (OUT / name).open('x') as sink:
        json.dump(data, sink, indent=2)
        sink.write('\n')


def main():
    before = provenance(True)
    review = json.loads((OUT / 'sql-7-live-context-bind-source-review-20261207.json').read_text())
    assert review['result'] == 'pass' and review['provenance_after'] == before and review['all_SQL_and_authorization_unchanged']
    assert not (OUT / (PREFIX + '.json')).exists()
    files = {str(p.relative_to(ROOT)): digest(p) for p in
        [Path(__file__), *sorted((ROOT / 'backend/tests').rglob('*.py'))]}
    contract = {'date': '2026-12-10', 'provenance': before, 'tests_and_controller_sha256': files,
        'source_review': 'sql-7-live-context-bind-source-review-20261207.json',
        'stages': ['migration', 'readonly pool/reset guard', 'all backend tests', 'alembic check'],
        'limits': ['Owned uniquely tagged DB only; stop on first failure; no capacity claim.',
                   'No source/test/controller edits during validation. Historical failed probe remains retained.']}
    save(PREFIX + '-contract.json', contract)
    stages = [('migration', [str(ROOT / '.venv/bin/alembic'), '-c', 'backend/alembic.ini', 'upgrade', 'head']),
        ('guard', [str(ROOT / '.venv/bin/pytest'), '-q', 'backend/tests/test_delivery_read_context.py',
                   '--junitxml=' + str(OUT / (PREFIX + '-guard.xml'))]),
        ('backend', [str(ROOT / '.venv/bin/pytest'), '-q', 'backend/tests',
                     '--junitxml=' + str(OUT / (PREFIX + '-backend.xml'))]),
        ('schema', [str(ROOT / '.venv/bin/alembic'), '-c', 'backend/alembic.ini', 'check'])]
    report = {'date': '2026-12-10', 'result': 'incomplete', 'provenance': before,
              'stages': [], 'capacity_qualified': False}
    nonce = uuid4().hex[:12]
    name, tag = 'ma_soi_livecontext_validation_' + nonce, 'SQL7 live context validation ' + nonce
    admin_url = 'postgresql://nobody@127.0.0.1:55432/postgres'
    created = False
    try:
        fixture = json.loads((OUT / 'sql-7-owned200-fixture-pg1425-20261210.json').read_text())
        report['postgresql_runtime_version']=fixture['postgresql_version']
        assert report['postgresql_runtime_version']=='14.25 (Ubuntu 14.25-0ubuntu0.22.04.2)'
        with psycopg.connect(admin_url, autocommit=True) as db:
            assert Path(db.execute('SHOW data_directory').fetchone()[0]) == Path(fixture['postgres']['data'])
            assert db.execute("SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend' AND pid<>pg_backend_pid()").fetchone()[0] == 0
            db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
            created = True
            db.execute(sql.SQL('COMMENT ON DATABASE {} IS {}').format(sql.Identifier(name), sql.Literal(tag)))
        env = {**os.environ, 'DATABASE_URL': 'postgresql+psycopg://nobody@127.0.0.1:55432/' + name,
               'APP_ENV': 'local', 'PYTHONPATH': str(ROOT / 'backend')}
        for label, command in stages:
            assert provenance(True) == before
            assert all(digest(ROOT / path) == pin for path, pin in files.items())
            print('Starting', label, flush=True)
            log = OUT / (PREFIX + '-' + label + '.txt')
            with log.open('x') as sink:
                result = subprocess.run(command, env=env, cwd=ROOT, stdout=sink, stderr=subprocess.STDOUT)
            report['stages'].append({'stage': label, 'returncode': result.returncode, 'log': log.name})
            print(label, result.returncode, flush=True)
            if result.returncode:
                break
            if label in ('guard', 'backend'):
                suite = ET.parse(OUT / (PREFIX + '-' + label + '.xml')).getroot()
                report[label + '_counts'] = {key: sum(int(s.attrib.get(key, 0)) for s in suite.iter('testsuite'))
                                             for key in ('tests', 'failures', 'errors', 'skipped')}
        report['result'] = 'pass' if len(report['stages']) == 4 and all(row['returncode'] == 0 for row in report['stages']) else 'fail'
    except BaseException as error:
        report['error'] = type(error).__name__
        raise
    finally:
        if created:
            with psycopg.connect(admin_url, autocommit=True) as db:
                actual = db.execute("SELECT shobj_description(oid,'pg_database') FROM pg_database WHERE datname=%s", (name,)).fetchone()
                assert actual == (tag,)
                db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
        report.update(cleanup={'owned_database_dropped': created}, source_unchanged=provenance(True) == before
            and all(digest(ROOT / path) == pin for path, pin in files.items()))
        save(PREFIX + '.json', report)
    print(json.dumps({key: report.get(key) for key in ('result', 'guard_counts', 'backend_counts', 'cleanup', 'source_unchanged')}), flush=True)
    if report['result'] != 'pass' or not report['source_unchanged']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
