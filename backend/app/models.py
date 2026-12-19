from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, CreatedAt, UTCDateTime, utc_now
from app.engine.states import RunState, TaskState

json_value = JSON().with_variant(JSONB(), "postgresql")


def status_constraint(states: type[RunState] | type[TaskState]) -> CheckConstraint:
    allowed = ", ".join(f"'{state.value}'" for state in states)
    return CheckConstraint(f"status IN ({allowed})", name="status")


class User(CreatedAt, Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(Text)


class Workspace(CreatedAt, Base):
    __tablename__ = "workspaces"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(16), server_default="personal")


class Membership(CreatedAt, Base):
    __tablename__ = "memberships"
    __table_args__ = (
        CheckConstraint("role IN ('owner', 'admin', 'editor', 'operator', 'viewer')", name="role"),
        Index("ix_memberships_user_id", "user_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(16))


class UserSession(CreatedAt, Base):
    __tablename__ = "user_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)


class Workflow(CreatedAt, Base):
    __tablename__ = "workflows"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        Index("ix_workflows_workspace_visible_updated", "workspace_id", "deleted_at", "updated_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(100))
    draft_graph: Mapped[dict[str, Any] | None] = mapped_column(json_value)
    draft_revision: Mapped[int] = mapped_column(server_default="0")
    description: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class WorkflowVersion(CreatedAt, Base):
    __tablename__ = "workflow_versions"
    __table_args__ = (
        UniqueConstraint("workflow_id", "id", name="uq_workflow_versions_workflow_id_id"),
        UniqueConstraint("workflow_id", "number", name="uq_workflow_versions_workflow_id_number"),
        CheckConstraint("number >= 1", name="positive_number"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workflow_id: Mapped[UUID] = mapped_column(ForeignKey("workflows.id"))
    number: Mapped[int]
    definition: Mapped[dict[str, Any]] = mapped_column(json_value)


class Execution(CreatedAt, Base):
    __tablename__ = "executions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "workflow_id"], ["workflows.workspace_id", "workflows.id"]
        ),
        ForeignKeyConstraint(
            ["workflow_id", "workflow_version_id"],
            ["workflow_versions.workflow_id", "workflow_versions.id"],
        ),
        status_constraint(RunState),
        Index("ix_executions_workspace_created", "workspace_id", "created_at"),
        Index("ix_executions_workflow_version", "workflow_id", "workflow_version_id"),
        Index("ix_executions_workflow_history", "workspace_id", "workflow_id", "created_at"),
        Index("ix_executions_queue", "status", "created_at"),
        Index("ix_executions_reconcile", "status", "reconcile_at"),
        Index("ix_executions_finished", "finished_at"),
        UniqueConstraint(
            "workspace_id", "workflow_id", "start_key", name="uq_executions_start_key"
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    workflow_id: Mapped[UUID]
    workflow_version_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(16))
    requested_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    input_data: Mapped[dict[str, Any]] = mapped_column(json_value, server_default="{}")
    output_data: Mapped[dict[str, Any] | None] = mapped_column(json_value)
    error: Mapped[dict[str, str] | None] = mapped_column(json_value)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    reconcile_at: Mapped[datetime] = mapped_column(UTCDateTime(), server_default=func.now())
    start_key: Mapped[str | None] = mapped_column(String(128))
    correlation_id: Mapped[str | None] = mapped_column(String(32))
    traceparent: Mapped[str | None] = mapped_column(String(55))
    trigger_node: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class TaskExecution(CreatedAt, Base):
    __tablename__ = "task_executions"
    __table_args__ = (
        UniqueConstraint("execution_id", "node_id", "attempt"),
        CheckConstraint("attempt >= 1", name="positive_attempt"),
        status_constraint(TaskState),
        Index("ix_task_executions_finished", "finished_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    execution_id: Mapped[UUID] = mapped_column(ForeignKey("executions.id"))
    node_id: Mapped[str] = mapped_column(String(128))
    attempt: Mapped[int]
    status: Mapped[str] = mapped_column(String(16))
    input_values: Mapped[list[Any] | None] = mapped_column(json_value)
    output_data: Mapped[dict[str, Any] | None] = mapped_column(json_value)
    error: Mapped[dict[str, str] | None] = mapped_column(json_value)
    retry_due_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    retries_used: Mapped[int] = mapped_column(server_default="0")
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class TaskLog(CreatedAt, Base):
    __tablename__ = "task_logs"
    __table_args__ = (
        CheckConstraint("level IN ('info', 'warning', 'error')", name="level"),
        Index("ix_task_logs_task_created", "task_execution_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    task_execution_id: Mapped[UUID] = mapped_column(ForeignKey("task_executions.id"))
    attempt: Mapped[int]
    level: Mapped[str] = mapped_column(String(12))
    event: Mapped[str] = mapped_column(String(48))
    message: Mapped[str] = mapped_column(String(500))


class WorkspaceFile(CreatedAt, Base):
    __tablename__ = "workspace_files"
    __table_args__ = (Index("ix_workspace_files_workspace_created", "workspace_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"))
    name: Mapped[str] = mapped_column(String(160))
    size: Mapped[int]
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)


class WorkflowTrigger(CreatedAt, Base):
    __tablename__ = "workflow_triggers"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "workflow_id"], ["workflows.workspace_id", "workflows.id"]
        ),
        ForeignKeyConstraint(
            ["workflow_id", "version_id"], ["workflow_versions.workflow_id", "workflow_versions.id"]
        ),
        CheckConstraint("kind IN ('webhook', 'schedule')", name="kind"),
        Index("ix_workflow_triggers_due", "kind", "enabled", "next_fire_at"),
        Index("ix_workflow_triggers_scope", "workspace_id", "workflow_id"),
        UniqueConstraint("version_id", "node_id", name="uq_workflow_triggers_version_node"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    workflow_id: Mapped[UUID]
    version_id: Mapped[UUID]
    node_id: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16))
    token_hash: Mapped[str | None] = mapped_column(String(64))
    enabled: Mapped[bool] = mapped_column(Boolean)
    inputs: Mapped[dict[str, Any]] = mapped_column(json_value)
    interval_seconds: Mapped[int | None]
    options: Mapped[dict[str, Any] | None] = mapped_column(json_value)
    next_fire_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_fire_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class TriggerReceipt(CreatedAt, Base):
    __tablename__ = "trigger_receipts"
    __table_args__ = (
        UniqueConstraint("trigger_id", "occurrence_key", name="uq_trigger_receipts_occurrence"),
        Index("ix_trigger_receipts_history", "trigger_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    trigger_id: Mapped[UUID] = mapped_column(ForeignKey("workflow_triggers.id"))
    execution_id: Mapped[UUID | None] = mapped_column(ForeignKey("executions.id"))
    occurrence_key: Mapped[str | None] = mapped_column(String(128))
    scheduled_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    outcome: Mapped[str] = mapped_column(String(32))
    method: Mapped[str | None] = mapped_column(String(8))


class WorkerPresence(CreatedAt, Base):
    __tablename__ = "worker_presence"
    __table_args__ = (Index("ix_worker_presence_seen", "last_seen_at"),)

    id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    queues: Mapped[list[str]] = mapped_column(json_value)
    concurrency: Mapped[int]
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime())
    stopped_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    drain_requested: Mapped[bool] = mapped_column(Boolean, server_default=false())
    draining: Mapped[bool] = mapped_column(Boolean, server_default=false())


class TaskDispatch(CreatedAt, Base):
    __tablename__ = "task_dispatches"
    __table_args__ = (
        UniqueConstraint("task_id", "attempt", name="uq_task_dispatches_task_attempt"),
        CheckConstraint("queue IN ('compute', 'http')", name="queue"),
        Index("ix_task_dispatches_outbox", "published_at", "created_at"),
        Index("ix_task_dispatches_lease", "lease_expires_at"),
        Index("ix_task_dispatches_worker", "worker_id", "closed_at"),
        Index("ix_task_dispatches_closed", "closed_at"),
        Index("ix_task_dispatches_claimed", "claimed_at"),
        Index("ix_task_dispatches_created", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("task_executions.id"))
    attempt: Mapped[int]
    queue: Mapped[str] = mapped_column(String(16))
    priority: Mapped[int]
    timeout_seconds: Mapped[float] = mapped_column(Float)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    publish_count: Mapped[int] = mapped_column(server_default="0")
    worker_id: Mapped[UUID | None] = mapped_column(ForeignKey("worker_presence.id"))
    claimed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    lease_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    outcome: Mapped[str | None] = mapped_column(String(16))
    error: Mapped[dict[str, str] | None] = mapped_column(json_value)
    dead_lettered_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class AuditEvent(CreatedAt, Base):
    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_events_workspace_created", "workspace_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"))
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(48))
    resource_id: Mapped[UUID]
    resource_name: Mapped[str] = mapped_column(String(100))


class Agent(CreatedAt, Base):
    __tablename__ = "agents"
    __table_args__ = (
        Index("ix_agents_scope", "workspace_id", "created_at"),
        UniqueConstraint("workspace_id", "id", name="uq_agents_workspace_id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"))


class AgentVersion(CreatedAt, Base):
    __tablename__ = "agent_versions"
    __table_args__ = (UniqueConstraint("agent_id", "number", name="uq_agent_versions_number"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    agent_id: Mapped[UUID] = mapped_column(ForeignKey("agents.id"))
    number: Mapped[int]
    spec: Mapped[dict[str, Any]] = mapped_column(json_value)


class AiRecord(CreatedAt, Base):
    __tablename__ = "ai_records"
    __table_args__ = (
        Index("ix_ai_records_scope", "workspace_id", "created_at"),
        Index("ix_ai_records_created", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"))
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    agent_version_id: Mapped[UUID | None] = mapped_column(ForeignKey("agent_versions.id"))
    kind: Mapped[str] = mapped_column(String(24))
    provider: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(24))
    request_data: Mapped[dict[str, Any]] = mapped_column(json_value)
    state: Mapped[dict[str, Any] | None] = mapped_column(json_value)
    result: Mapped[dict[str, Any] | None] = mapped_column(json_value)
    error: Mapped[dict[str, str] | None] = mapped_column(json_value)
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    estimated_cost: Mapped[float | None]
    provider_duration_ms: Mapped[int | None]


class LabOperator(Base):
    __tablename__ = "lab_operators"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )


class LabExperiment(CreatedAt, Base):
    __tablename__ = "lab_experiments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "workflow_id"], ["workflows.workspace_id", "workflows.id"]
        ),
        Index("ix_lab_experiments_scope", "workspace_id", "created_at"),
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'cancelled', 'expired')", name="status"
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    workflow_id: Mapped[UUID]
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    configuration: Mapped[dict[str, Any]] = mapped_column(json_value)
    status: Mapped[str] = mapped_column(String(16))
    submitted_runs: Mapped[int] = mapped_column(server_default="0")
    deadline_at: Mapped[datetime] = mapped_column(UTCDateTime())
    cancel_requested_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class LabExecution(Base):
    __tablename__ = "lab_executions"

    execution_id: Mapped[UUID] = mapped_column(ForeignKey("executions.id"), primary_key=True)
    experiment_id: Mapped[UUID] = mapped_column(ForeignKey("lab_experiments.id"), index=True)


class WorkspaceInvitation(CreatedAt, Base):
    __tablename__ = "workspace_invitations"
    __table_args__ = (Index("ix_invitation_workspace_created", "workspace_id", "created_at"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"))
    email: Mapped[str] = mapped_column(String(254))
    role: Mapped[str] = mapped_column(String(16))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())
    accepted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class VaultEntry(CreatedAt, Base):
    __tablename__ = "vault_entries"
    __table_args__ = (UniqueConstraint("workspace_id", "alias", name="uq_vault_workspace_alias"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"))
    alias: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(32))
    key_id: Mapped[str] = mapped_column(String(64))
    sealed: Mapped[bytes] = mapped_column(LargeBinary)
    revision: Mapped[int] = mapped_column(server_default="1")
    rotated_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    check_status: Mapped[str | None] = mapped_column(String(32))
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class ApiKey(CreatedAt, Base):
    __tablename__ = "api_keys"
    __table_args__ = (Index("ix_api_key_workspace_created", "workspace_id", "created_at"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"))
    issuer_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(100))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    prefix: Mapped[str] = mapped_column(String(16))
    scopes: Mapped[list[str]] = mapped_column(json_value)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class ApiUsage(CreatedAt, Base):
    __tablename__ = "api_usage"
    __table_args__ = (Index("ix_api_usage_key_created", "key_id", "created_at"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    key_id: Mapped[UUID] = mapped_column(ForeignKey("api_keys.id"))
    route: Mapped[str] = mapped_column(String(200))
    method: Mapped[str] = mapped_column(String(8))
    status: Mapped[int]
    duration_ms: Mapped[int]


class WorkflowApproval(CreatedAt, Base):
    __tablename__ = "workflow_approvals"
    __table_args__ = (UniqueConstraint("task_id", "attempt", name="uq_approval_task_attempt"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("task_executions.id"))
    attempt: Mapped[int]
    prompt: Mapped[str] = mapped_column(String(250))
    approved: Mapped[bool | None] = mapped_column(Boolean)
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
