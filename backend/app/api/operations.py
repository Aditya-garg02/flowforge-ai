from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import and_, func, select

from app.api.dependencies import Config, Db, WorkspaceAccess, WorkspaceAdmin, require_mutation
from app.core.errors import ApiError
from app.distributed.broker import QUEUES
from app.engine.contracts import Contract
from app.engine.states import TaskState
from app.models import Execution, TaskDispatch, TaskExecution, WorkerPresence
from app.repositories import distributed as store
from app.services.access import audit

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["Operations"])


class WorkerView(BaseModel):
    id: UUID
    name: str
    status: str
    queues: list[str]
    concurrency: int
    last_seen_at: datetime
    drain_requested: bool
    active_here: int


class WorkerList(BaseModel):
    can_manage: bool
    workers: list[WorkerView]


class WorkerUpdate(Contract):
    drain: bool


@router.get("/workers")
def workers(db: Db, settings: Config, access: WorkspaceAccess) -> WorkerList:
    now = store.clock(db)
    counts = dict(
        db.execute(
            select(TaskDispatch.worker_id, func.count())
            .join(
                TaskExecution,
                TaskDispatch.task_id == TaskExecution.id,
            )
            .join(Execution, TaskExecution.execution_id == Execution.id)
            .where(
                Execution.workspace_id == access.workspace_id,
                TaskDispatch.closed_at.is_(None),
                TaskDispatch.lease_expires_at > now,
                TaskDispatch.worker_id.is_not(None),
            )
            .group_by(TaskDispatch.worker_id)
        ).all()
    )
    rows = db.scalars(
        select(WorkerPresence).order_by(WorkerPresence.last_seen_at.desc()).limit(100)
    )
    return WorkerList(
        can_manage=access.role in {"owner", "admin"}
        and access.user_id in settings.engine_operator_ids,
        workers=[
            WorkerView(
                id=row.id,
                name=row.name,
                status=store.worker_status(row, settings, now),
                queues=row.queues,
                concurrency=row.concurrency,
                last_seen_at=row.last_seen_at,
                drain_requested=row.drain_requested,
                active_here=counts.get(row.id, 0),
            )
            for row in rows
        ],
    )


@router.patch("/workers/{worker_id}", status_code=204, dependencies=[Depends(require_mutation)])
def change_worker(
    worker_id: UUID, payload: WorkerUpdate, db: Db, settings: Config, access: WorkspaceAdmin
) -> None:
    if access.user_id not in settings.engine_operator_ids:
        raise ApiError(
            403, "operator_required", "Worker controls require deployment operator access."
        )
    row = db.get(WorkerPresence, worker_id, with_for_update=True)
    if row is None:
        raise ApiError(404, "worker_not_found", "Worker not found.")
    if store.worker_status(row, settings, store.clock(db)) == "offline":
        raise ApiError(409, "worker_offline", "This worker is offline.")
    if row.drain_requested != payload.drain:
        row.drain_requested = payload.drain
        audit(
            db,
            access.workspace_id,
            access.user_id,
            "worker.drain_requested" if payload.drain else "worker.resume_requested",
            row.id,
            row.name,
        )
    db.commit()


class QueueCount(BaseModel):
    queue: str
    waiting: int
    running: int
    retrying: int
    dead_letters: int


class QueueEntry(BaseModel):
    id: UUID
    execution_id: UUID
    node_id: str
    queue: str
    priority: int
    attempt: int
    status: str
    available_at: datetime | None
    publish_count: int
    worker_name: str | None
    error: dict[str, str] | None


class QueuesView(BaseModel):
    counts: list[QueueCount]
    entries: list[QueueEntry]


@router.get("/queues")
def queues(
    db: Db, access: WorkspaceAccess, view: Literal["active", "dead"] = "active"
) -> QueuesView:
    current = TaskExecution.attempt == TaskDispatch.attempt
    state = TaskExecution.status
    active = and_(current, state.in_((TaskState.READY, TaskState.RUNNING, TaskState.RETRYING)))
    dead = TaskDispatch.dead_lettered_at.is_not(None)
    filters = Execution.workspace_id == access.workspace_id
    counts = db.execute(
        select(
            TaskDispatch.queue,
            func.count().filter(current, state == TaskState.READY),
            func.count().filter(current, state == TaskState.RUNNING),
            func.count().filter(current, state == TaskState.RETRYING),
            func.count().filter(dead),
        )
        .join(TaskExecution, TaskDispatch.task_id == TaskExecution.id)
        .join(
            Execution,
            TaskExecution.execution_id == Execution.id,
        )
        .where(filters)
        .group_by(TaskDispatch.queue)
    ).all()
    counts_by_queue = {queue: numbers for queue, *numbers in counts}
    entries = db.execute(
        select(TaskDispatch, TaskExecution, WorkerPresence.name)
        .join(
            TaskExecution,
            TaskDispatch.task_id == TaskExecution.id,
        )
        .join(Execution, TaskExecution.execution_id == Execution.id)
        .outerjoin(
            WorkerPresence,
            TaskDispatch.worker_id == WorkerPresence.id,
        )
        .where(filters, dead if view == "dead" else active)
        .order_by(
            TaskDispatch.dead_lettered_at.desc()
            if view == "dead"
            else TaskDispatch.priority.desc(),
            TaskDispatch.created_at.desc(),
            TaskDispatch.id,
        )
        .limit(50)
    ).all()
    return QueuesView(
        counts=[
            QueueCount(
                queue=queue,
                **dict(
                    zip(
                        ("waiting", "running", "retrying", "dead_letters"),
                        counts_by_queue.get(queue, [0, 0, 0, 0]),
                        strict=True,
                    )
                ),
            )
            for queue in QUEUES
        ],
        entries=[
            QueueEntry(
                id=dispatch.id,
                execution_id=task.execution_id,
                node_id=task.node_id,
                queue=dispatch.queue,
                priority=dispatch.priority,
                attempt=dispatch.attempt,
                status=dispatch.outcome if view == "dead" else task.status,
                available_at=task.retry_due_at if view == "active" else None,
                publish_count=dispatch.publish_count,
                worker_name=name,
                error=dispatch.error,
            )
            for dispatch, task, name in entries
        ],
    )
