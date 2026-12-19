"""Persist editable workflow graphs, resources, triggers, and task input snapshots."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261215_0004"
down_revision = "20261215_0003"
branch_labels = None
depends_on = None

JSON_VALUE = sa.JSON().with_variant(JSONB(), "postgresql")
TIMESTAMP = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("workflows", sa.Column("draft_graph", JSON_VALUE))
    op.add_column(
        "workflows", sa.Column("draft_revision", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column("executions", sa.Column("trigger_node", sa.String(64)))
    op.add_column("task_executions", sa.Column("input_values", JSON_VALUE))
    op.create_table(
        "workspace_files",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", TIMESTAMP, nullable=False),
    )
    op.create_index(
        "ix_workspace_files_workspace_created", "workspace_files", ["workspace_id", "created_at"]
    )
    op.create_table(
        "workflow_triggers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("node_id", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("token_hash", sa.String(64)),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("inputs", JSON_VALUE, nullable=False),
        sa.Column("interval_seconds", sa.Integer()),
        sa.Column("next_fire_at", TIMESTAMP),
        sa.Column("last_fire_at", TIMESTAMP),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id", "workflow_id"], ["workflows.workspace_id", "workflows.id"]
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id", "version_id"], ["workflow_versions.workflow_id", "workflow_versions.id"]
        ),
        sa.CheckConstraint(
            "kind IN ('webhook', 'schedule')", name=op.f("ck_workflow_triggers_kind")
        ),
        sa.UniqueConstraint("version_id", "node_id", name="uq_workflow_triggers_version_node"),
    )
    op.create_index(
        "ix_workflow_triggers_due", "workflow_triggers", ["kind", "enabled", "next_fire_at"]
    )
    op.create_index(
        "ix_workflow_triggers_scope", "workflow_triggers", ["workspace_id", "workflow_id"]
    )


def downgrade() -> None:
    op.drop_table("workflow_triggers")
    op.drop_table("workspace_files")
    with op.batch_alter_table("task_executions") as batch:
        batch.drop_column("input_values")
    with op.batch_alter_table("executions") as batch:
        batch.drop_column("trigger_node")
    with op.batch_alter_table("workflows") as batch:
        batch.drop_column("draft_revision")
        batch.drop_column("draft_graph")
