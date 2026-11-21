"""Vote visibility upgrade/backfill/immutability and guarded rollback in a disposable DB."""
import json
import os
from pathlib import Path
import subprocess
from urllib.parse import urlsplit,urlunsplit
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

ROOT=Path(__file__).resolve().parents[1]


def main():
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if parsed.hostname not in ('127.0.0.1','localhost') or parsed.port!=55432 or parsed.path!='/ma_soi_ux2':
        raise SystemExit('Use disposable ma_soi_ux2 at localhost:55432 only')
    name='ma_soi_vote_migration_'+uuid4().hex[:10]
    admin_url=urlunsplit(parsed._replace(scheme='postgresql',path='/postgres'))
    url=urlunsplit(parsed._replace(scheme='postgresql',path='/'+name))
    env={**os.environ,'DATABASE_URL':url.replace('postgresql://','postgresql+psycopg://',1)}
    checks=[]
    with psycopg.connect(admin_url,autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(name)))
        try:
            def migrate(target,direction='upgrade',ok=True):
                result=subprocess.run([str(ROOT/'.venv/bin/alembic'),'-c','backend/alembic.ini',direction,target],cwd=ROOT,env=env,capture_output=True,text=True)
                assert (result.returncode==0)==ok,result.stderr
                return result
            migrate('0033_notice_timeline')
            host,player,observer,room,channel,vote,ballot=[uuid4() for _ in range(7)]
            source=[]
            with psycopg.connect(url) as db:
                for uid in (host,player,observer):db.execute('INSERT INTO users(id,display_name) VALUES(%s,%s)',(uid,'Vote migration'))
                db.execute("INSERT INTO rooms(id,owner_user_id,code,name,seat_limit,status,version) VALUES(%s,%s,%s,'Legacy vote',2,'playing',4)",(room,host,uuid4().hex[:12]))
                db.execute("INSERT INTO room_channels(id,room_id,kind,channel_key) VALUES(%s,%s,'vote','')",(channel,room))
                db.execute("INSERT INTO vote_rounds(id,room_id,day_number,status) VALUES(%s,%s,0,'closed')",(vote,room))
                for index,(kind,visibility,payload) in enumerate([
                    ('vote.opened','room',{'vote_round_id':str(vote),'day_number':0}),
                    ('vote.ballot_submitted','host',{'request':{'vote_round_id':str(vote),'choice':'target','target_user_id':str(observer)},'private_marker':'NOT_PUBLIC'}),
                    ('vote.decided','host',{'request':{'vote_round_id':str(vote),'reason':'REASON_PRIVATE'}}),
                    ('vote.closed','room',{'vote_round_id':str(vote),'day_number':0}),
                ],1):
                    eid=uuid4();source.append(eid)
                    db.execute('INSERT INTO game_events(id,room_id,sequence,actor_user_id,kind,visibility,payload) VALUES(%s,%s,%s,%s,%s,%s,%s)',(eid,room,index,host,kind,visibility,Jsonb(payload)))
                db.execute("INSERT INTO vote_ballots(id,vote_round_id,voter_user_id,choice,target_user_id,updated_at) VALUES(%s,%s,%s,'target',%s,now())",(ballot,vote,player,observer))
                db.execute('INSERT INTO room_delivery_streams(room_id,user_id,position) VALUES(%s,%s,2)',(room,observer))
                for position,eid in enumerate((source[0],source[3]),1):
                    db.execute('INSERT INTO room_deliveries(id,room_id,user_id,position,source_event_id,scopes,channel_ids) VALUES(%s,%s,%s,%s,%s,%s,%s)',(uuid4(),room,observer,position,eid,Jsonb(['vote']),Jsonb([str(channel)])))
            migrate('head')
            with psycopg.connect(url) as db:
                assert db.execute('SELECT visibility FROM vote_rounds WHERE id=%s',(vote,)).fetchone()[0]=='secret'
                assert db.execute('SELECT id,choice,target_user_id FROM vote_ballots WHERE vote_round_id=%s',(vote,)).fetchone()==(ballot,'target',observer)
                rows=db.execute('SELECT event_id,text FROM vote_activity WHERE room_id=%s ORDER BY sequence',(room,)).fetchall()
                assert rows==[(source[0],'Mở vòng vote bí mật · Ngày 0.'),(source[3],'Vòng vote đã đóng.')]
                assert db.execute('SELECT position FROM channel_reads WHERE room_id=%s',(room,)).fetchone()[0]==2
                assert db.execute('SELECT count(*) FROM room_deliveries').fetchone()[0]==2
                assert db.execute('SELECT count(*) FROM outbox').fetchone()[0]==0
                try:
                    with db.transaction():db.execute("UPDATE vote_rounds SET visibility='public' WHERE id=%s",(vote,))
                except psycopg.errors.CheckViolation:pass
                else:raise AssertionError('Existing mode changed')
                public_room,public_vote=[uuid4() for _ in range(2)]
                db.execute("INSERT INTO rooms(id,owner_user_id,code,name,seat_limit,status,version) VALUES(%s,%s,%s,'Public vote',2,'playing',3)",(public_room,host,uuid4().hex[:12]))
                db.execute("INSERT INTO vote_rounds(id,room_id,day_number,status,visibility) VALUES(%s,%s,0,'closed','public')",(public_vote,public_room))
                private,public,duplicate=[uuid4() for _ in range(3)]
                for index,eid in enumerate((private,public,duplicate),1):
                    db.execute("INSERT INTO game_events(id,room_id,sequence,actor_user_id,kind,visibility,payload) VALUES(%s,%s,%s,%s,%s,%s,%s)",(eid,public_room,index,player,'vote.ballot_submitted' if index==1 else 'vote.ballot_published','host' if index==1 else 'room',Jsonb({'vote_round_id':str(public_vote)})))
                db.execute("INSERT INTO vote_activity(id,event_id,ballot_event_id,room_id,vote_round_id,sender_user_id,sequence,updated_sequence,text,created_at) VALUES(%s,%s,%s,%s,%s,%s,2,2,'bỏ qua',now())",(public,public,private,public_room,public_vote,player))
                try:
                    with db.transaction():db.execute("INSERT INTO vote_activity(id,event_id,ballot_event_id,room_id,vote_round_id,sender_user_id,sequence,updated_sequence,text,created_at) VALUES(%s,%s,%s,%s,%s,%s,3,3,'duplicate',now())",(duplicate,duplicate,private,public_room,public_vote,player))
                except psycopg.errors.UniqueViolation:pass
                else:raise AssertionError('One private source projected twice')
                try:
                    with db.transaction():db.execute("UPDATE vote_rounds SET visibility='secret' WHERE id=%s",(public_vote,))
                except psycopg.errors.CheckViolation:pass
                else:raise AssertionError('Public round became secret')
            checks.extend(['all legacy rounds default secret including existing ballots and decisions',
                'existing ballot IDs/choices/targets remain unchanged',
                'backfill contains only already-public lifecycle events, never legacy secret ballots/reasons',
                'read baseline uses recipient delivery position, not global event sequence',
                'no added delivery or outbox writes during migration',
                'database rejects changing either secret or public mode after creation',
                'one public projection per private source ballot enforced by unique constraint'])
            refused=migrate('0033_notice_timeline','downgrade',ok=False)
            assert 'Cannot downgrade after public rounds exist' in refused.stderr
            with psycopg.connect(url) as db:
                assert db.execute('SELECT version_num FROM alembic_version').fetchone()[0]=='0034_vote_visibility'
                assert db.execute('SELECT visibility FROM vote_rounds WHERE id=%s',(public_vote,)).fetchone()[0]=='public'
                db.execute('DELETE FROM rooms WHERE id=%s',(public_room,))
                assert db.execute('SELECT count(*) FROM vote_activity WHERE room_id=%s',(public_room,)).fetchone()[0]==0
            checks.extend(['downgrade with a public round is refused atomically without hiding published ballots',
                'room retention cascades public projection and source records'])
            migrate('0033_notice_timeline','downgrade')
            with psycopg.connect(url) as db:
                assert db.execute('SELECT id FROM game_events WHERE room_id=%s ORDER BY sequence',(room,)).fetchall()==[(eid,) for eid in source]
                assert db.execute('SELECT id,choice,target_user_id FROM vote_ballots WHERE id=%s',(ballot,)).fetchone()==(ballot,'target',observer)
            migrate('head')
            with psycopg.connect(url) as db:
                assert db.execute('SELECT event_id,text FROM vote_activity WHERE room_id=%s ORDER BY sequence',(room,)).fetchall()==rows
                db.execute('DELETE FROM rooms WHERE id=%s',(room,))
                assert db.execute('SELECT count(*) FROM vote_activity').fetchone()[0]==0
                assert db.execute('SELECT count(*) FROM channel_reads').fetchone()[0]==0
            checks.extend(['safe downgrade before public usage keeps original ballot/journal records',
                're-upgrade reconstructs the same legacy lifecycle and retention clears read state'])
            result={'migration':'0034_vote_visibility','result':'pass','checks':checks,'database':'isolated temporary PostgreSQL14 database, deleted afterwards'}
            (ROOT/'docs/ux-4/vote-migration-results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
            print(f'Vote migration: {len(checks)} checks passed',flush=True)
        finally:admin.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))


if __name__=='__main__':main()
