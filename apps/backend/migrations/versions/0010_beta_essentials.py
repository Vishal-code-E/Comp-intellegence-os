"""in-app notifications; users can be deleted (anonymized)

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-22 15:00:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'notifications',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('kind', sa.String(length=60), nullable=False),
        sa.Column('title', sa.String(length=300), nullable=False),
        sa.Column('body', sa.Text(), nullable=True),
        sa.Column('link', sa.Text(), nullable=True),
        sa.Column('dedup_key', sa.String(length=200), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], name=op.f('fk_notifications_org_id_organizations'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_notifications_user_id_users'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_notifications')),
        sa.UniqueConstraint('user_id', 'dedup_key', name='uq_notifications_user_dedup'),
    )
    op.create_index(op.f('ix_notifications_org_id'), 'notifications', ['org_id'])
    op.create_index(op.f('ix_notifications_user_id'), 'notifications', ['user_id'])
    op.create_index('ix_notifications_user_org_created', 'notifications', ['user_id', 'org_id', 'created_at'])
    op.drop_constraint(op.f('ck_users_status_valid'), 'users', type_='check')
    op.create_check_constraint(op.f('ck_users_status_valid'), 'users', "status IN ('active', 'disabled', 'deleted')")


def downgrade() -> None:
    op.drop_constraint(op.f('ck_users_status_valid'), 'users', type_='check')
    op.execute("UPDATE users SET status = 'disabled' WHERE status = 'deleted'")
    op.create_check_constraint(op.f('ck_users_status_valid'), 'users', "status IN ('active', 'disabled')")
    op.drop_index('ix_notifications_user_org_created', table_name='notifications')
    op.drop_table('notifications')
