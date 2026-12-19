from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import Db, WorkspaceAccess, WorkspaceWrite, require_mutation
from app.core.errors import ApiError
from app.models import Workflow
from app.schemas import Input, Name, WorkflowView
from app.services.access import audit
from app.services.templates import TEMPLATES
from app.services.workflows import record

router = APIRouter(prefix="/workspaces/{workspace_id}/templates", tags=["Templates"])


class Import(Input):
    name: Name | None = None


@router.get("")
def catalog(
    _access: WorkspaceAccess,
    q: Annotated[str, Query(max_length=100)] = "",
    category: Annotated[str, Query(max_length=40)] = "",
):
    return [
        item
        for item in TEMPLATES
        if (not category or item.category == category)
        and q.strip().casefold() in f"{item.name} {item.description} {item.category}".casefold()
    ]


@router.post("/{slug}/import", status_code=201, dependencies=[Depends(require_mutation)])
def import_template(slug: str, payload: Import, db: Db, access: WorkspaceWrite) -> WorkflowView:
    item = next((entry for entry in TEMPLATES if entry.slug == slug), None)
    if item is None:
        raise ApiError(404, "template_not_found", "This template is no longer available.")
    workflow = Workflow(
        workspace_id=access.workspace_id,
        created_by=access.user_id,
        name=payload.name or item.name,
        description=item.description,
        draft_graph=item.graph.model_dump(mode="json"),
    )
    db.add(workflow)
    db.flush()
    record(db, workflow, access.user_id, "workflow.created")
    audit(db, access.workspace_id, access.user_id, "template.imported", workflow.id, item.name)
    db.commit()
    return WorkflowView.model_validate(workflow)
