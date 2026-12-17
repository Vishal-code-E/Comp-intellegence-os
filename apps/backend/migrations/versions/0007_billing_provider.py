"""billing provider: provider state on subscriptions, raw webhook events,
checkouts and invoices (payment grace, ordering, gross margin)

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-17 20:48:33.601415
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('billing_checkouts',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('org_id', sa.UUID(), nullable=False),
    sa.Column('provider', sa.String(length=40), nullable=False),
    sa.Column('provider_session_id', sa.String(length=200), nullable=True),
    sa.Column('plan_id', sa.UUID(), nullable=False),
    sa.Column('addons', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('requested_by', sa.UUID(), nullable=True),
    sa.Column('status', sa.String(length=20), server_default='open', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("status IN ('open', 'completed', 'expired')", name=op.f('ck_billing_checkouts_status_valid')),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], name=op.f('fk_billing_checkouts_org_id_organizations'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['plan_id'], ['plans.id'], name=op.f('fk_billing_checkouts_plan_id_plans'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['requested_by'], ['users.id'], name=op.f('fk_billing_checkouts_requested_by_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_billing_checkouts')),
    sa.UniqueConstraint('provider_session_id', name=op.f('uq_billing_checkouts_provider_session_id'))
    )
    op.create_index(op.f('ix_billing_checkouts_org_id'), 'billing_checkouts', ['org_id'], unique=False)
    op.create_index(op.f('ix_billing_checkouts_plan_id'), 'billing_checkouts', ['plan_id'], unique=False)
    op.create_index(op.f('ix_billing_checkouts_requested_by'), 'billing_checkouts', ['requested_by'], unique=False)
    op.create_table('billing_invoices',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('org_id', sa.UUID(), nullable=False),
    sa.Column('provider', sa.String(length=40), nullable=False),
    sa.Column('provider_invoice_id', sa.String(length=200), nullable=False),
    sa.Column('provider_subscription_id', sa.String(length=200), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('amount_due_minor', sa.BigInteger(), nullable=False),
    sa.Column('amount_paid_minor', sa.BigInteger(), nullable=False),
    sa.Column('revenue_minor', sa.BigInteger(), nullable=False),
    sa.Column('billing_reason', sa.String(length=40), nullable=True),
    sa.Column('period_start', sa.DateTime(timezone=True), nullable=True),
    sa.Column('period_end', sa.DateTime(timezone=True), nullable=True),
    sa.Column('invoice_created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('first_failed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('paid_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('open', 'failed', 'paid', 'void')", name=op.f('ck_billing_invoices_status_valid')),
    sa.CheckConstraint('amount_due_minor >= 0 AND amount_paid_minor >= 0', name=op.f('ck_billing_invoices_amounts_nonnegative')),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], name=op.f('fk_billing_invoices_org_id_organizations'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_billing_invoices')),
    sa.UniqueConstraint('provider', 'provider_invoice_id', name='uq_billing_invoices_provider_invoice')
    )
    op.create_index(op.f('ix_billing_invoices_org_id'), 'billing_invoices', ['org_id'], unique=False)
    op.add_column('billing_events', sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('billing_events', sa.Column('event_created_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('billing_events', sa.Column('org_id', sa.UUID(), nullable=True))
    op.add_column('billing_events', sa.Column('outcome', sa.String(length=80), nullable=True))
    op.add_column('billing_events', sa.Column('error', sa.Text(), nullable=True))
    op.add_column('billing_events', sa.Column('attempts', sa.Integer(), server_default='0', nullable=False))
    op.create_index(op.f('ix_billing_events_org_id'), 'billing_events', ['org_id'], unique=False)
    op.create_foreign_key(op.f('fk_billing_events_org_id_organizations'), 'billing_events', 'organizations', ['org_id'], ['id'], ondelete='SET NULL')
    op.add_column('subscriptions', sa.Column('provider_synced_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('subscriptions', sa.Column('provider_schedule_id', sa.String(length=200), nullable=True))
    op.add_column('subscriptions', sa.Column('cancel_at_period_end', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('subscriptions', sa.Column('canceled_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('subscriptions', sa.Column('payment_failed_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('subscriptions', sa.Column('payment_grace_until', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('subscriptions', 'payment_grace_until')
    op.drop_column('subscriptions', 'payment_failed_at')
    op.drop_column('subscriptions', 'canceled_at')
    op.drop_column('subscriptions', 'cancel_at_period_end')
    op.drop_column('subscriptions', 'provider_schedule_id')
    op.drop_column('subscriptions', 'provider_synced_at')
    op.drop_constraint(op.f('fk_billing_events_org_id_organizations'), 'billing_events', type_='foreignkey')
    op.drop_index(op.f('ix_billing_events_org_id'), table_name='billing_events')
    op.drop_column('billing_events', 'attempts')
    op.drop_column('billing_events', 'error')
    op.drop_column('billing_events', 'outcome')
    op.drop_column('billing_events', 'org_id')
    op.drop_column('billing_events', 'event_created_at')
    op.drop_column('billing_events', 'payload')
    op.drop_index(op.f('ix_billing_invoices_org_id'), table_name='billing_invoices')
    op.drop_table('billing_invoices')
    op.drop_index(op.f('ix_billing_checkouts_requested_by'), table_name='billing_checkouts')
    op.drop_index(op.f('ix_billing_checkouts_plan_id'), table_name='billing_checkouts')
    op.drop_index(op.f('ix_billing_checkouts_org_id'), table_name='billing_checkouts')
    op.drop_table('billing_checkouts')
