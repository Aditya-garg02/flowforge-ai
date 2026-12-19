from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field, JsonValue
from sqlalchemy import select

from app.api.dependencies import (
    Config,
    CurrentUser,
    Db,
    WorkspaceAccess,
    WorkspaceOperate,
    WorkspaceWrite,
    require_mutation,
)
from app.core.errors import ApiError
from app.core.redaction import clean, text
from app.core.vault import secret_values
from app.engine.contracts import Contract, Definition, Identifier
from app.engine.nodes import BUILTINS
from app.engine.states import RunState, TaskState
from app.models import Execution, TaskDispatch, WorkerPresence, Workflow, WorkflowVersion
from app.repositories import executions as store
from app.services import executions, workflows

router = APIRouter(tags=["Execution"])
WORKFLOW = "/workspaces/{workspace_id}/workflows/{workflow_id}"
RUN = "/workspaces/{workspace_id}/executions/{run_id}"
Offset = Annotated[int, Query(ge=0, le=1_000_000)]
Limit = Annotated[int, Query(ge=1, le=100)]


class View(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class VersionSummary(View):
    id: UUID
    number: int
    created_at: datetime


class VersionView(VersionSummary):
    definition: Definition


class StartRun(Contract):
    version: int | None = Field(default=None, ge=1)
    inputs: dict[Identifier, JsonValue] = Field(default_factory=dict, max_length=64)


class TaskSummary(View):
    node_id: str
    status: TaskState
    attempt: int
    started_at: datetime | None
    finished_at: datetime | None
    error: dict[str, str] | None
    retry_due_at: datetime | None


class LogView(View):
    id: UUID
    created_at: datetime
    level: str
    event: str
    message: str
    attempt: int


class AttemptView(View):
    id: UUID
    attempt: int
    queue: str
    publish_count: int
    worker_id: UUID | None
    worker_name: str | None = None
    claimed_at: datetime | None
    lease_expires_at: datetime | None
    closed_at: datetime | None
    outcome: str | None
    error: dict[str, str] | None
    dead_lettered_at: datetime | None


class TaskView(TaskSummary):
    output_data: dict[str, JsonValue] | None
    input_values: list[JsonValue] | None
    logs: list[LogView]
    dispatches: list[AttemptView]


class RunSummary(View):
    id: UUID
    workflow_id: UUID
    workflow_version_id: UUID
    version: int
    status: RunState
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    cancel_requested_at: datetime | None
    error: dict[str, str] | None

    @classmethod
    def from_run(cls, run: Execution, number: int):
        return cls(
            id=run.id,
            workflow_id=run.workflow_id,
            workflow_version_id=run.workflow_version_id,
            version=number,
            status=run.status,
            created_at=run.created_at,
            started_at=run.started_at,
            finished_at=run.finished_at,
            cancel_requested_at=run.cancel_requested_at,
            error=run.error,
        )


class RunView(RunSummary):
    input_data: dict[str, JsonValue]
    output_data: dict[str, JsonValue] | None
    tasks: list[TaskSummary]


class WorkspaceRun(RunSummary):
    workflow_name: str


def run_summary(db: Db, run: Execution) -> RunSummary:
    return RunSummary.from_run(run, db.get(WorkflowVersion, run.workflow_version_id).number)


@router.get("/node-types")
def node_types(_user: CurrentUser):
    return [
        {
            "type": name,
            "label": kind.label or name,
            "category": kind.category,
            "description": kind.description,
            "testable": kind.testable and kind.enabled,
            "enabled": kind.enabled,
            "trigger": kind.trigger,
            "branch_mode": "switch"
            if kind.branches
            else "boolean"
            if "matched" in kind.output_schema.model_fields
            else None,
            "queue": kind.queue,
            "config": kind.config_schema.model_json_schema(),
            "inputs": kind.input_schema.model_json_schema(),
            "outputs": kind.output_schema.model_json_schema(),
        }
        for name, kind in BUILTINS.items()
    ]


@router.get(f"{WORKFLOW}/versions")
def list_versions(
    workflow_id: UUID, db: Db, access: WorkspaceAccess, offset: Offset = 0, limit: Limit = 50
) -> list[VersionSummary]:
    workflows.get(db, access.workspace_id, workflow_id)
    return [
        VersionSummary.model_validate(item)
        for item in store.versions(db, workflow_id, offset, limit)
    ]


@router.post(f"{WORKFLOW}/versions", status_code=201, dependencies=[Depends(require_mutation)])
def publish_version(
    workflow_id: UUID, payload: Definition, db: Db, access: WorkspaceWrite, settings: Config
) -> VersionView:
    workflows.get(db, access.workspace_id, workflow_id)
    workflows.require_credential_references(
        payload.model_dump(mode="json"), secret_values(db, access.workspace_id, settings)
    )
    return VersionView.model_validate(
        executions.publish(db, access.workspace_id, workflow_id, payload)
    )


@router.get(f"{WORKFLOW}/versions/{{number}}")
def get_version(
    workflow_id: UUID, number: int, db: Db, access: WorkspaceAccess, settings: Config
) -> VersionView:
    workflows.get(db, access.workspace_id, workflow_id)
    version = VersionView.model_validate(executions.get_version(db, workflow_id, number))
    definition = workflows.redact_graph(
        version.definition.model_dump(mode="json"), secret_values(db, access.workspace_id, settings)
    )
    return version.model_copy(update={"definition": Definition.model_validate(definition)})


@router.get(f"{WORKFLOW}/executions")
def history(
    workflow_id: UUID, db: Db, access: WorkspaceAccess, offset: Offset = 0, limit: Limit = 20
) -> list[RunSummary]:
    workflows.get(db, access.workspace_id, workflow_id)
    return [
        RunSummary.from_run(run, number)
        for run, number in store.history(db, access.workspace_id, workflow_id, offset, limit)
    ]


@router.post(f"{WORKFLOW}/executions", status_code=202, dependencies=[Depends(require_mutation)])
def start(
    workflow_id: UUID,
    payload: StartRun,
    db: Db,
    access: WorkspaceOperate,
    key: Annotated[
        str | None, Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9._:-]{1,128}$")
    ] = None,
) -> RunSummary:
    run, number = executions.enqueue(
        db,
        access.workspace_id,
        workflow_id,
        access.user_id,
        payload.version,
        payload.inputs,
        key,
    )
    return RunSummary.from_run(run, number)


