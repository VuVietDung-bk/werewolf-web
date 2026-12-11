"""Own local API/Vite/worker processes for repeatable UXR browser checks.

Uses only the dedicated ma_soi_uxr database. Refuses occupied application ports;
never stops pre-existing services. Docker DB/Redis must already be running.
"""
import argparse
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import httpx

ROOT=Path(__file__).resolve().parents[1]
PYTHON=str(ROOT/'.venv/bin/python')
SCRIPTS={'resources':'check_rla_resources.py','rla-edges':'check_rla_edges.py','rla':'check_rla.py','core':'check_uxr.py','lifecycle':'check_uxr_lifecycle.py','home':'check_uxr_home.py','mobile':'check_uxr_mobile_controls.py','edges':'check_uxr_home_edges.py','names':'check_name_layout.py'}


def main():
    def interrupted(signum, _frame):
        raise SystemExit(128+signum)
    signal.signal(signal.SIGTERM,interrupted)
    parser=argparse.ArgumentParser();parser.add_argument('--mode',choices=['postgres','redis'],required=True)
    parser.add_argument('--suite',choices=SCRIPTS,nargs='+',default=['core','lifecycle','home'])
    args=parser.parse_args()
    for port in (8027,4177):
        with socket.socket() as connection:
            connection.settimeout(.3)
            if connection.connect_ex(('127.0.0.1',port))==0:raise SystemExit(f'Port {port} in use; refusing another service')
    env={**os.environ,'DATABASE_URL':'postgresql+psycopg://postgres@127.0.0.1:55432/ma_soi_uxr','APP_ENV':'local',
      'APP_ORIGINS':'http://127.0.0.1:4177','API_PROXY_TARGET':'http://127.0.0.1:8027'}
    if 'resources' in args.suite:env.update(DB_POOL_SIZE='4',DB_POOL_MAX_OVERFLOW='0',METRICS_TOKEN='rla-local-probe-only')
    env.pop('REDIS_URL',None)
    if args.mode=='redis':env['REDIS_URL']='redis://127.0.0.1:56379/0'
    logs=Path(tempfile.mkdtemp(prefix='ma-soi-uxr-services-'));processes=[];files=[]
    def launch(name,command):
        log=(logs/(name+'.log')).open('w');files.append(log)
        process=subprocess.Popen(command,cwd=ROOT,env=env,stdout=log,stderr=log,start_new_session=True)
        processes.append((name,process));return process
    result=1
    try:
        api_process=launch('api',[PYTHON,'-m','uvicorn','app.main:app','--app-dir','backend','--host','127.0.0.1','--port','8027','--no-access-log','--timeout-graceful-shutdown','5'])
        env['UXR_API_PID']=str(api_process.pid)
        launch('vite',['npm','run','dev','--prefix','frontend','--','--host','127.0.0.1','--port','4177','--strictPort'])
        if args.mode=='redis':launch('worker',[PYTHON,'-m','app.outbox_worker'])
        with httpx.Client(trust_env=False,timeout=1) as client:
            until=time.monotonic()+25
            while True:
                dead=[name for name,process in processes if process.poll() is not None]
                if dead:raise RuntimeError(f'Service exited: {dead}; logs {logs}')
                try:
                    if client.get('http://127.0.0.1:8027/api/health/live').status_code==200 and client.get('http://127.0.0.1:4177').status_code==200:break
                except httpx.HTTPError:pass
                if time.monotonic()>until:raise RuntimeError(f'Services not ready; logs {logs}')
                time.sleep(.1)
        print('Owned UXR services ready: '+args.mode,flush=True)
        for suite in args.suite:
            command=[PYTHON,'scripts/'+SCRIPTS[suite]]+['--mode',args.mode]
            test=subprocess.Popen(command,cwd=ROOT,env=env,start_new_session=True)
            processes.append(('test-'+suite,test))
            result=test.wait()
            processes.remove(('test-'+suite,test))
            if result:break
            if any(process.poll() is not None for _,process in processes):raise RuntimeError('Service stopped between suites')
    finally:
        for _,process in reversed(processes):
            if process.poll() is None:
                try:os.killpg(process.pid,signal.SIGTERM)
                except ProcessLookupError:pass
        for name,process in processes:
            try:process.wait(timeout=12)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid,signal.SIGKILL);process.wait(timeout=3)
                print('Stopped unresponsive owned test process: '+name,flush=True)
        for file in files:file.close()
        print('Owned UXR services stopped; logs '+str(logs),flush=True)
    raise SystemExit(result)


if __name__=='__main__':main()
