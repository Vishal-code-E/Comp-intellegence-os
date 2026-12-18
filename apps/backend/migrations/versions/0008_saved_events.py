"""saved changes: members' saved feed items; audit log lookup by organization

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-18 10:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('saved_events',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('org_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('delivery_id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['delivery_id'], ['deliveries.id'], name=op.f('fk_saved_events_delivery_id_deliveries'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], name=op.f('fk_saved_events_org_id_organizations'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_saved_events_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_saved_events')),
    sa.UniqueConstraint('org_id', 'user_id', 'delivery_id', name='uq_saved_events_org_user_delivery')
    )
    op.create_index(op.f('ix_saved_events_delivery_id'), 'saved_events', ['delivery_id'], unique=False)
    op.create_index(op.f('ix_saved_events_org_id'), 'saved_events', ['org_id'], unique=False)
    op.create_index(op.f('ix_saved_events_user_id'), 'saved_events', ['user_id'], unique=False)
    # The organization audit log is read newest first per organization.
    op.create_index('ix_audit_logs_org_created', 'audit_logs', ['org_id', 'created_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_audit_logs_org_created', table_name='audit_logs')
    op.drop_index(op.f('ix_saved_events_user_id'), table_name='saved_events')
    op.drop_index(op.f('ix_saved_events_org_id'), table_name='saved_events')
    op.drop_index(op.f('ix_saved_events_delivery_id'), table_name='saved_events')
    op.drop_table('saved_events')
