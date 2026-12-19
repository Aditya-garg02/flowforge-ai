from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ApiError
from app.core.security import digest, limit_auth
from app.models import Membership, User
from app.repositories import accounts
from app.services.access import token_access


def settings(request: Request) -> Settings:
    return request.app.state.settings


def database(request: Request) -> Iterator[Session]:
    with request.app.state.sessions() as session:
        yield session


Db = Annotated[Session, Depends(database)]
Config = Annotated[Settings, Depends(settings)]


def session_token(request: Request, config: Config) -> str | None:
    token = request.cookies.get(config.cookie_name)
    return token if token and len(token) == 43 else None


Token = Annotated[str | None, Depends(session_token)]


def authenticated(db: Db, token: Token) -> User:
    user = accounts.session_user(db, digest(token)) if token else None
    if user is None:
        raise ApiError(401, "authentication_required", "Sign in to continue.")
    return user


CurrentUser = Annotated[User, Depends(authenticated)]


def workspace_access(
    workspace_id: UUID,
    db: Db,
    request: Request,
    token: Token,
    _security: Annotated[
        HTTPAuthorizationCredentials | None,
        Security(
            HTTPBearer(
                auto_error=False,
                scheme_name="WorkspaceApiKey",
                description="Workspace key beginning with ffk_.",
            )
        ),
    ],
) -> Membership:
    authorization = request.headers.get("authorization", "")
    if authorization:
        return token_access(db, request, workspace_id, authorization)
    user = authenticated(db, token)
    membership = accounts.membership(db, workspace_id, user.id)
    if membership is None:
        raise ApiError(404, "workspace_not_found", "Workspace not found.")
    return membership


WorkspaceAccess = Annotated[Membership, Depends(workspace_access)]


def workspace_write(access: WorkspaceAccess) -> Membership:
    if access.role not in {"owner", "admin", "editor"}:
        raise ApiError(403, "workspace_read_only", "You have read-only access to this workspace.")
    return access


WorkspaceWrite = Annotated[Membership, Depends(workspace_write)]


def workspace_operate(access: WorkspaceAccess) -> Membership:
    if access.role not in {"owner", "admin", "editor", "operator"}:
        raise ApiError(403, "operation_denied", "This role cannot control executions.")
    return access


WorkspaceOperate = Annotated[Membership, Depends(workspace_operate)]


def workspace_admin(access: WorkspaceAccess) -> Membership:
    if access.role not in {"owner", "admin"}:
        raise ApiError(403, "workspace_admin_required", "Owner or admin permission is required.")
    return access


WorkspaceAdmin = Annotated[Membership, Depends(workspace_admin)]


def require_mutation(
    config: Config,
    marker: Annotated[str | None, Header(alias="X-FlowForge-Request")] = None,
    origin: Annotated[str | None, Header()] = None,
) -> None:
    if marker != "1" or (origin is not None and origin not in config.trusted_origins):
        raise ApiError(403, "request_blocked", "The request failed its origin or CSRF check.")


def throttle_auth(request: Request, config: Config) -> None:
    limit_auth(
        request.app.state.redis, request.client.host if request.client else "unknown", config
    )
