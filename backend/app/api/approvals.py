from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.api.dependencies import Db, WorkspaceAccess, WorkspaceOperate, require_mutation
from app.core.errors import ApiError
from app.engine.states import RunState, TaskState
from app.models import TaskExecution, WorkflowApproval
from app.repositories.distributed import clock
from app.schemas import Input
from app.services import executions
from app.services.access import audit

router = APIRouter(tags=["Workflow approvals"])
PATH = "/workspaces/{workspace_id}/executions/{run_id}/approvals"


class Decision(Input):
    approved: bool


def view(item, task, run):
    pending = (
        item.approved is None
        and task.attempt == item.attempt
        and task.status == TaskState.PENDING
        and run.status
        in {
            RunState.RUNNING,
            RunState.PAUSED,
        }
    )
    return {
        "id": item.id,
        "node_id": task.node_id,
        "attempt": item.attempt,
        "prompt": item.prompt,
        "status": "pending"
        if pending
        else "approved"
        if item.approved is True
        else "denied"
        if item.approved is False
        else "closed",
        "created_at": item.created_at,
        "decided_at": item.decided_at,
    }


@router.get(PATH)
def approvals(run_id: UUID, db: Db, access: WorkspaceAccess):
    run = executions.get_run(db, access.workspace_id, run_id)
    rows = db.execute(
        select(WorkflowApproval, TaskExecution)
        .join(TaskExecution, TaskExecution.id == WorkflowApproval.task_id)
        .where(TaskExecution.execution_id == run.id)
        .order_by(WorkflowApproval.created_at.desc())
        .limit(200)
    )
    return [view(item, task, run) for item, task in rows]


@router.post(f"{PATH}/{{approval_id}}", dependencies=[Depends(require_mutation)])
def decide(run_id: UUID, approval_id: UUID, decision: Decision, db: Db, access: WorkspaceOperate):
    if access.role not in {"owner", "admin", "operator"}:
        raise ApiError(
            403, "approval_role_required", "An owner, admin, or operator must decide this approval."
        )
    run = executions.get_run(db, access.workspace_id, run_id, lock=True)
    row = db.execute(
        select(WorkflowApproval, TaskExecution)
        .join(TaskExecution, TaskExecution.id == WorkflowApproval.task_id)
        .where(TaskExecution.execution_id == run.id, WorkflowApproval.id == approval_id)
    ).one_or_none()
    if row is None:
        raise ApiError(404, "approval_not_found", "Approval not found.")
    item, task = row
    if view(item, task, run)["status"] != "pending" or run.cancel_requested_at:
        raise ApiError(409, "approval_closed", "This approval is no longer pending.")
    item.approved, item.decided_by = decision.approved, access.user_id
    item.decided_at = run.reconcile_at = clock(db)
    audit(
        db,
        access.workspace_id,
        access.user_id,
        "approval.approved" if decision.approved else "approval.denied",
        item.id,
        task.node_id,
    )
    db.commit()
    return view(item, task, run)
