import json
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.core.telemetry import request_id, traceparent
from app.engine.contracts import Definition, Problem, validate_input
from app.engine.executor import Outcome
from app.engine.graph import compile_graph
from app.engine.nodes import BUILTINS
from app.engine.states import TERMINAL_TASKS, RunState, TaskState, check_run
from app.models import Execution, TaskDispatch, TaskExecution, WorkflowVersion
from app.repositories import distributed as dispatches
from app.repositories import executions as store
from app.services import workflows


def publish(
    db: Session, workspace: UUID, workflow: UUID, definition: Definition
) -> WorkflowVersion:
    workflows.get(db, workspace, workflow, lock=True)
    try:
        compile_graph(definition, BUILTINS)
    except Problem as exc:
        raise ApiError(422, exc.code, exc.message) from exc
    version = WorkflowVersion(
        workflow_id=workflow,
        number=store.next_version(db, workflow),
        definition=definition.model_dump(mode="json"),
    )
    db.add(version)
    db.commit()
    return version


def get_version(db: Session, workflow: UUID, number: int | None) -> WorkflowVersion:
    version = store.version(db, workflow, number)
    if version is None:
        raise ApiError(404, "version_not_found", "Workflow version not found.")
    return version


def enqueue(
    db: Session,
    workspace: UUID,
    workflow: UUID,
    actor: UUID | None,
    number: int | None,
    inputs: dict[str, JsonValue],
    start_key: str | None = None,
    *,
    trigger_node: str | None = None,
    commit: bool = True,
) -> tuple[Execution, int]:
    workflows.get(db, workspace, workflow, lock=True)
    if start_key:
        existing = db.scalar(
            select(Execution).where(
                Execution.workspace_id == workspace,
                Execution.workflow_id == workflow,
                Execution.start_key == start_key,
            )
        )
        if existing:
            previous = db.get(WorkflowVersion, existing.workflow_version_id).number
            if (
                existing.trigger_node != trigger_node
                or (number is not None and previous != number)
                or json.dumps(existing.input_data, sort_keys=True)
                != json.dumps(inputs, sort_keys=True)
            ):
                raise ApiError(
                    409,
                    "idempotency_conflict",
                    "This idempotency key belongs to a different execution request.",
                )
            return existing, previous
    version = get_version(db, workflow, number)
    definition = Definition.model_validate(version.definition)
    try:
        graph = compile_graph(definition, BUILTINS)
        validate_input(definition, inputs)
        if trigger_node is not None:
            selected = graph.nodes.get(trigger_node)
            if selected is None or selected.kind.trigger not in {"webhook", "schedule"}:
                raise Problem("trigger_mismatch", "The trigger does not belong to this version.")
        elif not any(
            node.kind.trigger in {"manual", None}
            for key, node in graph.nodes.items()
            if not graph.inbound[key]
        ):
            raise Problem(
                "trigger_required", "This version starts from a deployed webhook or schedule."
            )
    except Problem as exc:
        raise ApiError(422, exc.code, exc.message) from exc
    run = Execution(
        workspace_id=workspace,
        workflow_id=workflow,
        workflow_version_id=version.id,
        requested_by=actor,
        status=RunState.PENDING,
        input_data=inputs,
        start_key=start_key,
        correlation_id=request_id.get(),
        traceparent=traceparent(),
        trigger_node=trigger_node,
    )
    db.add(run)
    db.flush()
    db.add_all(
        [
            TaskExecution(execution_id=run.id, node_id=node.id, status=TaskState.PENDING, attempt=1)
            for node in definition.nodes
        ]
    )
    if commit:
        db.commit()
    return run, version.number


def get_run(db: Session, workspace: UUID, run_id: UUID, *, lock: bool = False) -> Execution:
    run = store.scoped_run(db, workspace, run_id, lock=lock)
    if run is None:
        raise ApiError(404, "execution_not_found", "Execution not found.")
    return run


