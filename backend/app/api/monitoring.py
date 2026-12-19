import asyncio
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import Config, Db, WorkspaceAccess
from app.api.executions import execution_view
from app.core.errors import ApiError
from app.core.redaction import text
from app.core.security import digest
from app.core.vault import secret_values
from app.models import TaskDispatch, TaskExecution, TaskLog, WorkerPresence
from app.repositories import accounts, executions
from app.repositories.distributed import clock
from app.services.executions import get_run

router = APIRouter(tags=["Monitoring"])
RUN = "/workspaces/{workspace_id}/executions/{run_id}"


def summary(db, access, run_id, settings):
    execution = get_run(db, access.workspace_id, run_id)
    secrets = secret_values(db, access.workspace_id, settings)
    run = execution_view(db, execution, secrets)
    attempts = db.execute(
        select(TaskDispatch, TaskExecution.node_id, WorkerPresence.name)
        .join(TaskExecution, TaskExecution.id == TaskDispatch.task_id)
        .outerjoin(WorkerPresence, WorkerPresence.id == TaskDispatch.worker_id)
        .where(TaskExecution.execution_id == run_id)
        .order_by(TaskDispatch.created_at.desc(), TaskDispatch.id)
        .limit(600)
    )
    logs = db.execute(
        select(TaskLog, TaskExecution.node_id)
        .join(TaskExecution, TaskExecution.id == TaskLog.task_execution_id)
        .where(TaskExecution.execution_id == run_id)
        .order_by(*(column.desc() for column in executions.log_order()))
        .limit(150)
    ).all()
    tasks = executions.tasks(db, run_id)
    return {
        "run": run,
        "retries": {item.node_id: item.retries_used for item in tasks},
        "attempts": [
            {
                "id": attempt.id,
                "node_id": node_id,
                "attempt": attempt.attempt,
                "worker_name": worker,
                "queue": attempt.queue,
                "claimed_at": attempt.claimed_at,
                "closed_at": attempt.closed_at,
                "outcome": attempt.outcome,
            }
            for attempt, node_id, worker in attempts
        ],
        "logs": [
            {
                "id": log.id,
                "node_id": node_id,
                "created_at": log.created_at,
                "attempt": log.attempt,
                "level": log.level,
                "event": log.event,
                "message": text(log.message, secrets),
            }
            for log, node_id in reversed(logs)
        ],
    }


@router.get(f"{RUN}/monitor")
def resync(run_id: UUID, db: Db, access: WorkspaceAccess, settings: Config):
    return {**summary(db, access, run_id, settings), "server_time": clock(db)}


@router.websocket(f"{RUN}/stream")
async def stream(socket: WebSocket, workspace_id: UUID, run_id: UUID):
    config = socket.app.state.settings
    token = socket.cookies.get(config.cookie_name)
    if socket.headers.get("origin") not in config.trusted_origins or not token or len(token) != 43:
        await socket.close(1008)
        return
    slots = socket.app.state.stream_slots
    if slots.locked():
        await socket.close(1013)
        return
    token_digest = digest(token)

    def refresh():
        with socket.app.state.sessions() as db:
            user = accounts.session_user(db, token_digest)
            access = accounts.membership(db, workspace_id, user.id) if user else None
            if access is None:
                raise ApiError(404, "workspace_not_found", "Workspace not found.")
            return jsonable_encoder(summary(db, access, run_id, config)), clock(db).isoformat()

    async with slots:
        try:
            data, timestamp = await run_in_threadpool(refresh)
            await socket.accept()
            sequence = 1
            await asyncio.wait_for(
                socket.send_json({"sequence": sequence, "server_time": timestamp, **data}), 5
            )
            while True:
                try:
                    message = await asyncio.wait_for(socket.receive(), timeout=1)
                    if message["type"] == "websocket.disconnect":
                        return
                    await socket.close(1008)
                    return
                except TimeoutError:
                    pass
                current, timestamp = await run_in_threadpool(refresh)
                sequence += 1
                update = current if current != data else {}
                await asyncio.wait_for(
                    socket.send_json({"sequence": sequence, "server_time": timestamp, **update}), 5
                )
                data = current
        except ApiError:
            await socket.close(1008)
        except WebSocketDisconnect:
            return
        except TimeoutError:
            await socket.close(1013)
