import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import Field, JsonValue, ValidationError

from app.api.dependencies import Config, Db, WorkspaceAccess, WorkspaceWrite, require_mutation
from app.core.errors import ApiError
from app.core.redaction import clean
from app.core.vault import secret_values
from app.engine.contracts import Contract, Definition, DraftGraph, NodeSpec, Problem, validate_json
from app.engine.executor import execute_attempt
from app.engine.graph import CompiledNode, compile_graph
from app.engine.http import GuardedHttp
from app.engine.nodes import BUILTINS
from app.engine.registry import NodeContext
from app.models import Workflow
from app.repositories import executions as versions
from app.schemas import WorkflowView
from app.services import workflows

router = APIRouter(tags=["Builder"])
WORKFLOW = "/workspaces/{workspace_id}/workflows/{workflow_id}"


class DraftSave(Contract):
    graph: DraftGraph
    revision: int = Field(ge=0)


class TestNode(Contract):
    node: NodeSpec
    values: list[JsonValue] = Field(default_factory=list, max_length=32)
    inputs: dict[str, JsonValue] = Field(default_factory=dict, max_length=64)


def draft_for(db: Db, workflow: Workflow) -> dict:
    if workflow.draft_graph is not None:
        return workflow.draft_graph
    version = versions.version(db, workflow.id, None)
    return version.definition if version else DraftGraph().model_dump(mode="json")


@router.get(f"{WORKFLOW}/draft")
def get_draft(workflow_id: UUID, db: Db, access: WorkspaceAccess, settings: Config) -> DraftSave:
    workflow = workflows.get(db, access.workspace_id, workflow_id)
    graph = workflows.redact_graph(
        draft_for(db, workflow), secret_values(db, access.workspace_id, settings)
    )
    return DraftSave(graph=DraftGraph.model_validate(graph), revision=workflow.draft_revision)


@router.patch(f"{WORKFLOW}/draft", dependencies=[Depends(require_mutation)])
def save_draft(
    workflow_id: UUID, payload: DraftSave, db: Db, access: WorkspaceWrite, settings: Config
) -> DraftSave:
    workflow = workflows.get(db, access.workspace_id, workflow_id, lock=True)
    graph = payload.graph.model_dump(mode="json")
    if workflow.draft_revision != payload.revision:
        raise ApiError(
            409,
            "draft_conflict",
            "A newer draft was saved. Reload before editing the shared draft again.",
        )
    try:
        validate_json(graph)
    except Problem as exc:
        raise ApiError(422, exc.code, exc.message) from exc
    workflows.require_credential_references(graph, secret_values(db, access.workspace_id, settings))
    if workflow.draft_graph != graph:
        workflow.draft_graph = graph
        workflow.draft_revision += 1
    db.commit()
    return DraftSave(graph=payload.graph, revision=workflow.draft_revision)


@router.post(f"{WORKFLOW}/export", dependencies=[Depends(require_mutation)])
def export_draft(
    workflow_id: UUID, graph: DraftGraph, db: Db, access: WorkspaceAccess, settings: Config
):
    workflows.get(db, access.workspace_id, workflow_id)
    return workflows.redact_graph(
        graph.model_dump(mode="json"), secret_values(db, access.workspace_id, settings)
    )


@router.post(f"{WORKFLOW}/duplicate", status_code=201, dependencies=[Depends(require_mutation)])
def duplicate(workflow_id: UUID, db: Db, access: WorkspaceWrite, settings: Config) -> WorkflowView:
    original = workflows.get(db, access.workspace_id, workflow_id)
    copy = Workflow(
        workspace_id=access.workspace_id,
        created_by=access.user_id,
        name=f"{original.name[:93]} (copy)",
        description=original.description,
        draft_graph=workflows.redact_graph(
            draft_for(db, original), secret_values(db, access.workspace_id, settings)
        ),
    )
    db.add(copy)
    db.flush()
    workflows.record(db, copy, access.user_id, "workflow.created")
    db.commit()
    return WorkflowView.model_validate(copy)


@router.post(f"{WORKFLOW}/validate", dependencies=[Depends(require_mutation)])
def validate_graph(workflow_id: UUID, graph: DraftGraph, db: Db, access: WorkspaceAccess):
    workflows.get(db, access.workspace_id, workflow_id)
    if not graph.nodes:
        return {
            "valid": False,
            "issues": [{"code": "empty_graph", "message": "Add at least one node.", "nodes": []}],
        }
    try:
        compile_graph(Definition.model_validate(graph.model_dump(mode="json")), BUILTINS)
    except Problem as exc:
        return {"valid": False, "issues": [{**exc.payload(), "nodes": exc.nodes}]}
    return {"valid": True, "issues": []}


@router.post(f"{WORKFLOW}/test-node", dependencies=[Depends(require_mutation)])
async def test_node(
    workflow_id: UUID, payload: TestNode, db: Db, access: WorkspaceWrite, settings: Config
):
    workflows.get(db, access.workspace_id, workflow_id)
    kind = BUILTINS.get(payload.node.type)
    if kind is None or not kind.enabled or not kind.testable:
        raise ApiError(
            422,
            "test_not_supported",
            "Node testing is limited to local nodes with no external effects.",
        )
    logs: list[dict[str, str]] = []

    async def log(level: str, event: str, message: str):
        logs.append({"level": level, "event": event, "message": message})

    try:
        validate_json(payload.model_dump(mode="json"))
        config = kind.config_schema.model_validate(payload.node.config)
        spec = payload.node.model_copy(
            update={"timeout_seconds": min(payload.node.timeout_seconds, 2.0)}
        )
        async with asyncio.timeout(3):
            output = await execute_attempt(
                CompiledNode(spec, kind, config),
                payload.values,
                NodeContext(payload.inputs, GuardedHttp([]), log),
            )
    except ValidationError as exc:
        raise ApiError(
            422, "invalid_node_config", "The test configuration does not match this node."
        ) from exc
    except TimeoutError as exc:
        raise ApiError(422, "test_timeout", "This test exceeded the local time limit.") from exc
    except Problem as exc:
        raise ApiError(422, exc.code, exc.message) from exc
    return clean(
        {"input_values": payload.values, "output": output, "logs": logs},
        secret_values(db, access.workspace_id, settings),
    )
