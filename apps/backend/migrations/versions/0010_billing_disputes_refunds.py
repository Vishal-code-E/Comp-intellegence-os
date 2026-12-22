"""chargebacks, and refunds and tax per invoice

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-23 09:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'billing_disputes',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('org_id', sa.UUID(), nullable=False),
        sa.Column('provider', sa.String(length=40), nullable=False),
        sa.Column('provider_dispute_id', sa.String(length=200), nullable=False),
        sa.Column('provider_invoice_id', sa.String(length=200), nullable=False),
        sa.Column('provider_subscription_id', sa.String(length=200), nullable=True),
        sa.Column('amount_minor', sa.BigInteger(), nullable=False),
        sa.Column('currency', sa.String(length=3), nullable=False),
        sa.Column('reason', sa.String(length=80), nullable=True),
        sa.Column('status', sa.String(length=40), nullable=False),
        sa.Column('opened_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('synced_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['org_id'], ['organizations.id'],
                                name=op.f('fk_billing_disputes_org_id_organizations'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_billing_disputes')),
        sa.UniqueConstraint('provider', 'provider_dispute_id', name='uq_billing_disputes_provider_dispute'),
    )
    op.create_index(op.f('ix_billing_disputes_org_id'), 'billing_disputes', ['org_id'], unique=False)
    op.add_column('subscriptions', sa.Column('disputed_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('billing_invoices', sa.Column('tax_minor', sa.BigInteger(), server_default='0', nullable=False))
    op.add_column('billing_invoices', sa.Column('refunded_minor', sa.BigInteger(), server_default='0', nullable=False))
    # Until now revenue was the amount paid less tax, so the difference is the tax.
    op.execute("UPDATE billing_invoices SET tax_minor = amount_paid_minor - revenue_minor "
               "WHERE status = 'paid' AND amount_paid_minor > revenue_minor")


def downgrade() -> None:
    op.drop_column('billing_invoices', 'refunded_minor')
    op.drop_column('billing_invoices', 'tax_minor')
    op.drop_column('subscriptions', 'disputed_at')
    op.drop_index(op.f('ix_billing_disputes_org_id'), table_name='billing_disputes')
    op.drop_table('billing_disputes')
