"""Tenant discovery jobs and ranked candidate suggestions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "discovery_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("competitor_id", sa.Uuid(), sa.ForeignKey("competitors.id", ondelete="CASCADE"), nullable=False),
        sa.Column("website", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), server_default="queued", nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("candidates", postgresql.JSONB(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_discovery_jobs_org_comp_created", "discovery_jobs", ["org_id", "competitor_id", "created_at"])
    op.create_index(op.f("ix_discovery_jobs_org_id"), "discovery_jobs", ["org_id"])
    op.create_index(op.f("ix_discovery_jobs_competitor_id"), "discovery_jobs", ["competitor_id"])


def downgrade() -> None:
    op.drop_table("discovery_jobs")
