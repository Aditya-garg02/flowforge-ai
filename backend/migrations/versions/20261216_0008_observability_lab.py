"""Trace correlation, runtime metric indexes and isolated lab experiments."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261216_0008"
down_revision = "20261215_0007"
branch_labels = None
depends_on = None

TIME = sa.DateTime(timezone=True)
INDEXES = (
    ("executions", "finished_at", "ix_executions_finished"),
    ("task_executions", "finished_at", "ix_task_executions_finished"),
    ("task_dispatches", "closed_at", "ix_task_dispatches_closed"),
    ("task_dispatches", "claimed_at", "ix_task_dispatches_claimed"),
    ("ai_records", "created_at", "ix_ai_records_created"),
    ("task_dispatches", "created_at", "ix_task_dispatches_created"),
)


def upgrade():
    op.add_column("executions", sa.Column("correlation_id", sa.String(32)))
    op.add_column("executions", sa.Column("traceparent", sa.String(55)))
    op.add_column("ai_records", sa.Column("provider_duration_ms", sa.Integer()))
    for table, field, name in INDEXES:
        op.create_index(name, table, [field])
    op.create_table(
        "lab_operators",
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
    )
    op.create_table(
        "lab_experiments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("configuration", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("submitted_runs", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", TIME, nullable=False),
        sa.Column("deadline_at", TIME, nullable=False),
        sa.Column("cancel_requested_at", TIME),
        sa.Column("finished_at", TIME),
        sa.ForeignKeyConstraint(
            ["workspace_id", "workflow_id"], ["workflows.workspace_id", "workflows.id"]
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'cancelled', 'expired')",
            name=op.f("ck_lab_experiments_status"),
        ),
    )
    op.create_index("ix_lab_experiments_scope", "lab_experiments", ["workspace_id", "created_at"])
    op.create_table(
        "lab_executions",
        sa.Column("execution_id", sa.Uuid(), sa.ForeignKey("executions.id"), primary_key=True),
        sa.Column("experiment_id", sa.Uuid(), sa.ForeignKey("lab_experiments.id"), nullable=False),
    )
    op.create_index("ix_lab_executions_experiment_id", "lab_executions", ["experiment_id"])


def downgrade():
    op.drop_table("lab_executions")
    op.drop_table("lab_experiments")
    op.drop_table("lab_operators")
    for table, _, name in reversed(INDEXES):
        op.drop_index(name, table_name=table)
    op.drop_column("ai_records", "provider_duration_ms")
    op.drop_column("executions", "traceparent")
    op.drop_column("executions", "correlation_id")
