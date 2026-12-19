import hmac
import json
import re
from datetime import datetime, timedelta
from secrets import compare_digest
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import ConfigDict, Field, JsonValue
from redis.exceptions import RedisError
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import Config, Db, WorkspaceAccess, WorkspaceWrite, require_mutation
from app.core.errors import ApiError
from app.core.security import digest
from app.core.vault import payload as vault_payload
from app.engine.contracts import Contract, Identifier, Problem, validate_json
from app.engine.library.data import MISSING, pointer
from app.models import Execution, TriggerReceipt, WorkflowTrigger, WorkflowVersion
from app.repositories.distributed import clock
from app.services import executions, triggers, workflows
from app.services.scheduling import ScheduleOptions, WebhookOptions

router = APIRouter(tags=["Triggers"])
WORKFLOW = "/workspaces/{workspace_id}/workflows/{workflow_id}"


class TriggerDeploy(Contract):
    version: int = Field(ge=1)
    node_id: Identifier
    inputs: dict[Identifier, JsonValue] = Field(default_factory=dict, max_length=64)
    schedule: ScheduleOptions | None = None
    webhook: WebhookOptions | None = None


class Enabled(Contract):
    enabled: bool


class TriggerView(Contract):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    node_id: str
    kind: str
    enabled: bool
    interval_seconds: int | None
    next_fire_at: datetime | None
    last_fire_at: datetime | None
    options: dict | None


@router.get(f"{WORKFLOW}/triggers")
def list_triggers(workflow_id: UUID, db: Db, access: WorkspaceAccess):
    workflows.get(db, access.workspace_id, workflow_id)
    rows = db.execute(
        select(WorkflowTrigger, WorkflowVersion.number)
        .join(
            WorkflowVersion,
            WorkflowVersion.id == WorkflowTrigger.version_id,
        )
        .where(
            WorkflowTrigger.workspace_id == access.workspace_id,
            WorkflowTrigger.workflow_id == workflow_id,
        )
        .order_by(WorkflowVersion.number.desc(), WorkflowTrigger.node_id)
        .limit(100)
    )
    return [
        {**TriggerView.model_validate(row).model_dump(), "version": number} for row, number in rows
    ]


@router.post(f"{WORKFLOW}/triggers", status_code=201, dependencies=[Depends(require_mutation)])
def deploy(
    workflow_id: UUID, payload: TriggerDeploy, db: Db, access: WorkspaceWrite, settings: Config
):
    if payload.webhook and payload.webhook.github_signing:
        try:
            configured = vault_payload(
                db, access.workspace_id, payload.webhook.github_signing, settings, "github_signing"
            )
        except Problem:
            configured = None
        if not configured:
            raise ApiError(
                422,
                "webhook_secret_required",
                "Configure the workspace GitHub signing secret before deploying.",
            )
    trigger, token = triggers.deploy(
        db,
        access.workspace_id,
        workflow_id,
        payload.version,
        payload.node_id,
        payload.inputs,
        payload.schedule,
        payload.webhook,
    )
    return {
        **TriggerView.model_validate(trigger).model_dump(),
        "version": payload.version,
        "token": token,
    }


@router.delete(
    f"{WORKFLOW}/triggers/{{trigger_id}}", status_code=204, dependencies=[Depends(require_mutation)]
)
def disable(workflow_id: UUID, trigger_id: UUID, db: Db, access: WorkspaceWrite):
    workflows.get(db, access.workspace_id, workflow_id, lock=True)
    trigger = triggers.scoped(db, access.workspace_id, workflow_id, trigger_id)
    trigger.enabled = False
    trigger.token_hash = None
    trigger.next_fire_at = None
    db.commit()


@router.patch(f"{WORKFLOW}/triggers/{{trigger_id}}", dependencies=[Depends(require_mutation)])
def toggle(workflow_id: UUID, trigger_id: UUID, payload: Enabled, db: Db, access: WorkspaceWrite):
    workflows.get(db, access.workspace_id, workflow_id, lock=True)
    trigger = triggers.scoped(db, access.workspace_id, workflow_id, trigger_id)
    if trigger.kind != "schedule":
        raise ApiError(422, "schedule_required", "Redeploy a webhook to issue a new token.")
    if payload.enabled != trigger.enabled:
        trigger.enabled = payload.enabled
        now = clock(db)
        trigger.next_fire_at = (
            (
                ScheduleOptions.model_validate(trigger.options).next_after(now)
                if trigger.options
                else now + timedelta(seconds=trigger.interval_seconds)
            )
            if payload.enabled
            else None
        )
        db.commit()
    return TriggerView.model_validate(trigger)


@router.post(f"{WORKFLOW}/triggers/preview", dependencies=[Depends(require_mutation)])
def preview_schedule(workflow_id: UUID, payload: ScheduleOptions, db: Db, access: WorkspaceAccess):
    workflows.get(db, access.workspace_id, workflow_id)
    return {"next": payload.preview(clock(db))}


@router.get(f"{WORKFLOW}/triggers/{{trigger_id}}/history")
def history(
    workflow_id: UUID,
    trigger_id: UUID,
    db: Db,
    access: WorkspaceAccess,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
):
    workflows.get(db, access.workspace_id, workflow_id)
    triggers.scoped(db, access.workspace_id, workflow_id, trigger_id, lock=False)
    rows = db.execute(
        select(
            TriggerReceipt.id,
            TriggerReceipt.created_at,
            TriggerReceipt.scheduled_at,
            TriggerReceipt.outcome,
            TriggerReceipt.method,
            TriggerReceipt.execution_id,
            Execution.status,
        )
        .outerjoin(Execution, Execution.id == TriggerReceipt.execution_id)
        .where(TriggerReceipt.trigger_id == trigger_id)
        .order_by(TriggerReceipt.created_at.desc(), TriggerReceipt.id)
        .offset(offset)
        .limit(50)
    )
    return [dict(row._mapping) for row in rows]


