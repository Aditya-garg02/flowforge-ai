import logging
import signal
from collections.abc import Callable
from datetime import timedelta
from threading import Event

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.database import build_engine
from app.core.telemetry import configure_logging
from app.distributed.broker import create_celery, send
from app.distributed.probe import pulse, reset
from app.engine.contracts import Problem, workflow_output
from app.engine.executor import Outcome
from app.engine.graph import dependency_values
from app.engine.states import TERMINAL_TASKS, RunState, TaskState
from app.models import Execution, TaskExecution
from app.repositories import distributed as store
from app.repositories import executions as runs
from app.services import approvals, lab, triggers

log = logging.getLogger("flowforge.scheduler")
ACTIVE = (RunState.PENDING, RunState.RUNNING, RunState.PAUSED)


def invalid_checkpoint(db: Session, run: Execution) -> None:
    error = Problem(
        "invalid_checkpoint", "Stored execution state does not match its published graph."
    )
    if run.status == RunState.PENDING:
        runs.begin(run)
    now = store.clock(db)
    for attempt in store.current_attempts(db, run.id).values():
        if not attempt.closed_at:
            store.close_dispatch(attempt, "failed", now, error=error, dead=True)
    runs.finish(db, run, Outcome(RunState.FAILED, error=error))


def reconcile_run(db: Session, run: Execution, settings: Settings) -> None:
    now = store.clock(db)
    attempts = store.current_attempts(db, run.id)
    if run.cancel_requested_at:
        for attempt in attempts.values():
            if not attempt.closed_at:
                store.close_dispatch(attempt, "cancelled", now)
        runs.finish(db, run, Outcome(RunState.CANCELLED))
        return
    graph = store.graph_for(db, run)
    tasks = {item.node_id: item for item in runs.tasks(db, run.id)}
    if run.status == RunState.PENDING:
        runs.begin(run)
        # Phase 2 installations could have queued a definition before recording all its tasks.
        if not tasks:
            tasks = {
                node: TaskExecution(
                    execution_id=run.id, node_id=node, attempt=1, status=TaskState.PENDING
                )
                for node in graph.nodes
            }
            db.add_all(tasks.values())
            db.flush()
    if tasks.keys() != graph.nodes.keys():
        invalid_checkpoint(db, run)
        return
    for node_id, task in tasks.items():
        dispatch = attempts.get(node_id)
        if task.status == TaskState.RUNNING and (
            not dispatch or not dispatch.lease_expires_at or dispatch.lease_expires_at <= now
        ):
            store.fail_attempt(
                db,
                task,
                dispatch,
                graph.nodes[node_id],
                Problem(
                    "lease_expired",
                    "The worker lease expired before the outcome was recorded.",
                    True,
                ),
                settings,
                now,
                expired=True,
            )
    run.reconcile_at = now + timedelta(seconds=1)
    if run.status == RunState.PAUSED:
        return
    outputs = {
        item.node_id: item.output_data
        for item in tasks.values()
        if item.status == TaskState.SUCCEEDED and item.output_data is not None
    }
    for node_id in graph.order:
        task = tasks[node_id]
        node = graph.nodes[node_id]
        match TaskState(task.status):
            case TaskState.RETRYING if not task.retry_due_at or task.retry_due_at <= now:
                task.retry_due_at = None
                runs.move_task(db, task, TaskState.READY)
                store.new_dispatch(db, task, node)
            case TaskState.READY if node_id not in attempts:
                store.new_dispatch(db, task, node)
            case TaskState.PENDING:
                inbound = graph.inbound[node_id]
                kind = node.kind.trigger
                if kind and (node_id != run.trigger_node if run.trigger_node else kind != "manual"):
                    runs.move_task(db, task, TaskState.SKIPPED)
                    continue
                if any(tasks[edge.source].status not in TERMINAL_TASKS for edge in inbound):
                    continue
                inputs = dependency_values(graph, node_id, outputs)
                if inbound and not inputs:
                    runs.move_task(db, task, TaskState.SKIPPED)
                elif node.spec.type == "human_approval":
                    approvals.gate(db, task, node, inputs, run.input_data)
                    if task.status == TaskState.SUCCEEDED:
                        outputs[node_id] = task.output_data
                else:
                    runs.move_task(db, task, TaskState.READY)
                    store.new_dispatch(db, task, node)
    if all(item.status in TERMINAL_TASKS for item in tasks.values()):
        if any(item.status == TaskState.FAILED for item in tasks.values()):
            outcome = Outcome(
                RunState.FAILED, error=Problem("task_failed", "One or more tasks failed.")
            )
        else:
            try:
                outcome = Outcome(
                    RunState.SUCCEEDED, output=workflow_output(graph.definition, outputs)
                )
            except Problem as error:
                outcome = Outcome(RunState.FAILED, error=error)
        runs.finish(db, run, outcome)


def reconcile(sessions: sessionmaker[Session], settings: Settings) -> None:
    with sessions() as db:
        now = store.clock(db)
        due = list(
            db.scalars(
                select(Execution.id)
                .where(Execution.status.in_(ACTIVE), Execution.reconcile_at <= now)
                .order_by(Execution.reconcile_at, Execution.created_at, Execution.id)
                .limit(32),
            )
        )
    for run_id in due:
        with sessions.begin() as db:
            run = db.scalar(
                select(Execution)
                .where(
                    Execution.id == run_id,
                    Execution.status.in_(ACTIVE),
                    Execution.reconcile_at <= now,
                )
                .with_for_update(skip_locked=True)
            )
            if run is None:
                continue
            prior = run.status
            try:
                reconcile_run(db, run, settings)
            except (Problem, ValueError):
                log.error(
                    "Invalid graph checkpoint",
                    extra={"event": "workflow.invalid_checkpoint", "execution_id": str(run.id)},
                )
                invalid_checkpoint(db, run)
            if run.status != prior:
                log.info(
                    "Workflow status changed",
                    extra={
                        "event": "workflow.transition",
                        "execution_id": str(run.id),
                        "request_id": run.correlation_id,
                        "status": str(run.status),
                    },
                )


def relay(sessions: sessionmaker[Session], settings: Settings, publish: Callable) -> None:
    with sessions.begin() as db:
        now = store.clock(db)
        queues = {
            queue for worker in store.live_workers(db, settings, now) for queue in worker.queues
        }
        if not queues:
            return
        for dispatch in store.dispatches_due(db, now, settings, queues):
            try:
                publish(dispatch.id, dispatch.queue, dispatch.priority, dispatch.timeout_seconds)
            except Exception as exc:
                log.warning("Dispatch could not publish (%s)", type(exc).__name__)
                return
            dispatch.published_at = store.clock(db)
            dispatch.publish_count += 1


def main() -> None:
    reset("scheduler")
    settings = Settings()
    database = build_engine(settings.sqlalchemy_url())
    sessions = sessionmaker(database, expire_on_commit=False)
    celery = create_celery(settings)
    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    try:
        while not stop.is_set():
            try:
                reconcile(sessions, settings)
                triggers.tick(sessions)
                relay(sessions, settings, lambda *args: send(celery, *args))
                lab.tick(sessions, settings)
                pulse("scheduler")
            except SQLAlchemyError as exc:
                log.warning("Orchestrator checkpoint unavailable (%s)", type(exc).__name__)
            stop.wait(settings.engine_scheduler_interval_seconds)
    finally:
        database.dispose()
        celery.close()


if __name__ == "__main__":
    configure_logging()
    main()
