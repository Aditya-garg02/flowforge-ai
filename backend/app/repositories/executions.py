from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.core.redaction import text
from app.engine.contracts import Problem
from app.engine.executor import Outcome
from app.engine.registry import LogLevel
from app.engine.states import (
    TERMINAL_RUNS,
    TERMINAL_TASKS,
    InvalidTransition,
    RunState,
    TaskState,
    check_run,
    check_task,
)
from app.models import Execution, TaskExecution, TaskLog, WorkflowVersion


def versions(db: Session, workflow_id: UUID, offset: int, limit: int) -> list[WorkflowVersion]:
    return list(
        db.scalars(
            select(WorkflowVersion)
            .where(WorkflowVersion.workflow_id == workflow_id)
            .order_by(WorkflowVersion.number.desc())
            .offset(offset)
            .limit(limit)
        )
    )


def version(db: Session, workflow_id: UUID, number: int | None) -> WorkflowVersion | None:
    query = select(WorkflowVersion).where(WorkflowVersion.workflow_id == workflow_id)
    if number is not None:
        query = query.where(WorkflowVersion.number == number)
    return db.scalar(query.order_by(WorkflowVersion.number.desc()).limit(1))


def next_version(db: Session, workflow_id: UUID) -> int:
    current = db.scalar(
        select(func.max(WorkflowVersion.number)).where(WorkflowVersion.workflow_id == workflow_id)
    )
    return (current or 0) + 1


def history(db: Session, workspace_id: UUID, workflow_id: UUID, offset: int, limit: int):
    return db.execute(
        select(Execution, WorkflowVersion.number)
        .join(WorkflowVersion, Execution.workflow_version_id == WorkflowVersion.id)
        .where(Execution.workspace_id == workspace_id, Execution.workflow_id == workflow_id)
        .order_by(Execution.created_at.desc(), Execution.id)
        .offset(offset)
        .limit(limit)
    ).all()


def scoped_run(
    db: Session, workspace_id: UUID, run_id: UUID, *, lock: bool = False
) -> Execution | None:
    query = select(Execution).where(Execution.workspace_id == workspace_id, Execution.id == run_id)
    return db.scalar(
        query.with_for_update().execution_options(populate_existing=True) if lock else query
    )


def pending_run(db: Session) -> Execution | None:
    return db.scalar(
        select(Execution)
        .where(Execution.status == RunState.PENDING)
        .order_by(Execution.created_at, Execution.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )


def locked_run(db: Session, run_id: UUID) -> Execution:
    return db.scalars(
        select(Execution)
        .where(Execution.id == run_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()


def tasks(db: Session, run_id: UUID, *, open_only: bool = False) -> list[TaskExecution]:
    query = select(TaskExecution).where(TaskExecution.execution_id == run_id)
    if open_only:
        query = query.where(TaskExecution.status.not_in(TERMINAL_TASKS))
    else:
        query = query.order_by(
            TaskExecution.created_at, TaskExecution.node_id, TaskExecution.attempt
        )
    return list(db.scalars(query))


def task(db: Session, run_id: UUID, node: str) -> TaskExecution | None:
    return db.scalar(
        select(TaskExecution)
        .where(TaskExecution.execution_id == run_id, TaskExecution.node_id == node)
        .order_by(TaskExecution.attempt.desc())
        .limit(1)
    )


def log_order():
    # A database timestamp can be shared by multiple events in the same attempt.
    phase = case(
        {
            "task.reopened": 0,
            "task.ready": 1,
            "task.running": 2,
            "task.succeeded": 4,
            "task.failed": 4,
            "task.skipped": 4,
            "task.cancelled": 4,
            "task.retrying": 4,
        },
        value=TaskLog.event,
        else_=3,
    )
    return TaskLog.created_at, TaskLog.attempt, phase, TaskLog.id


def logs(db: Session, task_id: UUID) -> list[TaskLog]:
    return list(
        db.scalars(
            select(TaskLog).where(TaskLog.task_execution_id == task_id).order_by(*log_order())
        )
    )


def append_log(
    db: Session, record: TaskExecution, level: LogLevel, event: str, message: str
) -> None:
    db.add(
        TaskLog(
            task_execution_id=record.id,
            attempt=record.attempt,
            level=level,
            event=event,
            message=text(message)[:500],
        )
    )


def move_task(
    db: Session,
    record: TaskExecution,
    state: TaskState,
    *,
    output=None,
    error: Problem | None = None,
) -> None:
    current = TaskState(record.status)
    check_task(current, state)
    if current == TaskState.RETRYING and state == TaskState.READY:
        record.attempt += 1
    record.status = state
    record.output_data = output
    record.error = error.payload() if error else None
    now = utc_now()
    if state == TaskState.RUNNING and record.started_at is None:
        record.started_at = now
    if state in TERMINAL_TASKS:
        record.finished_at = now
    level: LogLevel = "error" if state == TaskState.FAILED else "warning" if error else "info"
    message = (
        error.message
        if error
        else {
            TaskState.READY: "Task is ready.",
            TaskState.RUNNING: "Task started.",
            TaskState.SUCCEEDED: "Task succeeded.",
            TaskState.SKIPPED: "Task had no active dependency inputs.",
            TaskState.CANCELLED: "Task was cancelled.",
            TaskState.FAILED: "Task failed.",
            TaskState.RETRYING: "Task will retry.",
        }[state]
    )
    append_log(db, record, level, f"task.{state}", message)


def begin(run: Execution) -> None:
    check_run(RunState(run.status), RunState.RUNNING)
    run.status = RunState.RUNNING
    run.started_at = utc_now()


def finish(db: Session, run: Execution, outcome: Outcome) -> None:
    if outcome.state not in TERMINAL_RUNS:
        raise InvalidTransition("Finalization requires a terminal execution state")
    state = RunState.CANCELLED if run.cancel_requested_at else outcome.state
    check_run(RunState(run.status), state)
    unfinished = tasks(db, run.id, open_only=True)
    if state == RunState.SUCCEEDED and unfinished:
        raise RuntimeError("A successful run still has unfinished tasks")
    for item in unfinished:
        item.retry_due_at = None
        if state == RunState.CANCELLED:
            move_task(db, item, TaskState.CANCELLED)
        else:
            next_state = (
                TaskState.FAILED
                if item.status in {TaskState.RUNNING, TaskState.RETRYING}
                else TaskState.SKIPPED
            )
            move_task(db, item, next_state, error=outcome.error)
    run.status = state
    run.finished_at = utc_now()
    run.output_data = outcome.output if state == RunState.SUCCEEDED else None
    run.error = outcome.error.payload() if state == RunState.FAILED and outcome.error else None
