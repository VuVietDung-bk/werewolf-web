"""CPU comparison of fresh live-scope reads in an owned SQL.4 database."""
import argparse,ast,asyncio,hashlib,json,os,re,subprocess,sys,time
from urllib.parse import urlsplit,urlunsplit
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4,UUID
import psycopg
from psycopg import sql
root=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--report',type=Path,required=True)
parser.add_argument('--baseline-ref',required=True)
args=parser.parse_args();out=args.report
if out.exists():parser.error('Choose a new report; never overwrite evidence')
if not re.fullmatch('[0-9a-f]{40}',args.baseline_ref):parser.error('Use an explicit local baseline commit SHA')
parsed=urlsplit(os.environ.get('DATABASE_URL',''))
if parsed.scheme!='postgresql+psycopg' or parsed.hostname not in ('localhost','127.0.0.1') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2' or parsed.query or parsed.fragment:parser.error('Use only disposable ma_soi_ux2 on localhost:55432')
name='ma_soi_sql4_cpu_'+uuid4().hex[:12]
env={**os.environ,'DATABASE_URL':urlunsplit(parsed._replace(path='/'+name)),'APP_ENV':'local','PYTHONPATH':str(root/'backend')}
os.environ.update(env);sys.path[:0]=[str(root/'backend'),str(root/'backend/tests'),str(root/'scripts')]
baseline_file=subprocess.check_output(['git','show',args.baseline_ref+':backend/app/live_v2.py'],cwd=root)
async def run():
 from app import live_v2
 from app.auth import lookup_session,COOKIE_NAME
 from app.db.session import session_factory
 from test_chat_timeline import match
 original=baseline_file.decode()
 node=next(n for n in ast.parse(original).body if isinstance(n,ast.AsyncFunctionDef) and n.name=='current_scope')
 space=dict(vars(live_v2));exec(compile(ast.Module(body=[node],type_ignores=[]),'<baseline-live-scope>','exec'),space)
 old=space['current_scope'];new=live_v2.current_scope;measure={k:{'iterations':0,'cpu_seconds':0.,'elapsed_seconds':0.} for k in ('SQL3','SQL4')}
 try:
  async with match() as (clients,ids,base,rid):
   async with session_factory()() as db:
    _,session=await lookup_session(db,clients[1].cookies.get(COOKIE_NAME));connection=SimpleNamespace(user_id=UUID(ids[1]),session_id=session.id)
    expected=await old(db,rid,connection);assert expected==await new(db,rid,connection)
    for fn in (old,new):
     for _ in range(20):assert await fn(db,rid,connection)==expected
    for batch in range(20):
     for key,fn in ([('SQL3',old),('SQL4',new)] if batch%2==0 else [('SQL4',new),('SQL3',old)]):
      cpu=time.process_time();wall=time.perf_counter()
      for _ in range(25):assert await fn(db,rid,connection)==expected
      measure[key]['cpu_seconds']+=time.process_time()-cpu;measure[key]['elapsed_seconds']+=time.perf_counter()-wall;measure[key]['iterations']+=25
  for value in measure.values():
   value['cpu_ms_per_call']=round(value['cpu_seconds']*1000/value['iterations'],6);value['cpu_seconds']=round(value['cpu_seconds'],6);value['elapsed_seconds']=round(value['elapsed_seconds'],6)
  return measure
 finally:await session_factory().kw['bind'].dispose()
with psycopg.connect(urlunsplit(parsed._replace(scheme='postgresql',path='/postgres')),autocommit=True) as db:
 db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
 try:
  subprocess.run([str(root/'.venv/bin/alembic'),'-c','backend/alembic.ini','upgrade','head'],cwd=root,env=env,check=True,capture_output=True)
  result=asyncio.run(run())
 finally:db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
from run_checkpoint_g_load import file_fingerprint
report={'result':'pass','measurements':result,'baseline_ref':args.baseline_ref,'baseline_file_sha256':hashlib.sha256(baseline_file).hexdigest(),'probe_source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'backend_source_sha256':file_fingerprint((root/'backend/app').rglob('*.py')),'owned_database_dropped':True,'limits':['Single player/room, warm cache, actual PostgreSQL read; 20 warmup and alternating batches of25 (500 calls/helper).','Process CPU includes Python/driver, excludes PostgreSQL CPU in another process; not an HTTP or full-app latency benchmark.','SQL3 function extracted from original unchanged live_v2 source; outputs including actor epoch/head exactly equal on this fixture.']}
out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
