from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import CurrentUser, Db, WorkspaceAccess, WorkspaceWrite, require_mutation
from app.repositories import accounts
from app.repositories import workflows as workflow_repository
from app.schemas import (
    DashboardView,
    WorkflowCreate,
    WorkflowList,
    WorkflowUpdate,
    WorkflowView,
    WorkspaceView,
)
from app.services import workflows

router = APIRouter(prefix="/workspaces", tags=["Workspaces"])


@router.get("")
def list_workspaces(db: Db, user: CurrentUser) -> list[WorkspaceView]:
    return accounts.identity(db, user).workspaces


@router.get("/{workspace_id}/dashboard")
def dashboard(db: Db, access: WorkspaceAccess) -> DashboardView:
    return workflows.dashboard(db, access.workspace_id)


@router.get("/{workspace_id}/workflows", tags=["Workflows"])
def list_workflows(
    db: Db,
    access: WorkspaceAccess,
    q: Annotated[str, Query(max_length=100)] = "",
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> WorkflowList:
    items, total = workflow_repository.list_page(db, access.workspace_id, offset, limit, q.strip())
    return WorkflowList(
        items=[WorkflowView.model_validate(item) for item in items],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.post(
    "/{workspace_id}/workflows",
    status_code=201,
    tags=["Workflows"],
    dependencies=[Depends(require_mutation)],
)
def create_workflow(payload: WorkflowCreate, db: Db, access: WorkspaceWrite) -> WorkflowView:
    return WorkflowView.model_validate(
        workflows.create(db, access.workspace_id, access.user_id, payload)
    )


@router.get("/{workspace_id}/workflows/{workflow_id}", tags=["Workflows"])
def get_workflow(workflow_id: UUID, db: Db, access: WorkspaceAccess) -> WorkflowView:
    return WorkflowView.model_validate(workflows.get(db, access.workspace_id, workflow_id))


@router.patch(
    "/{workspace_id}/workflows/{workflow_id}",
    tags=["Workflows"],
    dependencies=[Depends(require_mutation)],
)
def update_workflow(
    workflow_id: UUID,
    payload: WorkflowUpdate,
    db: Db,
    access: WorkspaceWrite,
) -> WorkflowView:
    return WorkflowView.model_validate(
        workflows.update(db, access.workspace_id, access.user_id, workflow_id, payload)
    )


@router.delete(
    "/{workspace_id}/workflows/{workflow_id}",
    status_code=204,
    tags=["Workflows"],
    dependencies=[Depends(require_mutation)],
)
def delete_workflow(workflow_id: UUID, db: Db, access: WorkspaceWrite) -> None:
    workflows.remove(db, access.workspace_id, access.user_id, workflow_id)
