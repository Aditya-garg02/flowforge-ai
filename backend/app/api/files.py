from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import Db, WorkspaceAccess, WorkspaceWrite, require_mutation
from app.core.errors import ApiError
from app.engine.contracts import Problem
from app.models import WorkspaceFile
from app.repositories import accounts
from app.services.workspace_files import FILE_LIMIT, find, prepare, store

router = APIRouter(prefix="/workspaces/{workspace_id}/files", tags=["Workspace files"])


@router.get("")
def list_files(db: Db, access: WorkspaceAccess):
    rows = db.execute(
        select(WorkspaceFile.id, WorkspaceFile.name, WorkspaceFile.size, WorkspaceFile.created_at)
        .where(WorkspaceFile.workspace_id == access.workspace_id)
        .order_by(WorkspaceFile.created_at.desc())
        .limit(100)
    ).all()
    return [dict(row._mapping) for row in rows]


@router.post("", status_code=201, dependencies=[Depends(require_mutation)])
async def upload(name: str, request: Request, db: Db, access: WorkspaceWrite):
    workspace, actor = access.workspace_id, access.user_id
    await run_in_threadpool(db.rollback)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > FILE_LIMIT:
            raise ApiError(413, "file_size", "Files are limited to 5 MiB.")
        body.extend(chunk)

    def save():
        membership = accounts.membership(db, workspace, actor)
        if membership is None or membership.role not in {"owner", "admin", "editor"}:
            raise ApiError(
                403,
                "upload_access_revoked",
                "This account can no longer upload files to this workspace.",
            )
        try:
            data = prepare(name, bytes(body))
            store(db, workspace, [data])
        except Problem as exc:
            raise ApiError(422, exc.code, exc.message) from exc
        db.commit()
        return {"id": data.id, "name": data.name, "size": len(data.content)}

    return await run_in_threadpool(save)


@router.get("/{file_id}")
def download(file_id: UUID, db: Db, access: WorkspaceAccess):
    file = find(db, access.workspace_id, file_id)
    if file is None:
        raise ApiError(404, "file_not_found", "Workspace file not found.")
    return Response(
        file.content,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(file.name, safe='')}",
        },
    )
