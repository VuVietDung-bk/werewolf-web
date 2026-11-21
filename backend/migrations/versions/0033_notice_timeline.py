"""Text announcements and optimistic pending edits, preserving legacy events.

Revision ID: 0033_notice_timeline
Revises: 0032_message_reactions
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = '0033_notice_timeline'
down_revision = '0032_message_reactions'
branch_labels = None
depends_on = None


def legacy_text(kind, payload, edited_text=None, *, edited=False):
    # Frozen migration formatter. Do not import application code here.
    if kind in {'player.death_announced', 'player.revival_announced'}:
        result = f"{payload['display_name']} {'đã chết' if kind == 'player.death_announced' else 'đã hồi sinh'}."
        if payload.get('revealed_role_name'):
            result += f" Role: {payload['revealed_role_name']}."
        cause = edited_text if edited else payload.get('public_cause')
        return result + (f"\n{cause}" if cause else '')
    text = edited_text if edited else payload.get('text', '')
    for key, label in (('related_player', 'Liên quan'), ('source_player', 'Người thực hiện')):
        if payload.get(key):
            text += f"\n{label}: {payload[key]['display_name']}"
    return text


def upgrade():
    op.add_column('scheduled_announcements', sa.Column('version', sa.Integer(), nullable=False, server_default='1'))
    table = op.create_table('notice_messages',
        sa.Column('id', pg.UUID(as_uuid=True), primary_key=True),
        sa.Column('event_id', pg.UUID(as_uuid=True), sa.ForeignKey('game_events.id', ondelete='CASCADE'), nullable=False, unique=True),
        sa.Column('room_id', pg.UUID(as_uuid=True), sa.ForeignKey('rooms.id', ondelete='CASCADE'), nullable=False),
        sa.Column('sequence', sa.BigInteger(), nullable=False),
        sa.Column('updated_sequence', sa.BigInteger(), nullable=False),
        sa.Column('sender_user_id', pg.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('text', sa.Text(), nullable=False), sa.Column('current_text', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_notice_messages_room_sequence', 'notice_messages', ['room_id', 'sequence'], unique=True)
    op.create_index('ix_notice_messages_room_updated', 'notice_messages', ['room_id', 'updated_sequence'])
    db = op.get_bind()
    # Stream rather than retaining every room's history in migration memory.
    result = db.execute(sa.text("""
        SELECT e.id,e.room_id,e.sequence,coalesce(e.actor_user_id,room.owner_user_id) AS actor_user_id,e.kind,e.payload,e.created_at,
               r.current_text,r.edited_at,coalesce(u.sequence,e.sequence) AS updated_sequence,
               edits.payload->>'full_notice' AS full_notice
        FROM game_events e JOIN rooms room ON room.id=e.room_id
        LEFT JOIN content_revisions r ON r.source_event_id=e.id
        LEFT JOIN (SELECT room_id,payload->>'source_event_id' AS source,max(sequence) AS sequence
          FROM game_events WHERE kind IN ('content.notice_edited','content.notice_deleted','chat.reaction_changed')
          GROUP BY room_id,payload->>'source_event_id') u ON u.room_id=e.room_id AND u.source=e.id::text
        LEFT JOIN (SELECT DISTINCT ON (room_id,payload->>'source_event_id') room_id,payload
          FROM game_events WHERE kind='content.notice_edited'
          ORDER BY room_id,payload->>'source_event_id',sequence DESC) edits
          ON edits.room_id=e.room_id AND edits.payload->>'source_event_id'=e.id::text
        WHERE e.visibility='room' AND e.kind IN
          ('player.death_announced','player.revival_announced','event.public_correction','event.custom_announcement','vote.result_announced')
    """), execution_options={'stream_results': True}).mappings()
    while rows := result.fetchmany(500):
        db.execute(table.insert(), [dict(id=row['id'],event_id=row['id'],room_id=row['room_id'],
            sequence=row['sequence'],updated_sequence=row['updated_sequence'],sender_user_id=row['actor_user_id'],
            text=legacy_text(row['kind'],row['payload']),
            current_text=row['current_text'] if row['full_notice']=='true' and row['edited_at'] is not None
              else legacy_text(row['kind'],row['payload'],row['current_text'],edited=row['edited_at'] is not None),
            created_at=row['created_at']) for row in rows])
    # Existing history is initially read; only future delivered creations create a badge.
    db.execute(sa.text("""INSERT INTO channel_reads(room_id,user_id,channel_id,position)
        SELECT n.room_id,d.user_id,c.id,max(d.position) FROM notice_messages n
        JOIN room_deliveries d ON d.room_id=n.room_id AND d.source_event_id=n.event_id
        JOIN room_channels c ON c.room_id=n.room_id AND c.kind='announcement'
        GROUP BY n.room_id,d.user_id,c.id ON CONFLICT DO NOTHING"""))


def downgrade():
    # Current content remains in content_revisions and the immutable event journal.
    op.execute("DELETE FROM channel_reads WHERE channel_id IN (SELECT id FROM room_channels WHERE kind='announcement')")
    op.drop_table('notice_messages')
    op.drop_column('scheduled_announcements', 'version')
