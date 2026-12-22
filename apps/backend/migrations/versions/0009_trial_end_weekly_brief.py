"""record when a trial ended; members' weekly brief email preference

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-22 08:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('subscriptions', sa.Column('trial_ended_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('memberships', sa.Column('weekly_brief', sa.Boolean(), server_default=sa.text('true'), nullable=False))


def downgrade() -> None:
    op.drop_column('memberships', 'weekly_brief')
    op.drop_column('subscriptions', 'trial_ended_at')
