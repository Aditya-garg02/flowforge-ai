import asyncio
from uuid import uuid4

from fastapi import APIRouter, Depends, Request
from pydantic import Field, JsonValue
from redis.exceptions import RedisError
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import Config, Db, WorkspaceAccess, WorkspaceAdmin, require_mutation
from app.core.database import utc_now
from app.core.errors import ApiError
from app.core.vault import Vault, find
from app.engine.contracts import Contract, Identifier, Problem
from app.engine.http import GuardedHttp
from app.engine.library.connections import DatabaseCredential, WebhookCredential
from app.engine.library.integrations import (
    CATALOG,
    GoogleConnection,
    HttpConnection,
    TokenConnection,
)
from app.models import VaultEntry, Workspace
from app.services import connections
from app.services.access import audit

router = APIRouter(prefix="/workspaces/{workspace_id}/connections", tags=["Integration Centre"])
MUTATE = [Depends(require_mutation)]


class Create(Contract):
    alias: Identifier
    kind: Identifier
    configuration: dict[str, JsonValue] = Field(max_length=40)


class Rotate(Contract):
    revision: int = Field(ge=1)
    configuration: dict[str, JsonValue] | None = Field(default=None, max_length=40)


def public(entry):
    return {
        "id": entry.id,
        "alias": entry.alias,
        "kind": entry.kind,
        "revision": entry.revision,
        "configured": entry.revoked_at is None,
        "created_at": entry.created_at,
        "rotated_at": entry.rotated_at,
        "checked_at": entry.checked_at,
        "check_status": entry.check_status,
    }


def schema(item):
    kind = item.kind
    shape = (
        DatabaseCredential
        if kind in {"postgres", "mysql"}
        else WebhookCredential
        if kind in {"slack", "discord"}
        else GoogleConnection
        if kind in {"gmail", "google_sheets"}
        else TokenConnection
        if kind in {"github", "github_signing", "slack_bot"}
        else HttpConnection
    )
    data = shape.model_json_schema()
    fields = data["properties"]
    if shape is GoogleConnection and kind != "google_sheets":
        fields.pop("spreadsheet_id", None)
    if shape is HttpConnection:
        extras = {
            "rest": "check_path",
            "openai": "models",
            "ollama": "models",
            "modelforge": "deployment_id",
        }
        fields = {
            key: value
            for key, value in fields.items()
            if key in {"base_url", "token", extras.get(kind)}
        }
    fields.pop("kind", None)
    extra_required = {
        "openai": ["token", "models"],
        "ollama": ["models"],
        "modelforge": ["token", "deployment_id"],
        "commerceiq": ["token"],
        "google_sheets": ["spreadsheet_id"],
    }
    return {
        "properties": fields,
        "required": [field for field in data.get("required", []) if field != "kind"]
        + extra_required.get(kind, []),
    }


def map_error(exc):
    return ApiError(503 if exc.code == "vault_unavailable" else 422, exc.code, exc.message)


@router.get("")
def list_connections(db: Db, access: WorkspaceAccess, settings: Config):
    rows = db.scalars(
        select(VaultEntry)
        .where(VaultEntry.workspace_id == access.workspace_id)
        .order_by(VaultEntry.alias)
    ).all()
    return {
        "vault_available": Vault(settings).available,
        "catalog": [{**item.__dict__, "schema": schema(item)} for item in CATALOG],
        "connections": [public(row) for row in rows],
    }


@router.post("", status_code=201, dependencies=MUTATE)
def create(payload: Create, db: Db, access: WorkspaceAdmin, settings: Config):
    db.get(Workspace, access.workspace_id, with_for_update=True)
    if find(db, access.workspace_id, payload.alias):
        raise ApiError(
            409, "credential_exists", "This alias already exists. Rotate the connection instead."
        )
    row = VaultEntry(
        id=uuid4(),
        workspace_id=access.workspace_id,
        alias=payload.alias,
        kind=payload.kind,
        revision=1,
    )
    data = {**payload.configuration, "kind": payload.kind}
    try:
        connections.binding(data, settings)
        Vault(settings).seal(row, data)
    except Problem as exc:
        raise map_error(exc) from exc
    db.add(row)
    audit(db, access.workspace_id, access.user_id, "credential.created", row.id, row.alias)
    db.commit()
    return public(row)


