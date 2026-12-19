from dataclasses import dataclass, replace
from datetime import timedelta
from random import uniform
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.database import utc_now
from app.core.redaction import text as redact
from app.core.vault import secret_values
from app.engine.contracts import Definition, Problem
from app.engine.graph import CompiledNode, Graph, compile_graph, dependency_values
from app.engine.nodes import BUILTINS
from app.engine.registry import LogLevel
from app.engine.states import RunState, TaskState
from app.models import Execution, TaskDispatch, TaskExecution, WorkerPresence, WorkflowVersion
from app.repositories import executions as runs


def clock(db: Session):
    if db.get_bind().dialect.name == "postgresql":
        return db.scalar(select(func.clock_timestamp()))
    return utc_now()


def graph_for(db: Session, run: Execution) -> Graph:
    version = db.get(WorkflowVersion, run.workflow_version_id)
    return compile_graph(Definition.model_validate(version.definition), BUILTINS)


def current_attempts(db: Session, run_id: UUID) -> dict[str, TaskDispatch]:
    return dict(
        db.execute(
            select(TaskExecution.node_id, TaskDispatch)
            .join(
                TaskDispatch,
                and_(
                    TaskDispatch.task_id == TaskExecution.id,
                    TaskDispatch.attempt == TaskExecution.attempt,
                ),
            )
            .where(TaskExecution.execution_id == run_id)
        ).all()
    )


def new_dispatch(db: Session, task: TaskExecution, node: CompiledNode) -> None:
    db.add(
        TaskDispatch(
            task_id=task.id,
            attempt=task.attempt,
            queue=node.kind.queue,
            priority=node.spec.priority,
            timeout_seconds=node.spec.timeout_seconds,
        )
    )


def close_dispatch(
    dispatch: TaskDispatch, outcome: str, now, *, error: Problem | None = None, dead: bool = False
) -> None:
    dispatch.closed_at = now
    dispatch.outcome = outcome
    dispatch.error = error.payload() if error else None
    dispatch.dead_lettered_at = now if dead else None


def fail_attempt(
    db: Session,
    task: TaskExecution,
    dispatch: TaskDispatch | None,
    node: CompiledNode,
    error: Problem,
    settings: Settings,
    now,
    *,
    expired: bool = False,
) -> None:
    safe = node.kind.replay_safe(node.config)
    retry = error.retryable and safe and task.retries_used < node.spec.retries
    if retry:
        backoff = min(60, settings.engine_retry_base * 2**task.retries_used) * uniform(0.5, 1.0)
        task.retries_used += 1
        task.retry_due_at = now + timedelta(seconds=backoff)
        runs.move_task(db, task, TaskState.RETRYING, error=error)
    else:
        if error.retryable:
            error = (
                Problem("retry_exhausted", f"{error.message} The retry budget is exhausted.")
                if safe
                else Problem(
                    "external_outcome_unknown",
                    "The external operation may have taken effect. Automatic replay was withheld.",
                )
            )
        task.retry_due_at = None
        runs.move_task(db, task, TaskState.FAILED, error=error)
    if dispatch:
        close_dispatch(
            dispatch, "expired" if expired else "failed", now, error=error, dead=not retry
        )


def worker_status(worker: WorkerPresence, settings: Settings, now) -> str:
    if worker.stopped_at or worker.last_seen_at <= now - timedelta(
        seconds=settings.engine_worker_timeout
    ):
        return "offline"
    if worker.drain_requested or worker.draining:
        return "draining"
    return "online"


def live_workers(db: Session, settings: Settings, now) -> list[WorkerPresence]:
    return list(
        db.scalars(
            select(WorkerPresence).where(
                WorkerPresence.last_seen_at
                > now - timedelta(seconds=settings.engine_worker_timeout),
                WorkerPresence.stopped_at.is_(None),
                WorkerPresence.draining.is_(False),
                WorkerPresence.drain_requested.is_(False),
            )
        )
    )


def dispatches_due(
    db: Session, now, settings: Settings, queues: set[str], limit: int = 32
) -> list[TaskDispatch]:
    return list(
        db.scalars(
            select(TaskDispatch)
            .join(TaskExecution, TaskExecution.id == TaskDispatch.task_id)
            .join(Execution, Execution.id == TaskExecution.execution_id)
            .where(
                Execution.status == RunState.RUNNING,
                Execution.cancel_requested_at.is_(None),
                TaskExecution.status == TaskState.READY,
                TaskExecution.attempt == TaskDispatch.attempt,
                TaskDispatch.queue.in_(queues),
                TaskDispatch.claimed_at.is_(None),
                TaskDispatch.closed_at.is_(None),
                or_(
                    TaskDispatch.published_at.is_(None),
                    TaskDispatch.published_at
                    <= now - timedelta(seconds=settings.engine_republish_seconds),
                ),
            )
            .order_by(TaskDispatch.priority.desc(), TaskDispatch.created_at, TaskDispatch.id)
            .limit(limit)
            .with_for_update(of=TaskDispatch, skip_locked=True)
        )
    )


