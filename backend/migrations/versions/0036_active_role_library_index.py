"""Bound metadata listing despite durable deletion tombstones."""

from alembic import op
import sqlalchemy as sa

revision = '0036_active_library_index'
down_revision = '0035_role_library'
branch_labels = None
depends_on = None


def upgrade():
    op.create_index(
        'ix_user_role_sets_active_owner_updated',
        'user_role_sets',
        ['owner_user_id', 'updated_at', 'id'],
        postgresql_where=sa.text('deleted_at IS NULL'),
    )


def downgrade():
    op.drop_index('ix_user_role_sets_active_owner_updated', table_name='user_role_sets')
