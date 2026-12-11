"""Personal role libraries, receipts, bounded import staging and catalog versions."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = '0035_role_library'
down_revision = '0034_vote_visibility'
branch_labels = None
depends_on = None


def stamp(name):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def owner():
    return sa.Column(
        'owner_user_id',
        pg.UUID(as_uuid=True),
        sa.ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False,
    )


def upgrade():
    op.add_column(
        'role_sets', sa.Column('catalog_version', sa.Integer(), nullable=False, server_default='0')
    )
    op.add_column(
        'role_sets',
        sa.Column(
            'distribution_preferences',
            pg.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.create_table(
        'user_role_sets',
        sa.Column('id', pg.UUID(as_uuid=True), primary_key=True),
        owner(),
        sa.Column('name', sa.String(40), nullable=False),
        sa.Column('description', sa.String(1000), nullable=False, server_default=''),
        sa.Column('revision', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('role_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('total_quantity', sa.Integer(), nullable=False, server_default='0'),
        stamp('created_at'),
        stamp('updated_at'),
        sa.Column('deleted_at', sa.DateTime(timezone=True)),
        sa.CheckConstraint('revision >= 1', name='ck_user_role_sets_revision'),
    )
    op.create_index(
        'ix_user_role_sets_owner_updated', 'user_role_sets', ['owner_user_id', 'updated_at', 'id']
    )
    op.create_table(
        'user_role_set_revisions',
        sa.Column(
            'set_id',
            pg.UUID(as_uuid=True),
            sa.ForeignKey('user_role_sets.id', ondelete='CASCADE'),
            primary_key=True,
        ),
        sa.Column('revision', sa.Integer(), primary_key=True),
        sa.Column('document', pg.JSONB(), nullable=False),
        sa.Column('fingerprint', sa.String(64), nullable=False),
        stamp('created_at'),
    )
    op.create_table(
        'user_role_icons',
        sa.Column('id', pg.UUID(as_uuid=True), primary_key=True),
        owner(),
        sa.Column('checksum', sa.String(64), nullable=False),
        sa.Column('image_bytes', sa.LargeBinary(), nullable=False),
        sa.Column('width', sa.SmallInteger(), nullable=False),
        sa.Column('height', sa.SmallInteger(), nullable=False),
        stamp('created_at'),
        sa.UniqueConstraint('owner_user_id', 'checksum', name='uq_user_role_icons_owner_checksum'),
    )
    op.create_table(
        'user_role_imports',
        sa.Column('id', pg.UUID(as_uuid=True), primary_key=True),
        owner(),
        sa.Column('content_type', sa.String(64), nullable=False),
        sa.Column('upload_bytes', sa.LargeBinary(), nullable=False),
        stamp('created_at'),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('owner_user_id', name='uq_user_role_import_owner'),
    )
    op.create_index('ix_user_role_import_expiry', 'user_role_imports', ['expires_at'])
    op.create_table(
        'user_role_receipts',
        sa.Column(
            'owner_user_id',
            pg.UUID(as_uuid=True),
            sa.ForeignKey('users.id', ondelete='CASCADE'),
            primary_key=True,
        ),
        sa.Column('request_id', pg.UUID(as_uuid=True), primary_key=True),
        sa.Column('operation', sa.String(48), nullable=False),
        sa.Column('payload_hash', sa.String(64), nullable=False),
        sa.Column('result', pg.JSONB(), nullable=False),
        stamp('created_at'),
    )
    op.create_index('ix_user_role_receipts_created', 'user_role_receipts', ['created_at'])


def downgrade():
    if op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS(SELECT 1 FROM user_role_sets) OR EXISTS(SELECT 1 FROM user_role_icons) OR EXISTS(SELECT 1 FROM role_sets WHERE distribution_preferences <> '{}'::jsonb) OR EXISTS(SELECT 1 FROM role_definitions WHERE icon_key NOT IN ('auto','generic','village','wolf','neutral','seer','hunter','potion','upload'))"
        )
    ):
        raise RuntimeError(
            'Role library data exists (or room catalog preferences/icons). Keep schema and roll back UI; export/backup before destructive downgrade.'
        )
    for table in (
        'user_role_receipts',
        'user_role_imports',
        'user_role_icons',
        'user_role_set_revisions',
        'user_role_sets',
    ):
        op.drop_table(table)
    op.drop_column('role_sets', 'distribution_preferences')
    op.drop_column('role_sets', 'catalog_version')