@dataclass(frozen=True)
class Assignment:
    node: CompiledNode
    values: list[JsonValue]
    inputs: dict[str, JsonValue]
    workspace: UUID
    execution: UUID
    task_id: UUID
    attempt: int
    correlation_id: str | None
    traceparent: str | None


def locked_dispatch(db: Session, dispatch_id: UUID):
    reference = db.execute(
        select(TaskExecution.execution_id, TaskExecution.id)
        .join(TaskDispatch, TaskDispatch.task_id == TaskExecution.id)
        .where(TaskDispatch.id == dispatch_id)
    ).one_or_none()
    if reference is None:
        return None
    run = runs.locked_run(db, reference.execution_id)
    return run, db.get(TaskExecution, reference.id), db.get(TaskDispatch, dispatch_id)


def claim(db: Session, dispatch_id: UUID, worker_id: UUID, settings: Settings) -> Assignment | None:
    locked = locked_dispatch(db, dispatch_id)
    if locked is None:
        return None
    run, task, dispatch = locked
    if (
        run.status != RunState.RUNNING
        or run.cancel_requested_at
        or task.status != TaskState.READY
        or task.attempt != dispatch.attempt
        or dispatch.claimed_at
        or dispatch.closed_at
    ):
        return None
    worker = db.scalar(
        select(WorkerPresence).where(WorkerPresence.id == worker_id).with_for_update()
    )
    now = clock(db)
    if (
        not worker
        or worker_status(worker, settings, now) != "online"
        or dispatch.queue not in worker.queues
    ):
        return None
    graph = graph_for(db, run)
    checkpoints = {
        item.node_id: item.output_data
        for item in runs.tasks(db, run.id)
        if item.status == TaskState.SUCCEEDED and item.output_data is not None
    }
    dispatch.claimed_at = now
    dispatch.lease_expires_at = now + timedelta(seconds=settings.engine_lease_seconds)
    dispatch.worker_id = worker_id
    runs.move_task(db, task, TaskState.RUNNING)
    values = dependency_values(graph, task.node_id, checkpoints)
    task.input_values = values
    return Assignment(
        graph.nodes[task.node_id],
        values,
        run.input_data,
        run.workspace_id,
        run.id,
        task.id,
        task.attempt,
        run.correlation_id,
        run.traceparent,
    )


def owned(db: Session, dispatch_id: UUID, worker_id: UUID):
    locked = locked_dispatch(db, dispatch_id)
    if not locked:
        return None
    run, task, dispatch = locked
    now = clock(db)
    if (
        run.status not in {RunState.RUNNING, RunState.PAUSED}
        or run.cancel_requested_at
        or task.status != TaskState.RUNNING
        or dispatch.attempt != task.attempt
        or dispatch.worker_id != worker_id
        or dispatch.closed_at
        or not dispatch.lease_expires_at
        or dispatch.lease_expires_at <= now
    ):
        return None
    return run, task, dispatch, now


def renew(db: Session, dispatch_id: UUID, worker_id: UUID, settings: Settings) -> bool:
    lease = owned(db, dispatch_id, worker_id)
    if not lease:
        return False
    _, _, dispatch, now = lease
    dispatch.lease_expires_at = now + timedelta(seconds=settings.engine_lease_seconds)
    return True


def log(
    db: Session,
    dispatch_id: UUID,
    worker_id: UUID,
    settings: Settings,
    level: LogLevel,
    event: str,
    message: str,
) -> bool:
    lease = owned(db, dispatch_id, worker_id)
    if not lease:
        return False
    run, task, _, _ = lease
    runs.append_log(
        db, task, level, event, redact(message, secret_values(db, run.workspace_id, settings))
    )
    return True


def settle(
    db: Session,
    dispatch_id: UUID,
    worker_id: UUID,
    settings: Settings,
    *,
    output: dict[str, JsonValue] | None = None,
    error: Problem | None = None,
) -> bool:
    lease = owned(db, dispatch_id, worker_id)
    if not lease:
        return False
    run, task, dispatch, now = lease
    if error is None:
        if output is None:
            raise ValueError("A successful attempt must persist its output")
        runs.move_task(db, task, TaskState.SUCCEEDED, output=output)
        close_dispatch(dispatch, "succeeded", now)
    else:
        node = graph_for(db, run).nodes[task.node_id]
        message = redact(error.message, secret_values(db, run.workspace_id, settings))
        fail_attempt(db, task, dispatch, node, replace(error, message=message), settings, now)
    run.reconcile_at = now
    return True
