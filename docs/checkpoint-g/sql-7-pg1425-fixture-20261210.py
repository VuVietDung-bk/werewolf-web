"""Recreate only absent disposable PG55432 and pinned local nginx after loss.

No downloads, changes to system services, reuse of another DB, or workload run.
"""
import hashlib
import json
import os
from pathlib import Path
import pwd
import shutil
import socket
import subprocess
import sys
import tempfile

import psycopg

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT/'docs/checkpoint-g'
sys.path[:0] = [str(ROOT/'scripts'),str(ROOT/'backend')]
from run_checkpoint_g_load import provenance
from app.db.pool_config import PoolSettings
from check_connection_budget import inspect_limits, plan


def save(name,data):
    with (OUT/name).open('x') as sink:
        json.dump(data,sink,indent=2)
        sink.write('\n')


def main():
    assert os.geteuid() == 0
    old = json.loads((OUT/'sql-7-owned200-fixture-20261207.json').read_text())
    before = provenance(True)
    cache = Path(old['nginx']['cached_binary'])
    assert hashlib.sha256(cache.read_bytes()).hexdigest() == old['nginx']['binary_sha256']
    assert hashlib.sha256(Path(old['nginx']['package']).read_bytes()).hexdigest() == old['nginx']['package_sha256']
    for port in (55432,8028,8029,56380,4178,*range(8031,8047)):
        with socket.socket() as probe:
            probe.settimeout(.2)
            assert probe.connect_ex(('127.0.0.1',port)) != 0, ('Occupied fixture port; do not reuse',port)
    assert not Path(old['postgres']['data']).exists()
    image = subprocess.check_output(['docker','image','inspect','redis:8.0-alpine','--format','{{.Id}}'],text=True).strip()
    assert image == old['redis_image_id']
    # Refuse active fixtures. Remove only stopped, exactly labeled pinned Redis.
    removed = []
    for identity in subprocess.check_output(['docker','ps','-aq','--filter','label=ma-soi-test=checkpoint-g-load'],text=True).split():
        item = json.loads(subprocess.check_output(['docker','inspect',identity],text=True))[0]
        assert item['Config']['Labels'].get('ma-soi-test') == 'checkpoint-g-load'
        assert item['Name'].startswith('/ma-soi-g-load-') and item['Image'] == image
        assert not item['State']['Running'] and item['State']['Status'] in ('created','exited')
        removed.append({'id':identity,'name':item['Name'],'status':item['State']['Status']})
    version = subprocess.check_output(['/usr/lib/postgresql/14/bin/postgres','--version'],text=True).strip()
    assert version == 'postgres (PostgreSQL) 14.25 (Ubuntu 14.25-0ubuntu0.22.04.2)'
    previous_pg_version=old['postgres']['version']
    save('sql-7-pg1425-fixture-contract-20261210.json',{'date':'2026-12-10','source':before,
        'previous_fixture_absent':old['postgres']['data'],'ports_verified_free':True,
        'expected_settings':old['postgresql_settings'],'expected_TimeZone':old['TimeZone'],
        'expected_version':version,'redis_image_id':image,'stopped_fixture_containers_to_remove':removed,
        'nginx_sha256':old['nginx']['binary_sha256'],'helper_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})
    for item in removed:
        subprocess.run(['docker','rm',item['id']],capture_output=True,check=True)
    owner = pwd.getpwnam('nobody')
    directory = Path(tempfile.mkdtemp(prefix='ma-soi-sql7-restored-'))
    os.chown(directory,owner.pw_uid,owner.pw_gid)
    data = directory/'data'
    prefix = ['runuser','-u','nobody','--']
    with (OUT/'sql-7-pg1425-fixture-20261210.txt').open('x') as log:
        subprocess.run([*prefix,'/usr/lib/postgresql/14/bin/initdb','-D',str(data),'--no-locale','-E','UTF8','--auth=trust'],
                       cwd='/tmp',stdout=log,stderr=subprocess.STDOUT,check=True)
        subprocess.run([*prefix,'/usr/lib/postgresql/14/bin/pg_ctl','-D',str(data),'-l',str(directory/'postgres.log'),
            '-o',f'-p 55432 -h 127.0.0.1 -k {directory} -c max_connections=200 -c timezone=Asia/Bangkok','start','-w'],
            cwd='/tmp',stdout=log,stderr=subprocess.STDOUT,check=True)
    with psycopg.connect('postgresql://nobody@127.0.0.1:55432/postgres',autocommit=True) as db:
        assert Path(db.execute('SHOW data_directory').fetchone()[0]).resolve() == data.resolve()
        db.execute('CREATE DATABASE ma_soi_ux2')
        settings = {name:{'setting':setting,'unit':unit} for name,setting,unit in db.execute(
            'SELECT name,setting,unit FROM pg_settings WHERE name=ANY(%s)',[list(old['postgresql_settings'])])}
        assert settings == old['postgresql_settings']
        assert db.execute('SHOW TimeZone').fetchone()[0] == old['TimeZone']
        assert db.execute('SHOW lc_collate').fetchone()[0] == 'C'
        current_server_version=db.execute('SHOW server_version').fetchone()[0]
        assert current_server_version=='14.25 (Ubuntu 14.25-0ubuntu0.22.04.2)'
        budget = plan(inspect_limits(db),api_workers=8,api_pool=PoolSettings(20,0),outbox_pool=PoolSettings(1,0),
                      runner_processes=1,runner_pool=PoolSettings(1,0))
        assert budget['result'] == 'pass' and budget['required_total'] == 176 and budget['effective_capacity'] == 197
        started = db.execute('SELECT pg_postmaster_start_time()').fetchone()[0].isoformat()
    binary = directory/'nginx'
    shutil.copy2(cache,binary)
    binary.chmod(0o755)
    subprocess.run([*prefix,str(binary),'-v'],cwd='/tmp',capture_output=True,check=True)
    assert hashlib.sha256(binary.read_bytes()).hexdigest() == old['nginx']['binary_sha256']
    record = {'date':'2026-12-10','result':'pass','provenance':before,
        'postgres':{'directory':str(directory),'data':str(data),'port':55432,'owner':'nobody','version':version,'started_at':started},
        'postgresql_settings':settings,'postgresql_version':current_server_version,'TimeZone':old['TimeZone'],
        'nginx':{**old['nginx'],'binary':str(binary)},'redis_image_id':image,'budget':budget,
        'helper_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'previous_PG_version':previous_pg_version,'configuration_changed_requires_fresh_cohort':True,
        'limits':['Only absent dedicated fixture recreated; no workload rerun or old result substituted.',
                  'PG14.25 is a new epoch; do not reuse14.24 qualification as this epoch prerequisite. Other captured settings retained, not all uncaptured host state. No production change.']}
    save('sql-7-owned200-fixture-pg1425-20261210.json',record)
    print(json.dumps({'result':'pass','data':str(data),'nginx':str(binary),'budget':'176/197'}))


if __name__ == '__main__':
    main()