@router.get("/workspaces/{workspace_id}/executions")
def workspace_history(
    db: Db,
    access: WorkspaceAccess,
    status: RunState | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
) -> list[WorkspaceRun]:
    query = (
        select(Execution, WorkflowVersion.number, Workflow.name)
        .join(
            WorkflowVersion,
            Execution.workflow_version_id == WorkflowVersion.id,
        )
        .join(Workflow, Execution.workflow_id == Workflow.id)
        .where(Execution.workspace_id == access.workspace_id)
    )
    if status:
        query = query.where(Execution.status == status)
    return [
        WorkspaceRun(workflow_name=name, **RunSummary.from_run(run, number).model_dump())
        for run, number, name in db.execute(
            query.order_by(Execution.created_at.desc(), Execution.id).offset(offset).limit(limit),
        )
    ]


def execution_view(db, run, secrets):
    return RunView(
        **run_summary(db, run).model_dump(),
        input_data=clean(run.input_data, secrets),
        output_data=clean(run.output_data, secrets),
        tasks=[TaskSummary.model_validate(item) for item in store.tasks(db, run.id)],
    )


@router.get(RUN)
def inspect_run(run_id: UUID, db: Db, access: WorkspaceAccess, settings: Config) -> RunView:
    run = executions.get_run(db, access.workspace_id, run_id)
    return execution_view(db, run, secret_values(db, access.workspace_id, settings))


@router.post(f"{RUN}/cancel", dependencies=[Depends(require_mutation)])
def cancellation(run_id: UUID, db: Db, access: WorkspaceOperate) -> RunSummary:
    return run_summary(db, executions.cancel(db, access.workspace_id, run_id))


@router.post(f"{RUN}/pause", dependencies=[Depends(require_mutation)])
def pause_run(run_id: UUID, db: Db, access: WorkspaceOperate) -> RunSummary:
    return run_summary(db, executions.pause(db, access.workspace_id, run_id))


@router.post(f"{RUN}/resume", dependencies=[Depends(require_mutation)])
def resume_run(run_id: UUID, db: Db, access: WorkspaceOperate) -> RunSummary:
    return run_summary(db, executions.resume(db, access.workspace_id, run_id))


@router.post(f"{RUN}/retry", dependencies=[Depends(require_mutation)])
def retry_run(run_id: UUID, db: Db, access: WorkspaceOperate) -> RunSummary:
    return run_summary(db, executions.retry(db, access.workspace_id, run_id))


@router.post(f"{RUN}/tasks/{{node_id}}/retry", dependencies=[Depends(require_mutation)])
def retry_task(run_id: UUID, node_id: Identifier, db: Db, access: WorkspaceOperate) -> RunSummary:
    return run_summary(db, executions.retry(db, access.workspace_id, run_id, node_id))


@router.get(f"{RUN}/tasks/{{node_id}}")
def inspect_task(
    run_id: UUID, node_id: Identifier, db: Db, access: WorkspaceAccess, settings: Config
) -> TaskView:
    run = executions.get_run(db, access.workspace_id, run_id)
    task = store.task(db, run.id, node_id)
    if task is None:
        raise ApiError(404, "task_not_found", "Task not found.")
    secrets = secret_values(db, access.workspace_id, settings)
    attempts = db.execute(
        select(TaskDispatch, WorkerPresence.name)
        .outerjoin(
            WorkerPresence,
            TaskDispatch.worker_id == WorkerPresence.id,
        )
        .where(TaskDispatch.task_id == task.id)
        .order_by(TaskDispatch.attempt)
    ).all()
    return TaskView(
        **TaskSummary.model_validate(task).model_dump(),
        output_data=clean(task.output_data, secrets),
        input_values=clean(task.input_values, secrets),
        logs=[
            LogView.model_validate(item).model_copy(update={"message": text(item.message, secrets)})
            for item in store.logs(db, task.id)
        ],
        dispatches=[
            AttemptView.model_validate(attempt).model_copy(update={"worker_name": name})
            for attempt, name in attempts
        ],
    )
