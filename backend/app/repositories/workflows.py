from datetime import date, datetime
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import AuditEvent, Workflow


def scoped(workspace_id: UUID):
    return Workflow.workspace_id == workspace_id, Workflow.deleted_at.is_(None)


def find(db: Session, workspace_id: UUID, workflow_id: UUID, *, lock: bool) -> Workflow | None:
    query = select(Workflow).where(*scoped(workspace_id), Workflow.id == workflow_id)
    return db.scalar(query.with_for_update() if lock else query)


def list_page(
    db: Session,
    workspace_id: UUID,
    offset: int,
    limit: int,
    search: str,
) -> tuple[list[Workflow], int]:
    filters = list(scoped(workspace_id))
    if search:
        filters.append(
            or_(
                Workflow.name.icontains(search, autoescape=True),
                Workflow.description.icontains(search, autoescape=True),
            )
        )
    total = db.scalar(select(func.count()).select_from(Workflow).where(*filters)) or 0
    items = db.scalars(
        select(Workflow)
        .where(*filters)
        .order_by(Workflow.updated_at.desc(), Workflow.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return list(items), total


def activity_counts(db: Session, workspace_id: UUID, start: datetime, end: datetime):
    day = func.date(AuditEvent.created_at)
    return db.execute(
        select(day, AuditEvent.action, func.count())
        .where(
            AuditEvent.workspace_id == workspace_id,
            AuditEvent.created_at >= start,
            AuditEvent.created_at < end,
        )
        .group_by(day, AuditEvent.action)
    )


def as_date(day: date | str) -> date:
    return date.fromisoformat(day) if isinstance(day, str) else day


def recent_events(db: Session, workspace_id: UUID):
    return db.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.workspace_id == workspace_id,
            AuditEvent.action.in_(
                ("workflow.created", "workflow.updated", "workflow.deleted"),
            ),
        )
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id)
        .limit(6)
    )


def count_visible(db: Session, workspace_id: UUID) -> int:
    return db.scalar(select(func.count()).select_from(Workflow).where(*scoped(workspace_id))) or 0
