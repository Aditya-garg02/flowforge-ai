from datetime import UTC, datetime, time, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.core.errors import ApiError
from app.core.redaction import strings
from app.models import AuditEvent, Workflow
from app.repositories import workflows
from app.schemas import (
    Action,
    ActivityDay,
    DashboardView,
    EventView,
    WorkflowCreate,
    WorkflowUpdate,
)

ACTIVITY_FIELDS = {
    "workflow.created": "created",
    "workflow.updated": "updated",
    "workflow.deleted": "deleted",
}


def redact_graph(graph: dict, secrets: tuple[str, ...]) -> dict:
    nodes = []
    for node in graph.get("nodes", []):
        values = {
            field: strings(node[field], secrets) for field in ("config", "label") if field in node
        }
        nodes.append({**node, **values})
    return {**graph, "nodes": nodes}


def require_credential_references(graph: dict, secrets: tuple[str, ...]) -> None:
    if graph != redact_graph(graph, secrets):
        raise ApiError(
            422,
            "inline_credential",
            "Use a credential reference instead of placing a secret in the workflow.",
        )


def get(db: Session, workspace_id: UUID, workflow_id: UUID, *, lock: bool = False) -> Workflow:
    workflow = workflows.find(db, workspace_id, workflow_id, lock=lock)
    if workflow is None:
        raise ApiError(404, "workflow_not_found", "Workflow not found.")
    return workflow


def record(db: Session, workflow: Workflow, actor_id: UUID, action: Action) -> None:
    db.add(
        AuditEvent(
            workspace_id=workflow.workspace_id,
            actor_id=actor_id,
            action=action,
            resource_id=workflow.id,
            resource_name=workflow.name,
        )
    )


def create(db: Session, workspace_id: UUID, actor_id: UUID, payload: WorkflowCreate) -> Workflow:
    workflow = Workflow(workspace_id=workspace_id, created_by=actor_id, **payload.model_dump())
    db.add(workflow)
    db.flush()
    record(db, workflow, actor_id, "workflow.created")
    db.commit()
    return workflow


def update(
    db: Session, workspace_id: UUID, actor_id: UUID, workflow_id: UUID, payload: WorkflowUpdate
):
    workflow = get(db, workspace_id, workflow_id, lock=True)
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise ApiError(422, "empty_update", "Provide a name or description to update.")
    if any(getattr(workflow, field) != value for field, value in changes.items()):
        for field, value in changes.items():
            setattr(workflow, field, value)
        record(db, workflow, actor_id, "workflow.updated")
    db.commit()
    return workflow


def remove(db: Session, workspace_id: UUID, actor_id: UUID, workflow_id: UUID) -> None:
    workflow = get(db, workspace_id, workflow_id, lock=True)
    workflow.deleted_at = utc_now()
    record(db, workflow, actor_id, "workflow.deleted")
    db.commit()


def dashboard(db: Session, workspace_id: UUID) -> DashboardView:
    first = utc_now().date() - timedelta(days=6)
    days = {
        first + timedelta(days=day): ActivityDay(date=first + timedelta(days=day))
        for day in range(7)
    }
    start = datetime.combine(first, time.min, tzinfo=UTC)
    for day, action, count in workflows.activity_counts(
        db, workspace_id, start, start + timedelta(days=7)
    ):
        field = ACTIVITY_FIELDS.get(action)
        if field:
            setattr(days[workflows.as_date(day)], field, count)
    return DashboardView(
        total_workflows=workflows.count_visible(db, workspace_id),
        created_last_7_days=sum(day.created for day in days.values()),
        updated_last_7_days=sum(day.updated for day in days.values()),
        activity=list(days.values()),
        recent_events=[
            EventView.model_validate(event) for event in workflows.recent_events(db, workspace_id)
        ],
    )
