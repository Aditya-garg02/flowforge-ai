"""Persist scoped AI requests, usage, immutable agent versions and approvals."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261215_0006"
down_revision = "20261215_0005"
branch_labels = None
depends_on = None
JSON = sa.JSON().with_variant(JSONB(), "postgresql")


def created():
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)


def upgrade():
    op.create_table(
        "agents",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        created(),
        sa.UniqueConstraint("workspace_id", "id", name="uq_agents_workspace_id"),
    )
    op.create_index("ix_agents_scope", "agents", ["workspace_id", "created_at"])
    op.create_table(
        "agent_versions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("agent_id", sa.Uuid(), sa.ForeignKey("agents.id"), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("spec", JSON, nullable=False),
        created(),
        sa.UniqueConstraint("agent_id", "number", name="uq_agent_versions_number"),
    )
    op.create_table(
        "ai_records",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("agent_version_id", sa.Uuid(), sa.ForeignKey("agent_versions.id")),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("request_data", JSON, nullable=False),
        sa.Column("state", JSON),
        sa.Column("result", JSON),
        sa.Column("error", JSON),
        sa.Column("input_tokens", sa.Integer()),
        sa.Column("output_tokens", sa.Integer()),
        sa.Column("estimated_cost", sa.Float()),
        created(),
    )
    op.create_index("ix_ai_records_scope", "ai_records", ["workspace_id", "created_at"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""CREATE FUNCTION protect_agent_version() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'Agent versions are immutable'; END; $$""")
        op.execute("""CREATE TRIGGER immutable_agent_version BEFORE UPDATE OR DELETE ON agent_versions
            FOR EACH ROW EXECUTE FUNCTION protect_agent_version()""")
    else:
        for operation in ("UPDATE", "DELETE"):
            op.execute(f"""CREATE TRIGGER immutable_agent_version_{operation.lower()} BEFORE {operation}
                ON agent_versions BEGIN SELECT RAISE(ABORT, 'Agent versions are immutable'); END""")


def downgrade():
    op.drop_table("ai_records")
    op.drop_table("agent_versions")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION protect_agent_version()")
    op.drop_table("agents")