def cancel(db: Session, workspace: UUID, run_id: UUID, *, commit: bool = True) -> Execution:
    run = get_run(db, workspace, run_id, lock=True)
    if run.status == RunState.CANCELLED:
        return run
    if run.status not in {RunState.PENDING, RunState.RUNNING, RunState.PAUSED}:
        raise ApiError(409, "execution_finished", "This execution has already finished.")
    now = dispatches.clock(db)
    run.cancel_requested_at = run.cancel_requested_at or now
    for attempt in dispatches.current_attempts(db, run.id).values():
        if not attempt.closed_at:
            dispatches.close_dispatch(attempt, "cancelled", now)
    store.finish(db, run, Outcome(RunState.CANCELLED))
    if commit:
        db.commit()
    return run


def pause(db: Session, workspace: UUID, run_id: UUID) -> Execution:
    run = get_run(db, workspace, run_id, lock=True)
    if run.status == RunState.PAUSED:
        return run
    if run.status not in {RunState.PENDING, RunState.RUNNING}:
        raise ApiError(409, "execution_finished", "Only an active execution can be paused.")
    check_run(RunState(run.status), RunState.PAUSED)
    run.status = RunState.PAUSED
    run.reconcile_at = dispatches.clock(db)
    db.commit()
    return run


def resume(db: Session, workspace: UUID, run_id: UUID) -> Execution:
    run = get_run(db, workspace, run_id, lock=True)
    if run.status != RunState.PAUSED:
        raise ApiError(409, "execution_not_paused", "Only a paused execution can resume.")
    state = RunState.RUNNING if run.started_at else RunState.PENDING
    check_run(RunState(run.status), state)
    run.status = state
    run.reconcile_at = dispatches.clock(db)
    # While paused, the broker may have delivered and acknowledged these unclaimed messages.
    db.execute(
        update(TaskDispatch)
        .where(
            TaskDispatch.task_id.in_(
                select(TaskExecution.id).where(TaskExecution.execution_id == run.id)
            ),
            TaskDispatch.claimed_at.is_(None),
            TaskDispatch.closed_at.is_(None),
        )
        .values(published_at=None)
    )
    db.commit()
    return run


def retry(db: Session, workspace: UUID, run_id: UUID, node_id: str | None = None) -> Execution:
    run = get_run(db, workspace, run_id, lock=True)
    if run.status != RunState.FAILED:
        raise ApiError(409, "execution_not_failed", "Only a failed execution can be retried.")
    graph = dispatches.graph_for(db, run)
    tasks = {item.node_id: item for item in store.tasks(db, run.id)}
    roots = {
        key
        for key, task in tasks.items()
        if task.status == TaskState.FAILED and (node_id is None or key == node_id)
    }
    if not roots:
        raise ApiError(409, "no_failed_tasks", "There are no eligible failed tasks to restart.")
    affected = set(roots)
    pending = list(roots)
    while pending:
        for edge in graph.outbound[pending.pop()]:
            if edge.target not in affected:
                affected.add(edge.target)
                pending.append(edge.target)
    # Replaying a descendant can repeat its external effects, even if it previously succeeded.
    for key in graph.order:
        if key not in affected:
            continue
        item = tasks[key]
        node = graph.nodes[key]
        if not node.kind.replay_safe(node.config) and item.started_at is not None:
            raise ApiError(
                409,
                "unsafe_replay",
                f"Task '{key}' may already have performed a non-idempotent operation.",
            )
        if item.status not in TERMINAL_TASKS:
            raise ApiError(409, "invalid_checkpoint", "The failed execution has unfinished tasks.")
    for key in graph.order:
        if key not in affected:
            continue
        item = tasks[key]
        # Explicit repair resets terminal nodes and increments their token generation.
        item.status = TaskState.PENDING
        item.attempt += 1
        item.retries_used = 0
        item.retry_due_at = item.started_at = item.finished_at = None
        item.error = item.output_data = None
        item.input_values = None
        store.append_log(
            db,
            item,
            "info",
            "task.reopened",
            "The failed section was restarted from its checkpoints.",
        )
    run.status = RunState.RUNNING
    run.reconcile_at = dispatches.clock(db)
    run.finished_at = run.error = None
    db.commit()
    return run
