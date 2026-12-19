from datetime import timedelta
from typing import Literal

from pydantic import Field, model_validator
from sqlalchemy import func, select, text

from app.core.database import utc_now
from app.core.errors import ApiError
from app.engine.contracts import Contract, Definition
from app.engine.graph import compile_graph
from app.engine.nodes import BUILTINS
from app.engine.states import RunState, TaskState
from app.models import (
    Execution,
    LabExecution,
    LabExperiment,
    TaskDispatch,
    TaskExecution,
    WorkerPresence,
    Workflow,
    WorkflowVersion,
)
from app.services import executions, workflows
from app.services.access import audit

ACTIVE = ("queued", "running")
RUNNING = (RunState.PENDING, RunState.RUNNING, RunState.PAUSED)
ADMISSION_LOCK = 619021038


class ExperimentInput(Contract):
    tasks: Literal[100, 1000, 10000] = 100
    tasks_per_workflow: Literal[20, 50, 100] = 50
    topology: Literal["parallel", "sequential"] = "parallel"
    scenario: Literal["baseline", "network_delay", "failure", "timeout", "retry_exhaustion"] = (
        "baseline"
    )
    delay_ms: int = Field(default=150, ge=20, le=5000)
    deadline_seconds: int = Field(default=300, ge=30, le=1800)
    confirmation: str = Field(default="", max_length=16)

    @model_validator(mode="after")
    def confirm_load(self):
        if self.tasks >= 1000 and self.confirmation != f"RUN {self.tasks}":
            raise ValueError(f"Type RUN {self.tasks} to confirm this workload.")
        return self


def designated(db, settings):
    return (
        settings.lab_enabled
        and db.bind.dialect.name == "postgresql"
        and db.bind.url.database == "flowforge_lab"
    )


def definition(spec: ExperimentInput) -> Definition:
    delay = max(spec.delay_ms, 750) if spec.scenario == "network_delay" else spec.delay_ms
    nodes = [
        {"id": f"sample_{i}", "type": "delay", "config": {"seconds": delay / 1000}, "retries": 2}
        for i in range(spec.tasks_per_workflow)
    ]
    if spec.scenario == "failure":
        nodes[-1] = {
            "id": nodes[-1]["id"],
            "type": "json_transform",
            "config": {"path": "/synthetic_missing"},
        }
    elif spec.scenario in {"timeout", "retry_exhaustion"}:
        nodes[-1].update(
            timeout_seconds=0.05,
            config={"seconds": 0.15},
            retries=2 if spec.scenario == "retry_exhaustion" else 0,
        )
    edges = [
        {
            "source": nodes[i - 1 if spec.topology == "sequential" else 0]["id"],
            "target": nodes[i]["id"],
        }
        for i in range(1, len(nodes))
    ]
    graph = Definition.model_validate({"nodes": nodes, "edges": edges})
    compile_graph(graph, BUILTINS)
    return graph


def start(db, settings, access, spec):
    if spec.tasks > settings.lab_max_tasks:
        raise ApiError(
            422, "lab_capacity", "The requested experiment exceeds this deployment's task limit."
        )
    if not db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": ADMISSION_LOCK}):
        raise ApiError(
            409, "lab_busy", "Another experiment is being coordinated. Try again shortly."
        )
    if db.scalar(select(LabExperiment.id).where(LabExperiment.status.in_(ACTIVE)).limit(1)):
        raise ApiError(409, "lab_busy", "Only one experiment can run at a time on this stack.")

    workflow = Workflow(
        workspace_id=access.workspace_id,
        created_by=access.user_id,
        name="Synthetic lab workload",
        description="Generated for the distributed systems lab.",
    )
    db.add(workflow)
    db.flush()
    db.add(
        WorkflowVersion(
            workflow_id=workflow.id, number=1, definition=definition(spec).model_dump(mode="json")
        )
    )
    experiment = LabExperiment(
        workspace_id=access.workspace_id,
        created_by=access.user_id,
        workflow_id=workflow.id,
        status="queued",
        configuration=spec.model_dump(exclude={"confirmation"}),
        deadline_at=utc_now() + timedelta(seconds=spec.deadline_seconds),
    )
    db.add(experiment)
    db.flush()
    workflows.record(db, workflow, access.user_id, "workflow.created")
    audit(
        db,
        access.workspace_id,
        access.user_id,
        "lab.started",
        experiment.id,
        "Synthetic experiment",
    )
    db.commit()
    return experiment


def runs_of(experiment_id):
    return (
        select(Execution)
        .join(LabExecution, LabExecution.execution_id == Execution.id)
        .where(LabExecution.experiment_id == experiment_id)
    )


