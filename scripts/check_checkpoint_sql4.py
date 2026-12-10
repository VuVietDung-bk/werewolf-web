"""Owned SQL.4 transport-lifetime and controlled room-lock probes, never app DBs."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit,urlunsplit
from uuid import uuid4

import psycopg
from psycopg import sql

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--expect-released',action='store_true')
    parser.add_argument('--locks',action='store_true')
    args=parser.parse_args()
    if args.report.exists():parser.error('Choose a new report; never overwrite evidence')
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('127.0.0.1','localhost') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':parser.error('Use only disposable ma_soi_ux2 on localhost:55432')
    name='ma_soi_sql4_probe_'+uuid4().hex[:12]
    admin_url=urlunsplit(parsed._replace(scheme='postgresql',path='/postgres'))
    target=urlunsplit(parsed._replace(path='/'+name))
    with psycopg.connect(admin_url,autocommit=True) as admin:
        admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        result={'result':'fail'};lock_result=None
        try:
            os.environ.update(DATABASE_URL=target,APP_ENV='local')
            subprocess.run([str(ROOT/'.venv/bin/alembic'),'-c','backend/alembic.ini','upgrade','head'],cwd=ROOT,check=True,capture_output=True)
            sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'backend/tests')]
            from test_db_lifecycle import observe_http_lifecycle,observe_websocket_lifecycle,observe_icon_lifecycle
            async def run():
                from app.db.session import session_factory
                try:return {'http':await observe_http_lifecycle(),'websocket':await observe_websocket_lifecycle(),'upload':await observe_icon_lifecycle()}
                finally:await session_factory().kw['bind'].dispose()
            result=asyncio.run(run())
            if args.locks:
                from test_room_lock_lifecycle import observe_room_locks
                async def locks():
                    from app.db.session import session_factory
                    try:return await observe_room_locks()
                    finally:await session_factory().kw['bind'].dispose()
                lock_result=asyncio.run(locks())
            else:lock_result=None
            from run_checkpoint_g_load import file_fingerprint
            released=all(r['checked_out_while_send_blocked']==0 for rows in result.values() for r in rows)
            result.update(result='pass' if released or not args.expect_released else 'fail',all_transports_released=released,
                backend_source_sha256=file_fingerprint((ROOT/'backend/app').rglob('*.py')),
                limits=['ASGI send is deliberately blocked by the fixture; no production-latency percentile or capacity claim.'])
        except Exception as error:
            result={'result':'fail','error':{'type':type(error).__name__,'message':str(error)}}
        finally:admin.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
    if lock_result is not None:result['room_lock_probe']=lock_result
    result['owned_database_dropped']=True
    args.report.parent.mkdir(parents=True,exist_ok=True);args.report.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result))
    if result['result']!='pass':raise SystemExit(1)


if __name__=='__main__':main()
