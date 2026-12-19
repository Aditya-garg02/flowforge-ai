from typing import Literal

from redis.exceptions import RedisError

from app.core.database import utc_now
from app.core.errors import ApiError
from app.core.security import digest
from app.models import ApiKey, AuditEvent
from app.repositories import accounts

Scope = Literal[
    "workflows:read",
    "workflows:write",
    "executions:read",
    "executions:write",
    "triggers:read",
    "triggers:write",
]
SCOPES = (
    "workflows:read",
    "workflows:write",
    "executions:read",
    "executions:write",
    "triggers:read",
    "triggers:write",
)
WORKFLOWS = {
    "/workflows",
    "/workflows/{workflow_id}",
    "/workflows/{workflow_id}/draft",
    "/workflows/{workflow_id}/versions",
    "/workflows/{workflow_id}/versions/{number}",
    "/workflows/{workflow_id}/validate",
}
EXECUTIONS = {
    "/executions",
    "/workflows/{workflow_id}/executions",
    "/executions/{run_id}",
    "/executions/{run_id}/tasks/{node_id}",
    "/executions/{run_id}/monitor",
    "/executions/{run_id}/cancel",
    "/executions/{run_id}/pause",
    "/executions/{run_id}/resume",
    "/executions/{run_id}/retry",
    "/executions/{run_id}/tasks/{node_id}/retry",
}
TRIGGERS = {
    "/workflows/{workflow_id}/triggers",
    "/workflows/{workflow_id}/triggers/{trigger_id}",
    "/workflows/{workflow_id}/triggers/{trigger_id}/history",
    "/workflows/{workflow_id}/triggers/preview",
}


def audit(db, workspace, actor, action, resource_id, name):
    db.add(
        AuditEvent(
            workspace_id=workspace,
            actor_id=actor,
            action=action,
            resource_id=resource_id,
            resource_name=name[:100],
        )
    )


def token_access(db, request, workspace_id, authorization):
    from sqlalchemy import select

    if not authorization.startswith("Bearer ffk_") or len(authorization) != 54:
        raise ApiError(401, "invalid_api_key", "The supplied API key is invalid.")
    token_hash = digest(authorization[7:])
    key = db.scalar(select(ApiKey).where(ApiKey.token_hash == token_hash))
    if not key or key.revoked_at or key.expires_at <= utc_now():
        raise ApiError(401, "invalid_api_key", "The supplied API key is invalid or expired.")
    request.state.api_key_id = key.id
    if key.workspace_id != workspace_id:
        raise ApiError(404, "workspace_not_found", "Workspace not found.")
    member = accounts.membership(db, workspace_id, key.issuer_id)
    if member is None:
        raise ApiError(
            401, "invalid_api_key", "The API key issuer no longer belongs to the workspace."
        )
    try:
        with request.app.state.redis.pipeline() as pipeline:
            bucket = f"flowforge:api-key:{key.id}"
            count, _, ttl = pipeline.incr(bucket).expire(bucket, 60, nx=True).ttl(bucket).execute()
    except RedisError as exc:
        raise ApiError(
            503, "rate_limit_unavailable", "API key authentication is temporarily unavailable."
        ) from exc
    if count > request.app.state.settings.api_key_requests_per_minute:
        raise ApiError(
            429,
            "api_rate_limit",
            "This API key has reached its request limit.",
            {"Retry-After": str(max(1, ttl))},
        )
    route = request.scope["route"].path.partition("/{workspace_id}")[2]
    suffix = "read" if request.method == "GET" else "write"
    group = next(
        (
            name
            for name, routes in (
                ("workflows", WORKFLOWS),
                ("executions", EXECUTIONS),
                ("triggers", TRIGGERS),
            )
            if route in routes
        ),
        None,
    )
    if group is None or f"{group}:{suffix}" not in key.scopes:
        raise ApiError(403, "insufficient_scope", "This API key cannot perform the operation.")
    return member