def tick(sessions, settings):
    if not settings.lab_enabled:
        return
    with sessions.begin() as db:
        if not designated(db, settings) or not db.scalar(
            text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": ADMISSION_LOCK}
        ):
            return
        experiment = db.scalar(
            select(LabExperiment)
            .where(LabExperiment.status.in_(ACTIVE))
            .order_by(LabExperiment.created_at)
            .limit(1)
            .with_for_update()
        )
        if experiment is None:
            return
        expired = experiment.deadline_at <= utc_now()
        if expired or experiment.cancel_requested_at:
            for run in db.scalars(
                runs_of(experiment.id).where(Execution.status.in_(RUNNING)).limit(8)
            ).all():
                try:
                    executions.cancel(db, experiment.workspace_id, run.id, commit=False)
                except ApiError as exc:
                    if exc.code != "execution_finished":
                        raise
            db.flush()
            if (
                db.scalar(
                    runs_of(experiment.id)
                    .with_only_columns(Execution.id)
                    .where(Execution.status.in_(RUNNING))
                    .limit(1)
                )
                is None
            ):
                finish(
                    experiment,
                    "expired" if expired and not experiment.cancel_requested_at else "cancelled",
                )
            return
        target = experiment.configuration["tasks"] // experiment.configuration["tasks_per_workflow"]
        experiment.status = "running"
        for i in range(experiment.submitted_runs, min(target, experiment.submitted_runs + 4)):
            run, _ = executions.enqueue(
                db,
                experiment.workspace_id,
                experiment.workflow_id,
                experiment.created_by,
                1,
                {},
                f"lab-{experiment.id}-{i}",
                commit=False,
            )
            db.add(LabExecution(execution_id=run.id, experiment_id=experiment.id))
            experiment.submitted_runs += 1
        if experiment.submitted_runs == target:
            db.flush()
            if (
                db.scalar(
                    runs_of(experiment.id)
                    .with_only_columns(Execution.id)
                    .where(Execution.status.in_(RUNNING))
                    .limit(1)
                )
                is None
            ):
                finish(experiment, "completed")


def finish(experiment, status):
    experiment.status = status
    experiment.finished_at = utc_now()


def task_query(experiment_id, *entities):
    return (
        select(*entities)
        .select_from(TaskExecution)
        .join(LabExecution, LabExecution.execution_id == TaskExecution.execution_id)
        .where(LabExecution.experiment_id == experiment_id)
    )


def progress(db, experiment):
    states = dict(
        db.execute(
            task_query(experiment.id, TaskExecution.status, func.count()).group_by(
                TaskExecution.status
            )
        ).all()
    )
    active_worker = db.scalar(
        task_query(experiment.id, WorkerPresence.name)
        .join(TaskDispatch, TaskDispatch.task_id == TaskExecution.id)
        .join(WorkerPresence, WorkerPresence.id == TaskDispatch.worker_id)
        .where(TaskDispatch.claimed_at.is_not(None), TaskDispatch.closed_at.is_(None))
        .order_by(TaskDispatch.claimed_at)
        .limit(1)
    )
    return {"tasks": states, "active_worker": active_worker}


def percentiles(values):
    if not values:
        return None
    values = sorted(values)

    def sample(p):
        point = (len(values) - 1) * p
        index = int(point)
        return round(
            values[index]
            + (values[min(index + 1, len(values) - 1)] - values[index]) * (point - index),
            6,
        )

    return {name: sample(q) for name, q in (("p50", 0.50), ("p95", 0.95), ("p99", 0.99))}


def report(db, experiment):
    runs = db.execute(
        runs_of(experiment.id).with_only_columns(
            Execution.created_at, Execution.finished_at, Execution.status
        )
    ).all()
    attempts = db.execute(
        task_query(
            experiment.id,
            TaskDispatch.task_id,
            TaskDispatch.attempt,
            TaskDispatch.created_at,
            TaskDispatch.claimed_at,
            TaskDispatch.closed_at,
            TaskDispatch.outcome,
        ).join(TaskDispatch, TaskDispatch.task_id == TaskExecution.id)
    ).all()
    states = progress(db, experiment)["tasks"]
    successes = states.get(TaskState.SUCCEEDED, 0)
    failures = states.get(TaskState.FAILED, 0)
    elapsed = (experiment.finished_at - experiment.created_at).total_seconds()
    recovered = {
        task: finished
        for task, attempt, _, _, finished, outcome in attempts
        if attempt > 1 and outcome == "succeeded"
    }
    return {
        "duration_seconds": elapsed,
        "tasks_per_second": successes / elapsed if elapsed > 0 else None,
        "workflows": {
            state.value: sum(status == state for _, _, status in runs)
            for state in (RunState.SUCCEEDED, RunState.FAILED, RunState.CANCELLED)
        },
        "tasks": states,
        "success_rate": successes / (successes + failures) if successes + failures else None,
        "failure_rate": failures / (successes + failures) if successes + failures else None,
        "retry_attempts": sum(attempt > 1 for _, attempt, *_ in attempts),
        "workflow_latency_seconds": percentiles(
            [(ended - created).total_seconds() for created, ended, _ in runs if ended]
        ),
        "queue_wait_seconds": percentiles(
            [
                (claimed - created).total_seconds()
                for _, _, created, claimed, _, _ in attempts
                if claimed
            ]
        ),
        "attempt_duration_seconds": percentiles(
            [
                (ended - claimed).total_seconds()
                for _, _, _, claimed, ended, _ in attempts
                if claimed and ended
            ]
        ),
        "first_recovered_at": min(recovered.values(), default=None),
        "latest_workflow_finished_at": max((ended for _, ended, _ in runs if ended), default=None),
    }
