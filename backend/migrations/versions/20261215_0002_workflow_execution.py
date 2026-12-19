"""Persist workflow inputs, outcomes and task logs, and protect published versions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261215_0002"
down_revision = "20261215_0001"
branch_labels = None
depends_on = None

JSON_VALUE = sa.JSON().with_variant(JSONB(), "postgresql")
RUN_OLD = "'queued', 'running', 'succeeded', 'failed', 'cancelled'"
RUN_NEW = "'pending', 'running', 'succeeded', 'failed', 'cancelled'"
TASK_OLD = "'queued', 'running', 'succeeded', 'failed', 'cancelled', 'skipped'"
TASK_NEW = (
    "'pending', 'ready', 'running', 'succeeded', 'failed', 'skipped', 'cancelled', 'retrying'"
)


def change_status(table: str, condition: str, replacement: str, allowed: str) -> None:
    constraint = op.f(f"ck_{table}_status")
    with op.batch_alter_table(table) as batch:
        batch.drop_constraint(constraint, type_="check")
    op.execute(f"UPDATE {table} SET status = '{replacement}' WHERE {condition}")
    with op.batch_alter_table(table) as batch:
        batch.create_check_constraint(constraint, f"status IN ({allowed})")


def upgrade() -> None:
    change_status("executions", "status = 'queued'", "pending", RUN_NEW)
    change_status("task_executions", "status = 'queued'", "pending", TASK_NEW)
    with op.batch_alter_table("executions") as batch:
        batch.add_column(sa.Column("requested_by", sa.Uuid()))
        batch.create_foreign_key(
            op.f("fk_executions_requested_by_users"),
            "users",
            ["requested_by"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.add_column(sa.Column("input_data", JSON_VALUE, nullable=False, server_default="{}"))
        batch.add_column(sa.Column("output_data", JSON_VALUE))
        batch.add_column(sa.Column("error", JSON_VALUE))
        batch.add_column(sa.Column("cancel_requested_at", sa.DateTime(timezone=True)))
        batch.create_index(
            "ix_executions_workflow_history", ["workspace_id", "workflow_id", "created_at"]
        )
        batch.create_index("ix_executions_queue", ["status", "created_at"])
    with op.batch_alter_table("task_executions") as batch:
        batch.add_column(sa.Column("output_data", JSON_VALUE))
        batch.add_column(sa.Column("error", JSON_VALUE))
    op.create_table(
        "task_logs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "task_execution_id", sa.Uuid(), sa.ForeignKey("task_executions.id"), nullable=False
        ),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("level", sa.String(12), nullable=False),
        sa.Column("event", sa.String(48), nullable=False),
        sa.Column("message", sa.String(500), nullable=False),
        sa.CheckConstraint(
            "level IN ('info', 'warning', 'error')", name=op.f("ck_task_logs_level")
        ),
    )
    op.create_index("ix_task_logs_task_created", "task_logs", ["task_execution_id", "created_at"])
    if op.get_context().dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION flowforge_protect_workflow_version() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'Published workflow versions are immutable'; END;
            $$
        """)
        op.execute("""
            CREATE TRIGGER immutable_workflow_version BEFORE UPDATE OR DELETE ON workflow_versions
            FOR EACH ROW EXECUTE FUNCTION flowforge_protect_workflow_version()
        """)
    else:
        for operation in ("UPDATE", "DELETE"):
            op.execute(f"""
                CREATE TRIGGER immutable_workflow_version_{operation.lower()} BEFORE {operation} ON workflow_versions
                BEGIN SELECT RAISE(ABORT, 'Published workflow versions are immutable'); END
            """)


def downgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.execute("DROP TRIGGER immutable_workflow_version ON workflow_versions")
        op.execute("DROP FUNCTION flowforge_protect_workflow_version()")
    else:
        op.execute("DROP TRIGGER immutable_workflow_version_update")
        op.execute("DROP TRIGGER immutable_workflow_version_delete")
    op.drop_index("ix_task_logs_task_created", table_name="task_logs")
    op.drop_table("task_logs")
    with op.batch_alter_table("task_executions") as batch:
        batch.drop_column("error")
        batch.drop_column("output_data")
    with op.batch_alter_table("executions") as batch:
        batch.drop_index("ix_executions_queue")
        batch.drop_index("ix_executions_workflow_history")
        batch.drop_constraint(op.f("fk_executions_requested_by_users"), type_="foreignkey")
        for column in ("cancel_requested_at", "error", "output_data", "input_data", "requested_by"):
            batch.drop_column(column)
    change_status(
        "task_executions", "status IN ('pending', 'ready', 'retrying')", "queued", TASK_OLD
    )
    change_status("executions", "status = 'pending'", "queued", RUN_OLD)
