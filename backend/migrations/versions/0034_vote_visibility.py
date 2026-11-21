"""Immutable per-round visibility and public vote activity.

Revision ID: 0034_vote_visibility
Revises: 0033_notice_timeline
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = '0034_vote_visibility'
down_revision = '0033_notice_timeline'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('vote_rounds',sa.Column('visibility',sa.String(8),nullable=False,server_default='secret'))
    op.create_check_constraint('ck_vote_rounds_visibility','vote_rounds',"visibility IN ('secret','public')")
    op.create_index('ix_vote_rounds_room_opened','vote_rounds',['room_id','opened_at','id'])
    op.execute("""CREATE FUNCTION prevent_vote_visibility_change() RETURNS trigger LANGUAGE plpgsql AS $$
      BEGIN IF NEW.visibility IS DISTINCT FROM OLD.visibility THEN
        RAISE EXCEPTION 'Vote visibility is immutable' USING ERRCODE='23514';
      END IF; RETURN NEW; END $$""")
    op.execute("""CREATE TRIGGER vote_visibility_immutable BEFORE UPDATE OF visibility ON vote_rounds
      FOR EACH ROW EXECUTE FUNCTION prevent_vote_visibility_change()""")
    op.create_table('vote_activity',
        sa.Column('id',pg.UUID(as_uuid=True),primary_key=True),
        sa.Column('event_id',pg.UUID(as_uuid=True),sa.ForeignKey('game_events.id',ondelete='CASCADE'),nullable=False,unique=True),
        sa.Column('ballot_event_id',pg.UUID(as_uuid=True),sa.ForeignKey('game_events.id',ondelete='CASCADE'),unique=True),
        sa.Column('room_id',pg.UUID(as_uuid=True),sa.ForeignKey('rooms.id',ondelete='CASCADE'),nullable=False),
        sa.Column('vote_round_id',pg.UUID(as_uuid=True),sa.ForeignKey('vote_rounds.id',ondelete='CASCADE'),nullable=False),
        sa.Column('sender_user_id',pg.UUID(as_uuid=True),sa.ForeignKey('users.id',ondelete='RESTRICT')),
        sa.Column('sequence',sa.BigInteger(),nullable=False),sa.Column('updated_sequence',sa.BigInteger(),nullable=False),
        sa.Column('text',sa.Text(),nullable=False),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
    op.create_index('ix_vote_activity_room_sequence','vote_activity',['room_id','sequence'],unique=True)
    op.create_index('ix_vote_activity_round_sequence','vote_activity',['room_id','vote_round_id','sequence'])
    # All legacy rounds default secret. Only public lifecycle events are backfilled;
    # no private ballot, decision or tally is inferred into the channel.
    op.execute("""INSERT INTO vote_activity(id,event_id,room_id,vote_round_id,sender_user_id,sequence,updated_sequence,text,created_at)
      SELECT e.id,e.id,e.room_id,v.id,e.actor_user_id,e.sequence,e.sequence,
        CASE WHEN e.kind='vote.opened' THEN 'Mở vòng vote bí mật · Ngày '||v.day_number||'.'
          WHEN e.payload->>'automatic'='true' THEN 'Hết giờ, vòng vote tự đóng.' ELSE 'Vòng vote đã đóng.' END,e.created_at
      FROM game_events e JOIN vote_rounds v ON v.id::text=e.payload->>'vote_round_id' AND v.room_id=e.room_id
      WHERE e.visibility='room' AND e.kind IN ('vote.opened','vote.closed')""")
    op.execute("""INSERT INTO channel_reads(room_id,user_id,channel_id,position)
      SELECT a.room_id,d.user_id,c.id,max(d.position) FROM vote_activity a
      JOIN room_deliveries d ON d.room_id=a.room_id AND d.source_event_id=a.event_id
      JOIN room_channels c ON c.room_id=a.room_id AND c.kind='vote'
      GROUP BY a.room_id,d.user_id,c.id ON CONFLICT DO NOTHING""")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT 1 FROM vote_rounds WHERE visibility='public')")):
        raise RuntimeError('Cannot downgrade after public rounds exist. Keep this schema and stop writes; published ballots cannot become secret.')
    op.execute("DELETE FROM channel_reads WHERE channel_id IN (SELECT id FROM room_channels WHERE kind='vote')")
    op.drop_table('vote_activity')
    op.execute('DROP TRIGGER vote_visibility_immutable ON vote_rounds')
    op.execute('DROP FUNCTION prevent_vote_visibility_change()')
    op.drop_index('ix_vote_rounds_room_opened',table_name='vote_rounds')
    op.drop_constraint('ck_vote_rounds_visibility','vote_rounds',type_='check')
    op.drop_column('vote_rounds','visibility')
