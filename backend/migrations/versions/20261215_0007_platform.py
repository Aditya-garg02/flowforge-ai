"""Team roles, vault, API keys and durable workflow approvals."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261215_0007"
down_revision = "20261215_0006"
branch_labels = None
depends_on = None
TIME = sa.DateTime(timezone=True)
JSON = sa.JSON().with_variant(JSONB(), "postgresql")


def identity():
    return sa.Column("id", sa.Uuid(), primary_key=True)


def created():
    return sa.Column("created_at", TIME, nullable=False)


def workspace():
    return sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False)


def upgrade():
    op.add_column(
        "workspaces", sa.Column("kind", sa.String(16), nullable=False, server_default="personal")
    )
    with op.batch_alter_table("memberships") as batch:
        batch.drop_constraint(op.f("ck_memberships_role"), type_="check")
        batch.create_check_constraint(
            op.f("ck_memberships_role"),
            "role IN ('owner', 'admin', 'editor', 'operator', 'viewer')",
        )
    op.create_table(
        "workspace_invitations",
        identity(),
        workspace(),
        created(),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", TIME, nullable=False),
        sa.Column("accepted_at", TIME),
        sa.Column("revoked_at", TIME),
    )
    op.create_index(
        "ix_invitation_workspace_created", "workspace_invitations", ["workspace_id", "created_at"]
    )
    op.create_table(
        "vault_entries",
        identity(),
        workspace(),
        created(),
        sa.Column("alias", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("key_id", sa.String(64), nullable=False),
        sa.Column("sealed", sa.LargeBinary(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("rotated_at", TIME),
        sa.Column("checked_at", TIME),
        sa.Column("check_status", sa.String(32)),
        sa.Column("revoked_at", TIME),
        sa.UniqueConstraint("workspace_id", "alias", name="uq_vault_workspace_alias"),
    )
    op.create_table(
        "api_keys",
        identity(),
        workspace(),
        created(),
        sa.Column("issuer_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("prefix", sa.String(16), nullable=False),
        sa.Column("scopes", JSON, nullable=False),
        sa.Column("expires_at", TIME, nullable=False),
        sa.Column("revoked_at", TIME),
    )
    op.create_index("ix_api_key_workspace_created", "api_keys", ["workspace_id", "created_at"])
    op.create_table(
        "api_usage",
        identity(),
        created(),
        sa.Column("key_id", sa.Uuid(), sa.ForeignKey("api_keys.id"), nullable=False),
        sa.Column("route", sa.String(200), nullable=False),
        sa.Column("method", sa.String(8), nullable=False),
        sa.Column("status", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
    )
    op.create_index("ix_api_usage_key_created", "api_usage", ["key_id", "created_at"])
    op.create_table(
        "workflow_approvals",
        identity(),
        created(),
        sa.Column("task_id", sa.Uuid(), sa.ForeignKey("task_executions.id"), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("prompt", sa.String(250), nullable=False),
        sa.Column("approved", sa.Boolean()),
        sa.Column("decided_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("decided_at", TIME),
        sa.UniqueConstraint("task_id", "attempt", name="uq_approval_task_attempt"),
    )


def downgrade():
    for table in (
        "workflow_approvals",
        "api_usage",
        "api_keys",
        "vault_entries",
        "workspace_invitations",
    ):
        op.drop_table(table)
    op.execute(
        "UPDATE memberships SET role = CASE WHEN role = 'admin' THEN 'editor' ELSE 'viewer' END WHERE role IN ('admin', 'operator')"
    )
    with op.batch_alter_table("memberships") as batch:
        batch.drop_constraint(op.f("ck_memberships_role"), type_="check")
        batch.create_check_constraint(
            op.f("ck_memberships_role"), "role IN ('owner', 'editor', 'viewer')"
        )
    op.drop_column("workspaces", "kind")
