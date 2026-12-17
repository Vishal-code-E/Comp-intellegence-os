"""Platform staff flag; operator pause for public sources.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-16 20:09:57.063324
"""
from alembic import op
import sqlalchemy as sa


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None

OLD = "policy_status IN ('pending', 'approved', 'disallowed', 'blocked', 'unsupported')"
NEW = "policy_status IN ('pending', 'approved', 'disallowed', 'blocked', 'unsupported', 'paused')"


def upgrade() -> None:
    op.add_column('users', sa.Column('is_staff', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.drop_constraint(op.f('ck_public_sources_policy_status_valid'), 'public_sources', type_='check')
    op.create_check_constraint(op.f('ck_public_sources_policy_status_valid'), 'public_sources', NEW)


def downgrade() -> None:
    op.execute("UPDATE public_sources SET policy_status = 'approved', policy_reason = NULL "
               "WHERE policy_status = 'paused'")
    op.drop_constraint(op.f('ck_public_sources_policy_status_valid'), 'public_sources', type_='check')
    op.create_check_constraint(op.f('ck_public_sources_policy_status_valid'), 'public_sources', OLD)
    op.drop_column('users', 'is_staff')
