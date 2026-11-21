"""Check 0033 against legacy/edited/deleted public records in an isolated temporary DB."""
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
    name='ma_soi_notice_migration_'+uuid4().hex[:10]
    admin_url=urlunsplit(parsed._replace(scheme='postgresql',path='/postgres'))
    url=urlunsplit(parsed._replace(scheme='postgresql',path='/'+name))
    env={**os.environ,'DATABASE_URL':url.replace('postgresql://','postgresql+psycopg://',1)}
    checks=[]
    with psycopg.connect(admin_url,autocommit=True) as admin:
        admin.execute(sql.SQL('CREATE DATABASE {} TEMPLATE template0 ENCODING \'UTF8\'').format(sql.Identifier(name)))
        try:
            def migrate(target,direction='upgrade'):
                subprocess.run([str(ROOT/'.venv/bin/alembic'),'-c','backend/alembic.ini',direction,target],cwd=ROOT,env=env,check=True,capture_output=True)
            migrate('0032_message_reactions')
            host,player,room,channel,schedule=[uuid4() for _ in range(5)]
            sources=[]
            with psycopg.connect(url) as db:
                for uid in (host,player):db.execute('INSERT INTO users(id,display_name) VALUES(%s,%s)',(uid,'Mẫu migration'))
                db.execute("INSERT INTO rooms(id,owner_user_id,code,name,seat_limit,status,version) VALUES(%s,%s,%s,'Migration notices',2,'playing',20)",(room,host,uuid4().hex[:12]))
                db.execute("INSERT INTO room_channels(id,room_id,kind,channel_key) VALUES(%s,%s,'announcement','')",(channel,room))
                db.execute('INSERT INTO room_delivery_streams(room_id,user_id,position) VALUES(%s,%s,20)',(room,player))
                def event(sequence,kind,payload,visibility='room',uid=None):
                    eid=uid or uuid4()
                    db.execute('INSERT INTO game_events(id,room_id,sequence,actor_user_id,kind,visibility,payload) VALUES(%s,%s,%s,%s,%s,%s,%s)',(eid,room,sequence,host,kind,visibility,Jsonb(payload)))
                    return eid
                records=[('event.custom_announcement',{'text':'Cũ 🌙','kind':'role','related_player':{'display_name':'An'},'source_player':{'display_name':'Bình'}}),
                    ('player.death_announced',{'display_name':'An','revealed_role_name':'Tiên Tri','public_cause':'Nguyên nhân ban đầu'}),
                    ('player.revival_announced',{'display_name':'Bình','revealed_role_name':None,'public_cause':None}),
                    ('event.public_correction',{'text':'Đính chính cũ'}),('vote.result_announced',{'text':'Kết quả vote cũ'})]
                for i,(kind,payload) in enumerate(records,1):
                    eid=event(i,kind,payload);sources.append(eid)
                    db.execute('INSERT INTO room_deliveries(id,room_id,user_id,position,source_event_id,scopes,channel_ids) VALUES(%s,%s,%s,%s,%s,%s,%s)',
                        (uuid4(),room,player,i,eid,Jsonb(['announcements']),Jsonb([str(channel)])))
                event(6,'content.notice_edited',{'source_event_id':str(sources[1]),'text':'Nguyên nhân đã sửa'})
                event(7,'content.notice_deleted',{'source_event_id':str(sources[2]),'text':None})
                db.execute('INSERT INTO content_revisions(source_event_id,room_id,current_text,edited_at) VALUES(%s,%s,%s,now())',(sources[1],room,'Nguyên nhân đã sửa'))
                db.execute('INSERT INTO content_revisions(source_event_id,room_id,deleted_at) VALUES(%s,%s,now())',(sources[2],room))
                event(8,'player.public_status_changed',{'display_name':'Chỉ trạng thái'})
                event(9,'event.announcement_scheduled',{'request':{'text':'Kín'}},'host',schedule)
                db.execute("INSERT INTO scheduled_announcements(id,room_id,kind,payload) VALUES(%s,%s,'custom',%s)",(schedule,room,Jsonb({'text':'Kín'})))
                # Simulate a later full-text edit so downgrade/re-upgrade also preserves it.
                event(10,'content.notice_edited',{'source_event_id':str(sources[0]),'text':'Nội dung mới hoàn toàn','full_notice':True})
                db.execute('INSERT INTO content_revisions(source_event_id,room_id,current_text,edited_at) VALUES(%s,%s,%s,now())',(sources[0],room,'Nội dung mới hoàn toàn'))
            migrate('head')
            with psycopg.connect(url) as db:
                rows=db.execute('SELECT id,text,current_text,sequence,updated_sequence FROM notice_messages WHERE room_id=%s ORDER BY sequence',(room,)).fetchall()
                assert [row[0] for row in rows]==sources
                assert rows[0][1]=='Cũ 🌙\nLiên quan: An\nNgười thực hiện: Bình'
                assert rows[0][2]=='Nội dung mới hoàn toàn' and rows[0][4]==10
                assert rows[1][1]=='An đã chết. Role: Tiên Tri.\nNguyên nhân ban đầu'
                assert rows[1][2]=='An đã chết. Role: Tiên Tri.\nNguyên nhân đã sửa' and rows[1][4]==6
                assert rows[2][4]==7
                assert db.execute('SELECT position FROM channel_reads WHERE room_id=%s',(room,)).fetchone()[0]==5
                assert db.execute('SELECT version,payload FROM scheduled_announcements WHERE id=%s',(schedule,)).fetchone()==(1,{'text':'Kín'})
                assert db.execute('SELECT count(*) FROM outbox').fetchone()[0]==0
                snapshot=rows
            checks.extend(['legacy IDs and creation order preserved across five public source kinds',
                'already-public person/role/cause text retained, private schedules and status-only events omitted',
                'legacy cause edit and full-text edit reconstructed correctly',
                'deleted source retained for postgame with its latest update boundary',
                'existing recipient history starts read without new deliveries or outbox writes',
                'pending schedule preserved with version 1'])
            migrate('0032_message_reactions','downgrade')
            with psycopg.connect(url) as db:
                assert db.execute('SELECT count(*) FROM game_events WHERE room_id=%s',(room,)).fetchone()[0]==10
                assert db.execute('SELECT count(*) FROM content_revisions WHERE room_id=%s',(room,)).fetchone()[0]==3
                assert db.execute('SELECT payload FROM scheduled_announcements WHERE id=%s',(schedule,)).fetchone()[0]=={'text':'Kín'}
            migrate('head')
            with psycopg.connect(url) as db:
                assert db.execute('SELECT id,text,current_text,sequence,updated_sequence FROM notice_messages WHERE room_id=%s ORDER BY sequence',(room,)).fetchall()==snapshot
                db.execute('DELETE FROM rooms WHERE id=%s',(room,))
                assert db.execute('SELECT count(*) FROM notice_messages').fetchone()[0]==0
                assert db.execute('SELECT count(*) FROM channel_reads').fetchone()[0]==0
            checks.extend(['downgrade preserves immutable source/revision/schedule records',
                're-upgrade reconstructs the identical projection, room deletion cascades notices and read state'])
            result={'migration':'0033_notice_timeline','result':'pass','checks':checks,'database':'isolated temporary PostgreSQL14 database, deleted afterwards'}
            (ROOT/'docs/ux-4/notice-migration-results.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
            print(f'Notice migration: {len(checks)} checks passed',flush=True)
        finally:
            admin.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))


if __name__=='__main__':main()