def entry_for(db, access, alias, *, lock=False):
    row = find(db, access.workspace_id, alias, lock=lock)
    if row is None:
        raise ApiError(404, "credential_not_found", "Connection not found in this workspace.")
    return row


@router.patch("/{alias}", dependencies=MUTATE)
def rotate(alias: str, payload: Rotate, db: Db, access: WorkspaceAdmin, settings: Config):
    row = entry_for(db, access, alias, lock=True)
    if row.revision != payload.revision:
        raise ApiError(
            409, "credential_conflict", "The connection changed. Reload it before rotating."
        )
    if row.revoked_at and payload.configuration is None:
        raise ApiError(
            409, "replacement_required", "A revoked connection needs replacement configuration."
        )
    vault = Vault(settings)
    try:
        data = (
            vault.open(row)
            if payload.configuration is None
            else {**payload.configuration, "kind": row.kind}
        )
        connections.binding(data, settings)
        row.revision += 1
        vault.seal(row, data)
    except Problem as exc:
        raise map_error(exc) from exc
    row.rotated_at, row.revoked_at, row.checked_at, row.check_status = utc_now(), None, None, None
    audit(db, access.workspace_id, access.user_id, "credential.rotated", row.id, row.alias)
    db.commit()
    return public(row)


@router.delete("/{alias}", status_code=204, dependencies=MUTATE)
def revoke(alias: str, db: Db, access: WorkspaceAdmin):
    row = entry_for(db, access, alias, lock=True)
    if row.revoked_at is None:
        row.revoked_at, row.sealed = utc_now(), b""
        row.revision += 1
        audit(db, access.workspace_id, access.user_id, "credential.revoked", row.id, row.alias)
    db.commit()


@router.post("/{alias}/test", dependencies=MUTATE)
async def test(alias: str, request: Request, db: Db, access: WorkspaceAdmin, settings: Config):
    row = entry_for(db, access, alias)
    if row.revoked_at:
        raise ApiError(409, "credential_revoked", "Rotate this connection before testing it.")
    revision = row.revision
    await run_in_threadpool(limit_test, request, access.workspace_id)
    try:
        entry = connections.binding(Vault(settings).open(row), settings)
        db.commit()
        async with asyncio.timeout(16):
            status = await connections.test_connection(
                entry, GuardedHttp(settings.engine_http_hosts)
            )
        error = None
    except (Problem, TimeoutError) as exc:
        status = "failed"
        error = (
            exc.payload()
            if isinstance(exc, Problem)
            else {"code": "connection_timeout", "message": "The test timed out."}
        )
    db.expire_all()
    row = entry_for(db, access, alias, lock=True)
    if row.revision != revision:
        raise ApiError(
            409,
            "credential_conflict",
            "The connection changed during testing. Test the new revision.",
        )
    row.checked_at, row.check_status = utc_now(), status
    audit(db, access.workspace_id, access.user_id, f"credential.test.{status}", row.id, row.alias)
    db.commit()
    return {**public(row), "error": error}


def limit_test(request, workspace):
    bucket = f"flowforge:connection-test:{workspace}"
    try:
        with request.app.state.redis.pipeline() as pipeline:
            count, _ = pipeline.incr(bucket).expire(bucket, 60, nx=True).execute()
    except RedisError as exc:
        raise ApiError(
            503, "rate_limit_unavailable", "Connection testing is temporarily unavailable."
        ) from exc
    if count > 12:
        raise ApiError(
            429, "connection_rate_limit", "This workspace can test 12 connections per minute."
        )
