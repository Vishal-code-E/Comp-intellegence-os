"""Track render outcomes on watches and relate shared checks to render work."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("watches", sa.Column("rendered", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("watches", sa.Column("render_status", sa.String(40)))
    op.add_column("fetch_runs", sa.Column("render_run_id", sa.Uuid()))
    op.create_foreign_key(op.f("fk_fetch_runs_render_run_id_fetch_runs"), "fetch_runs", "fetch_runs",
                          ["render_run_id"], ["id"], ondelete="SET NULL")
    op.create_index(op.f("ix_fetch_runs_render_run_id"), "fetch_runs", ["render_run_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_fetch_runs_render_run_id"), table_name="fetch_runs")
    op.drop_constraint(op.f("fk_fetch_runs_render_run_id_fetch_runs"), "fetch_runs", type_="foreignkey")
    op.drop_column("fetch_runs", "render_run_id")
    op.drop_column("watches", "render_status")
    op.drop_column("watches", "rendered")
