from sqlalchemy import select

from app.engine.contracts import Problem
from app.engine.states import TaskState
from app.models import WorkflowApproval
from app.repositories import executions


def gate(db, task, node, inputs, workflow_inputs):
    approval = db.scalar(
        select(WorkflowApproval).where(
            WorkflowApproval.task_id == task.id,
            WorkflowApproval.attempt == task.attempt,
        )
    )
    if approval is None:
        db.add(WorkflowApproval(task_id=task.id, attempt=task.attempt, prompt=node.config.prompt))
        executions.append_log(
            db, task, "info", "approval.requested", "This task is waiting for a workspace decision."
        )
        return
    if approval.approved is None:
        return
    # The scheduler checkpoints the decision while it holds the same run lock as other task changes.
    executions.move_task(db, task, TaskState.READY)
    executions.move_task(db, task, TaskState.RUNNING)
    task.input_values = inputs
    if approval.approved:
        executions.move_task(
            db,
            task,
            TaskState.SUCCEEDED,
            output={"value": inputs[0] if inputs else workflow_inputs},
        )
    else:
        executions.move_task(
            db,
            task,
            TaskState.FAILED,
            error=Problem(
                "approval_denied", "An authorized workspace member denied this operation."
            ),
        )