@router.get("/webhooks/{trigger_id}", status_code=202)
@router.post("/webhooks/{trigger_id}", status_code=202)
@router.put("/webhooks/{trigger_id}", status_code=202)
@router.patch("/webhooks/{trigger_id}", status_code=202)
@router.delete("/webhooks/{trigger_id}", status_code=202)
async def receive(
    trigger_id: UUID,
    request: Request,
    db: Db,
    settings: Config,
    authorization: Annotated[str | None, Header(max_length=200)] = None,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=128)] = None,
    github_signature: Annotated[
        str | None, Header(alias="X-Hub-Signature-256", max_length=80)
    ] = None,
    github_delivery: Annotated[
        str | None, Header(alias="X-GitHub-Delivery", max_length=128)
    ] = None,
):
    prefix = "Bearer "
    token = (
        authorization[len(prefix) :] if authorization and authorization.startswith(prefix) else ""
    )

    def authorized(item, raw=None):
        if not item or not item.enabled or item.kind != "webhook":
            return False
        alias = (item.options or {}).get("github_signing")
        if not alias:
            return bool(token and compare_digest(item.token_hash or "", digest(token)))
        if not github_signature or not re.fullmatch(r"sha256=[0-9a-f]{64}", github_signature):
            return False
        if raw is None:
            return True
        try:
            secret = vault_payload(db, item.workspace_id, alias, settings, "github_signing")
            signature = (
                "sha256=" + hmac.digest(secret["token"].encode(), raw, "sha256").hex()
                if secret
                else ""
            )
            return compare_digest(signature, github_signature)
        except Problem:
            return False

    def preflight():
        if not authorized(db.get(WorkflowTrigger, trigger_id)):
            raise ApiError(404, "trigger_not_found", "Webhook not found.")
        db.rollback()

    def deliver(data):
        trigger = db.get(WorkflowTrigger, trigger_id)
        if not authorized(trigger):
            raise ApiError(404, "trigger_not_found", "Webhook not found.")
        workflows.get(db, trigger.workspace_id, trigger.workflow_id, lock=True)
        trigger = db.get(WorkflowTrigger, trigger_id, with_for_update=True, populate_existing=True)
        if not authorized(trigger, data):
            raise ApiError(404, "trigger_not_found", "Webhook not found.")
        options = WebhookOptions.model_validate(trigger.options or {})
        if options.method != request.method:
            raise ApiError(
                405,
                "webhook_method",
                "This method is disabled for the webhook.",
                {"Allow": options.method},
            )
        delivery_key = idempotency_key
        if options.github_signing:
            try:
                delivery_key = str(UUID(github_delivery)) if github_delivery else None
            except ValueError:
                delivery_key = None
            if delivery_key is None:
                raise ApiError(422, "webhook_delivery", "Supply a valid X-GitHub-Delivery UUID.")
        try:
            supplied = json.loads(data) if data else {}
            if not isinstance(supplied, dict):
                raise ValueError("Expected an object")
            validate_json(supplied, limit=64 * 1024)
        except (Problem, ValueError, RecursionError) as exc:
            raise ApiError(
                422, "webhook_payload", "Send a JSON object with a valid workflow payload."
            ) from exc

        try:
            key = f"flowforge:webhook:rate:{trigger_id}"
            with request.app.state.redis.pipeline() as pipeline:
                count, _ = pipeline.incr(key).expire(key, 60, nx=True).execute()
        except RedisError as exc:
            raise ApiError(
                503, "webhook_unavailable", "Webhook rate limiting is unavailable."
            ) from exc
        if count > options.rate_limit:
            raise ApiError(
                429,
                "webhook_rate_limit",
                "The webhook rate limit was reached.",
                {"Retry-After": "60"},
            )
        inputs = supplied
        if options.input_mapping:
            query = {key: request.query_params.getlist(key) for key in request.query_params}
            envelope = {"body": supplied, "query": query}
            inputs = {}
            for key, path in options.input_mapping.items():
                value = pointer(envelope, path)
                if value is not MISSING:
                    inputs[key] = value
        version = db.get(WorkflowVersion, trigger.version_id)
        start_key = f"hook:{trigger_id}:{digest(delivery_key)}" if delivery_key else None
        duplicate = start_key and db.scalar(
            select(Execution.id).where(
                Execution.workspace_id == trigger.workspace_id,
                Execution.workflow_id == trigger.workflow_id,
                Execution.start_key == start_key,
            )
        )
        run, _ = executions.enqueue(
            db,
            trigger.workspace_id,
            trigger.workflow_id,
            None,
            version.number,
            inputs,
            start_key,
            trigger_node=trigger.node_id,
            commit=False,
        )
        trigger.last_fire_at = clock(db)
        triggers.record(
            db,
            trigger,
            "duplicate" if duplicate else "queued",
            execution=run.id,
            method=request.method,
        )
        db.commit()
        return {options.id_field: run.id, options.status_field: run.status}

    await run_in_threadpool(preflight)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 64 * 1024:
            raise ApiError(413, "webhook_payload_limit", "Webhook bodies are limited to 64 KiB.")
        data.extend(chunk)
    return await run_in_threadpool(deliver, data)
