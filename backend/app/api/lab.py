from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.api.dependencies import Config, Db, WorkspaceAdmin, require_mutation
from app.core.database import utc_now
from app.core.errors import ApiError
from app.models import LabExperiment, LabOperator
from app.services import lab
from app.services.access import audit

router = APIRouter(prefix="/workspaces/{workspace_id}/lab", tags=["Distributed systems lab"])
MUTATE = [Depends(require_mutation)]


def authorized(db: Db, access: WorkspaceAdmin, settings: Config):
    if not lab.designated(db, settings):
        raise ApiError(
            404, "lab_disabled", "The testing lab is available on a designated lab stack."
        )
    if db.get(LabOperator, access.user_id) is None:
        raise ApiError(403, "lab_operator_required", "This account lacks a lab operator grant.")
    return access


LabAccess = Annotated[WorkspaceAdmin, Depends(authorized)]


def find(db, access, experiment_id, *, lock=False):
    query = select(LabExperiment).where(
        LabExperiment.workspace_id == access.workspace_id, LabExperiment.id == experiment_id
    )
    experiment = db.scalar(query.with_for_update() if lock else query)
    if experiment is None:
        raise ApiError(
            404, "experiment_not_found", "The experiment does not belong to this workspace."
        )
    return experiment


def view(item):
    return {
        "id": item.id,
        "status": item.status,
        "configuration": item.configuration,
        "created_at": item.created_at,
        "finished_at": item.finished_at,
        "submitted_runs": item.submitted_runs,
        "deadline_at": item.deadline_at,
        "cancel_requested": item.cancel_requested_at is not None,
    }


@router.get("")
def experiments(db: Db, access: LabAccess, settings: Config):
    items = db.scalars(
        select(LabExperiment)
        .where(LabExperiment.workspace_id == access.workspace_id)
        .order_by(LabExperiment.created_at.desc())
        .limit(30)
    )
    return {"max_tasks": settings.lab_max_tasks, "items": [view(item) for item in items]}


@router.post("", status_code=202, dependencies=MUTATE)
def create(payload: lab.ExperimentInput, db: Db, access: LabAccess, settings: Config):
    return view(lab.start(db, settings, access, payload))


@router.get("/{experiment_id}")
def detail(experiment_id: UUID, db: Db, access: LabAccess):
    item = find(db, access, experiment_id)
    return {**view(item), **lab.progress(db, item)}


@router.get("/{experiment_id}/report")
def measurements(experiment_id: UUID, db: Db, access: LabAccess):
    item = find(db, access, experiment_id)
    if item.status in lab.ACTIVE:
        raise ApiError(
            409,
            "experiment_running",
            "Wait for the experiment to finish to retrieve its measurements.",
        )
    return lab.report(db, item)


@router.post("/{experiment_id}/cancel", status_code=202, dependencies=MUTATE)
def cancel(experiment_id: UUID, db: Db, access: LabAccess):
    item = find(db, access, experiment_id, lock=True)
    if item.status in lab.ACTIVE and not item.cancel_requested_at:
        item.cancel_requested_at = utc_now()
        audit(
            db,
            access.workspace_id,
            access.user_id,
            "lab.cancel_requested",
            item.id,
            "Synthetic experiment",
        )
        db.commit()
    return view(item)
