from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import distinct, extract, func, select

from app.api.dependencies import Config, Db, WorkspaceAccess
from app.core.errors import ApiError
from app.engine.states import RunState, TaskState
from app.models import (
    Execution,
    TaskDispatch,
    TaskExecution,
    WorkerPresence,
    Workflow,
    WorkflowVersion,
)
from app.repositories.distributed import clock
from app.repositories.workflows import as_date, count_visible

router = APIRouter(tags=["Analytics"])


@router.get("/workspaces/{workspace_id}/analytics")
def analytics(
    workspace_id: UUID,
    db: Db,
    access: WorkspaceAccess,
    config: Config,
    days: Annotated[int, Query(ge=1, le=90)] = 7,
    end: date | None = None,
):
    workspace = access.workspace_id
    now = clock(db)
    last = end or now.date()
    if last == date.max or (last - date.min).days < days - 1:
        raise ApiError(
            422, "analytics_date_range", "Choose a date range within the supported calendar."
        )
    first = last - timedelta(days=days - 1)
    start = datetime.combine(first, time.min, UTC)
    stop = datetime.combine(last + timedelta(days=1), time.min, UTC)
    period = (
        Execution.workspace_id == workspace,
        Execution.created_at >= start,
        Execution.created_at < stop,
    )
    trend = {
        first + timedelta(days=i): {"succeeded": 0, "failed": 0, "cancelled": 0, "started": 0}
        for i in range(days)
    }
    day = func.date(Execution.created_at)
    succeeded = failed = 0
    for date_value, status, count in db.execute(
        select(day, Execution.status, func.count()).where(*period).group_by(day, Execution.status)
    ):
        bucket = trend[as_date(date_value)]
        bucket["started"] += count
        if status in bucket:
            bucket[status] += count
        succeeded += count if status == RunState.SUCCEEDED else 0
        failed += count if status == RunState.FAILED else 0
    durations = (*period, Execution.started_at.is_not(None), Execution.finished_at.is_not(None))
    duration = extract("epoch", Execution.finished_at - Execution.started_at)
    if db.bind.dialect.name == "postgresql":
        avg, p50, p95 = db.execute(
            select(
                func.avg(duration),
                func.percentile_cont(0.50).within_group(duration),
                func.percentile_cont(0.95).within_group(duration),
            ).where(*durations)
        ).one()
    else:
        values = sorted(
            (finish - begin).total_seconds()
            for begin, finish in db.execute(
                select(Execution.started_at, Execution.finished_at).where(*durations)
            )
        )

        def percentile(p):
            if not values:
                return None
            offset = (len(values) - 1) * p
            lo = int(offset)
            return values[lo] + (values[min(lo + 1, len(values) - 1)] - values[lo]) * (offset - lo)

        avg, p50, p95 = (
            sum(values) / len(values) if values else None,
            percentile(0.5),
            percentile(0.95),
        )
    active_workflows = db.scalar(
        select(func.count(distinct(Workflow.id)))
        .join(
            WorkflowVersion,
            WorkflowVersion.workflow_id == Workflow.id,
        )
        .where(Workflow.workspace_id == workspace, Workflow.deleted_at.is_(None))
    )
    current_tasks = dict(
        db.execute(
            select(TaskExecution.status, func.count())
            .join(
                Execution,
                Execution.id == TaskExecution.execution_id,
            )
            .where(
                Execution.workspace_id == workspace,
                Execution.status.in_(
                    [
                        RunState.PENDING,
                        RunState.RUNNING,
                        RunState.PAUSED,
                    ]
                ),
            )
            .group_by(TaskExecution.status)
        ).all()
    )
    active_workers = db.scalar(
        select(func.count())
        .select_from(WorkerPresence)
        .where(
            WorkerPresence.stopped_at.is_(None),
            WorkerPresence.draining.is_(False),
            WorkerPresence.drain_requested.is_(False),
            WorkerPresence.last_seen_at >= now - timedelta(seconds=config.engine_worker_timeout),
        )
    )
    deliveries = db.execute(
        select(func.count(), func.count().filter(TaskDispatch.attempt > 1))
        .join(TaskExecution, TaskExecution.id == TaskDispatch.task_id)
        .join(Execution, Execution.id == TaskExecution.execution_id)
        .where(*period)
    ).one()
    recent = db.execute(
        select(Execution.id, Workflow.name, Execution.status, Execution.created_at)
        .join(Workflow, Workflow.id == Execution.workflow_id)
        .where(*period)
        .order_by(Execution.created_at.desc(), Execution.id.desc())
        .limit(8)
    )
    return {
        "from": first,
        "through": last,
        "total_workflows": count_visible(db, workspace),
        "active_workflows": active_workflows,
        "success_rate": succeeded / (succeeded + failed) if succeeded + failed else None,
        "failed_executions": failed,
        "duration": {"average": avg, "p50": p50, "p95": p95},
        "running_tasks": current_tasks.get(TaskState.RUNNING, 0),
        "queued_tasks": current_tasks.get(TaskState.READY, 0)
        + current_tasks.get(TaskState.RETRYING, 0),
        "active_workers": active_workers,
        "retries": deliveries[1],
        "retry_frequency": deliveries[1] / deliveries[0] if deliveries[0] else None,
        "trend": [{"date": day, **totals} for day, totals in trend.items()],
        "recent": [dict(row._mapping) for row in recent],
    }
