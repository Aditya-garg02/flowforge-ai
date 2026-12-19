from datetime import timedelta
from secrets import token_urlsafe
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.errors import ApiError
from app.core.security import digest
from app.engine.contracts import Definition, Problem, validate_input
from app.engine.graph import compile_graph
from app.engine.nodes import BUILTINS
from app.engine.states import RunState
from app.models import Execution, TriggerReceipt, Workflow, WorkflowTrigger, WorkflowVersion
from app.repositories.distributed import clock
from app.services import executions, workflows
from app.services.scheduling import ScheduleOptions, WebhookOptions


def deploy(
    db: Session,
    workspace: UUID,
    workflow: UUID,
    version_num: int,
    node_id: str,
    inputs: dict,
    schedule_options: ScheduleOptions | None = None,
    webhook_options: WebhookOptions | None = None,
):
    workflows.get(db, workspace, workflow, lock=True)
    version = executions.get_version(db, workflow, version_num)
    definition = Definition.model_validate(version.definition)
    node = compile_graph(definition, BUILTINS).nodes.get(node_id)
    if not node or node.kind.trigger not in {"webhook", "schedule"}:
        raise ApiError(
            422, "trigger_mismatch", "Select a webhook or schedule node in that version."
        )
    schedule = node.kind.trigger == "schedule"
    if schedule and webhook_options or not schedule and schedule_options:
        raise ApiError(422, "trigger_options", "Choose options for the selected trigger kind.")
    if schedule:
        try:
            validate_input(definition, inputs)
        except Problem as exc:
            raise ApiError(422, exc.code, exc.message) from exc
    elif inputs:
        raise ApiError(422, "webhook_inputs", "Webhook inputs are supplied by the request body.")
    trigger = db.scalar(
        select(WorkflowTrigger)
        .where(
            WorkflowTrigger.version_id == version.id,
            WorkflowTrigger.node_id == node_id,
        )
        .with_for_update()
    )
    if trigger is None:
        trigger = WorkflowTrigger(
            workspace_id=workspace,
            workflow_id=workflow,
            version_id=version.id,
            node_id=node_id,
            kind=node.kind.trigger,
        )
        db.add(trigger)
    token = (
        None
        if schedule or (webhook_options and webhook_options.github_signing)
        else token_urlsafe(32)
    )
    trigger.enabled = True
    trigger.inputs = inputs
    options = schedule_options or webhook_options
    trigger.options = options.model_dump(mode="json") if options else None
    trigger.token_hash = digest(token) if token else None
    trigger.interval_seconds = node.config.interval_seconds if schedule else None
    now = clock(db)
    trigger.next_fire_at = (
        schedule_options.next_after(now)
        if schedule_options
        else now + timedelta(seconds=trigger.interval_seconds)
        if schedule
        else None
    )
    db.commit()
    return trigger, token


def scoped(
    db: Session, workspace: UUID, workflow: UUID, trigger_id: UUID, *, lock: bool = True
) -> WorkflowTrigger:
    query = select(WorkflowTrigger).where(
        WorkflowTrigger.id == trigger_id,
        WorkflowTrigger.workspace_id == workspace,
        WorkflowTrigger.workflow_id == workflow,
    )
    item = db.scalar(query.with_for_update() if lock else query)
    if item is None:
        raise ApiError(404, "trigger_not_found", "Trigger not found.")
    return item


def record(
    db, trigger, outcome, *, execution=None, occurrence=None, scheduled_at=None, method=None
):
    db.add(
        TriggerReceipt(
            trigger_id=trigger.id,
            execution_id=execution,
            outcome=outcome,
            occurrence_key=occurrence,
            scheduled_at=scheduled_at,
            method=method,
        )
    )


def tick(sessions: sessionmaker) -> None:
    with sessions.begin() as db:
        now = clock(db)
        selected = db.execute(
            select(WorkflowTrigger.id, WorkflowTrigger.workflow_id)
            .where(
                WorkflowTrigger.kind == "schedule",
                WorkflowTrigger.enabled.is_(True),
                WorkflowTrigger.next_fire_at <= now,
            )
            .order_by(WorkflowTrigger.next_fire_at)
            .limit(1)
        ).first()
        if selected is None:
            return
        db.scalar(select(Workflow.id).where(Workflow.id == selected.workflow_id).with_for_update())
        due = db.get(WorkflowTrigger, selected.id, with_for_update=True)
        if due is None or not due.enabled or due.next_fire_at is None or due.next_fire_at > now:
            return
        version = db.get(WorkflowVersion, due.version_id)
        scheduled = due.next_fire_at
        options = ScheduleOptions.model_validate(due.options) if due.options else None
        occurrence = f"schedule:{int(scheduled.timestamp())}"
        # All mutations and enqueues for this workflow take the same parent lock first.
        if options:
            floor = now - timedelta(hours=24)
            due.next_fire_at = options.next_after(
                max(scheduled, floor) if options.missed == "catch_up" else now
            )
        else:
            interval = timedelta(seconds=due.interval_seconds)
            due.next_fire_at += interval * ((now - scheduled) // interval + 1)
        if db.scalar(
            select(TriggerReceipt.id).where(
                TriggerReceipt.trigger_id == due.id,
                TriggerReceipt.occurrence_key == occurrence,
            )
        ):
            return
        if options and (
            options.missed == "skip"
            and now - scheduled > timedelta(seconds=30)
            or options.missed == "catch_up"
            and scheduled < floor
        ):
            record(db, due, "missed", occurrence=occurrence, scheduled_at=scheduled)
            return
        if (
            options
            and options.overlap == "skip"
            and db.scalar(
                select(Execution.id)
                .where(
                    Execution.workspace_id == due.workspace_id,
                    Execution.workflow_id == due.workflow_id,
                    Execution.status.in_([RunState.PENDING, RunState.RUNNING, RunState.PAUSED]),
                )
                .limit(1)
            )
        ):
            record(db, due, "overlap", occurrence=occurrence, scheduled_at=scheduled)
            return
        try:
            run, _ = executions.enqueue(
                db,
                due.workspace_id,
                due.workflow_id,
                None,
                version.number,
                due.inputs,
                f"schedule:{due.id}:{int(scheduled.timestamp())}",
                trigger_node=due.node_id,
                commit=False,
            )
        except ApiError:
            due.enabled = False
            due.next_fire_at = None
            record(db, due, "rejected", occurrence=occurrence, scheduled_at=scheduled)
            return
        due.last_fire_at = now
        record(db, due, "queued", execution=run.id, occurrence=occurrence, scheduled_at=scheduled)
