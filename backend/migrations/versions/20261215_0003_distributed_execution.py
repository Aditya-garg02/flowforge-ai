"""Store dispatch intents, attempts, worker registrations and pause state."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261215_0003"
down_revision = "20261215_0002"
branch_labels = None
depends_on = None

TIMESTAMP = sa.DateTime(timezone=True)
JSON_VALUE = sa.JSON().with_variant(JSONB(), "postgresql")
RUN_STATES = "'pending', 'running', 'succeeded', 'failed', 'cancelled'"


def upgrade() -> None:
    with op.batch_alter_table("executions") as batch:
        batch.drop_constraint(op.f("ck_executions_status"), type_="check")
        batch.create_check_constraint(
            op.f("ck_executions_status"), f"status IN ({RUN_STATES}, 'paused')"
        )
        batch.add_column(
            sa.Column("reconcile_at", TIMESTAMP, nullable=False, server_default=sa.func.now())
        )
        batch.add_column(sa.Column("start_key", sa.String(128)))
        batch.create_unique_constraint(
            "uq_executions_start_key", ["workspace_id", "workflow_id", "start_key"]
        )
        batch.create_index("ix_executions_reconcile", ["status", "reconcile_at"])
    with op.batch_alter_table("task_executions") as batch:
        batch.add_column(sa.Column("retry_due_at", TIMESTAMP))
        batch.add_column(
            sa.Column("retries_used", sa.Integer(), server_default="0", nullable=False)
        )
    op.execute(
        "UPDATE task_executions SET retries_used = attempt - 1 + CASE WHEN status = 'retrying' THEN 1 ELSE 0 END WHERE attempt > 1 OR status = 'retrying'"
    )
    op.create_table(
        "worker_presence",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("queues", JSON_VALUE, nullable=False),
        sa.Column("concurrency", sa.Integer(), nullable=False),
        sa.Column("last_seen_at", TIMESTAMP, nullable=False),
        sa.Column("stopped_at", TIMESTAMP),
        sa.Column("drain_requested", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("draining", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_index("ix_worker_presence_seen", "worker_presence", ["last_seen_at"])
    op.create_table(
        "task_dispatches",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.Column("task_id", sa.Uuid(), sa.ForeignKey("task_executions.id"), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("queue", sa.String(16), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("timeout_seconds", sa.Float(), nullable=False),
        sa.Column("published_at", TIMESTAMP),
        sa.Column("publish_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("worker_id", sa.Uuid(), sa.ForeignKey("worker_presence.id")),
        sa.Column("claimed_at", TIMESTAMP),
        sa.Column("lease_expires_at", TIMESTAMP),
        sa.Column("closed_at", TIMESTAMP),
        sa.Column("outcome", sa.String(16)),
        sa.Column("error", JSON_VALUE),
        sa.Column("dead_lettered_at", TIMESTAMP),
        sa.UniqueConstraint("task_id", "attempt", name="uq_task_dispatches_task_attempt"),
        sa.CheckConstraint("queue IN ('compute', 'http')", name=op.f("ck_task_dispatches_queue")),
    )
    op.create_index("ix_task_dispatches_outbox", "task_dispatches", ["published_at", "created_at"])
    op.create_index("ix_task_dispatches_lease", "task_dispatches", ["lease_expires_at"])
    op.create_index("ix_task_dispatches_worker", "task_dispatches", ["worker_id", "closed_at"])


def downgrade() -> None:
    op.drop_table("task_dispatches")
    op.drop_table("worker_presence")
    with op.batch_alter_table("task_executions") as batch:
        batch.drop_column("retry_due_at")
        batch.drop_column("retries_used")
    op.execute("UPDATE executions SET status = 'running' WHERE status = 'paused'")
    with op.batch_alter_table("executions") as batch:
        batch.drop_index("ix_executions_reconcile")
        batch.drop_constraint("uq_executions_start_key", type_="unique")
        batch.drop_column("start_key")
        batch.drop_column("reconcile_at")
        batch.drop_constraint(op.f("ck_executions_status"), type_="check")
        batch.create_check_constraint(op.f("ck_executions_status"), f"status IN ({RUN_STATES})")
