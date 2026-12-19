"""Add trigger options and durable occurrence history."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261215_0005"
down_revision = "20261215_0004"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "workflow_triggers", sa.Column("options", sa.JSON().with_variant(JSONB(), "postgresql"))
    )
    op.create_table(
        "trigger_receipts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("trigger_id", sa.Uuid(), sa.ForeignKey("workflow_triggers.id"), nullable=False),
        sa.Column("execution_id", sa.Uuid(), sa.ForeignKey("executions.id")),
        sa.Column("occurrence_key", sa.String(128)),
        sa.Column("scheduled_at", sa.DateTime(timezone=True)),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("method", sa.String(8)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("trigger_id", "occurrence_key", name="uq_trigger_receipts_occurrence"),
    )
    op.create_index("ix_trigger_receipts_history", "trigger_receipts", ["trigger_id", "created_at"])


def downgrade():
    op.drop_table("trigger_receipts")
    op.drop_column("workflow_triggers", "options")
